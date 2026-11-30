import os
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from email.utils import parsedate_to_datetime

import requests
from bs4 import BeautifulSoup

import connection


DATABASE_NAME = "stock_data"
STOCK_URL = "https://finance.yahoo.com/most-active"
MAX_HTTP_ATTEMPTS = 3
BASE_RETRY_DELAY_SECONDS = 2
MAX_RETRY_DELAY_SECONDS = 60
VOLUME_MULTIPLIERS = {
    "K": Decimal("1000"),
    "M": Decimal("1000000"),
    "B": Decimal("1000000000"),
}


def _parse_market_value(value):
    cleaned = value.strip().replace("$", "").replace(",", "").replace(" ", "")
    multiplier = Decimal(1)
    if cleaned and cleaned[-1].upper() in VOLUME_MULTIPLIERS:
        multiplier = VOLUME_MULTIPLIERS[cleaned[-1].upper()]
        cleaned = cleaned[:-1]

    try:
        parsed = Decimal(cleaned) * multiplier
    except InvalidOperation as err:
        raise ValueError(f"Invalid stock value: {value!r}") from err
    if not parsed.is_finite():
        raise ValueError(f"Invalid stock value: {value!r}")
    return parsed


def parse_stock_table(html):
    """Extract (symbol, price, volume) records from a stock table."""
    soup = BeautifulSoup(html, "html.parser")
    matching_table_found = False
    for table in soup.find_all("table"):
        headers = [
            cell.get_text(" ", strip=True).lower()
            for cell in table.find_all("th")
        ]
        symbol_index = next(
            (index for index, header in enumerate(headers) if header == "symbol"),
            None,
        )
        price_index = next(
            (index for index, header in enumerate(headers) if header.startswith("price")),
            None,
        )
        volume_index = next(
            (
                index
                for index, header in enumerate(headers)
                if header in ("volume", "volume (intraday)")
            ),
            None,
        )
        if None in (symbol_index, price_index, volume_index):
            continue

        matching_table_found = True
        records = []
        for row in table.find_all("tr"):
            cells = row.find_all("td")
            if not cells or max(symbol_index, price_index, volume_index) >= len(cells):
                continue

            symbol = cells[symbol_index].get_text(strip=True)
            if not symbol:
                continue
            price = _parse_market_value(cells[price_index].get_text(strip=True))
            parsed_volume = _parse_market_value(
                cells[volume_index].get_text(strip=True)
            )
            if price < 0:
                raise ValueError(f"Stock price cannot be negative for {symbol!r}.")
            if parsed_volume < 0 or parsed_volume != parsed_volume.to_integral_value():
                raise ValueError(f"Stock volume must be a non-negative integer for {symbol!r}.")
            volume = int(parsed_volume)
            records.append((symbol, price, volume))

        if records:
            return records

    if matching_table_found:
        raise ValueError("Stock table was found, but it contained no data rows.")
    raise ValueError(
        "No stock table with Symbol, Price, and Volume columns was found in the response."
    )


def initialize_database(conn):
    cursor = conn.cursor()
    try:
        cursor.execute(f"CREATE DATABASE IF NOT EXISTS `{DATABASE_NAME}`")
        cursor.execute(f"USE `{DATABASE_NAME}`")
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS stock_data (
                symbol VARCHAR(20) NOT NULL PRIMARY KEY,
                price DECIMAL(16, 4) NOT NULL,
                volume BIGINT NOT NULL
            )
            """
        )
        conn.commit()
    finally:
        cursor.close()


def _retry_delay(response, retry_number):
    retry_after = response.headers.get("Retry-After")
    if retry_after:
        try:
            delay = float(retry_after)
        except ValueError:
            try:
                retry_time = parsedate_to_datetime(retry_after)
            except (TypeError, ValueError, OverflowError):
                retry_time = None
            if retry_time is None:
                delay = BASE_RETRY_DELAY_SECONDS * (2 ** (retry_number - 1))
            else:
                if retry_time.tzinfo is None:
                    retry_time = retry_time.replace(tzinfo=timezone.utc)
                delay = (retry_time - datetime.now(timezone.utc)).total_seconds()
    else:
        delay = BASE_RETRY_DELAY_SECONDS * (2 ** (retry_number - 1))

    if delay < 0:
        delay = 0
    if delay > MAX_RETRY_DELAY_SECONDS:
        return None
    return delay


def fetch_stock_html(url=STOCK_URL):
    for attempt in range(1, MAX_HTTP_ATTEMPTS + 1):
        response = requests.get(url, timeout=20)
        if response.status_code != 429:
            response.raise_for_status()
            return response.text

        if attempt == MAX_HTTP_ATTEMPTS:
            response.raise_for_status()
        delay = _retry_delay(response, attempt)
        if delay is None:
            response.raise_for_status()
        time.sleep(delay)

    raise RuntimeError("Stock request retries ended unexpectedly.")


def gather_stock_data(conn, url=STOCK_URL):
    records = parse_stock_table(fetch_stock_html(url))

    cursor = conn.cursor()
    try:
        cursor.executemany(
            """
            INSERT INTO stock_data (symbol, price, volume)
            VALUES (%s, %s, %s)
            ON DUPLICATE KEY UPDATE
                price = VALUES(price),
                volume = VALUES(volume)
            """,
            records,
        )
        conn.commit()
    finally:
        cursor.close()

    return len(records)


def load_stock_data(conn):
    cursor = conn.cursor()
    try:
        cursor.execute(
            "SELECT symbol, price, volume FROM stock_data ORDER BY symbol"
        )
        return cursor.fetchall()
    finally:
        cursor.close()


def print_stock_table(records):
    headers = ("Symbol", "Price", "Volume")
    rows = [
        (str(symbol), f"${Decimal(price):,.4f}", f"{int(volume):,}")
        for symbol, price, volume in records
    ]
    widths = [
        max(len(headers[index]), *(len(row[index]) for row in rows))
        if rows
        else len(headers[index])
        for index in range(len(headers))
    ]

    def format_row(row):
        return " | ".join(value.ljust(widths[index]) for index, value in enumerate(row))

    print(format_row(headers))
    print("-+-".join("-" * width for width in widths))
    if rows:
        for row in rows:
            print(format_row(row))
    else:
        print("No stock records available.")


def main():
    password = os.environ.get("DB_PASSWORD")
    password = "myLildiddle11"  # Hardcoded password for testing purposes
    if not password:
        raise RuntimeError("Set the DB_PASSWORD environment variable before running.")

    conn = connection.connect_to_database(
        os.environ.get("DB_HOST", "localhost"),
        os.environ.get("DB_USER", "root"),
        password,
    )
    try:
        initialize_database(conn)
        try:
            count = gather_stock_data(conn)
            print(f"Updated {count} stock records.")
        except requests.HTTPError as err:
            if err.response is None or err.response.status_code != 429:
                raise
            print("Yahoo Finance rate-limited this refresh; showing saved data.")
        except ValueError as err:
            print(f"Could not parse the latest stock response ({err}); showing saved data.")
        print_stock_table(load_stock_data(conn))
    finally:
        conn.close()


if __name__ == "__main__":
    main()
