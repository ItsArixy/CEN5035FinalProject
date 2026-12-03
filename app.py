import os
import time
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from email.utils import parsedate_to_datetime
from urllib.parse import urlparse
import pandas as pd
import yfinance as yf
import requests
from bs4 import BeautifulSoup

import connection


DATABASE_NAME = "stock_data"
DEFAULT_STOCK_URL = "https://www.tradingview.com/markets/stocks-usa/market-movers-active/"
MAX_HTTP_ATTEMPTS = 3
BASE_RETRY_DELAY_SECONDS = 2
MAX_RETRY_DELAY_SECONDS = 10
VOLUME_MULTIPLIERS = {
    "K": Decimal("1000"),
    "M": Decimal("1000000"),
    "B": Decimal("1000000000"),
}

# Yahoo Finance treats the end date as exclusive, so this includes data through Dec 1.
START_DATE = "2026-01-01"
END_DATE = "2026-12-02"


def _parse_market_value(value):
    cleaned = value.strip().replace("$", "").replace(",", "").replace(" ", "")
    if cleaned.upper().startswith("USD"):
        cleaned = cleaned[3:]
    elif cleaned.upper().endswith("USD"):
        cleaned = cleaned[:-3]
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
            " ".join(cell.get_text(" ", strip=True).replace("\xa0", " ").split()).lower()
            for cell in table.find_all("th")
        ]
        symbol_index = next(
            (
                index
                for index, header in enumerate(headers)
                if header in ("symbol", "ticker", "stock symbol")
            ),
            None,
        )
        price_index = next(
            (
                index
                for index, header in enumerate(headers)
                if header in ("price", "last", "last price", "last sale")
            ),
            None,
        )
        if price_index is None:
            price_index = next(
                (
                    index
                    for index, header in enumerate(headers)
                    if header.startswith("price (")
                ),
                None,
            )
        volume_index = next(
            (
                index
                for index, header in enumerate(headers)
                if header in (
                    "volume",
                    "volume (intraday)",
                    "volume (daily)",
                    "avg. volume",
                    "average volume",
                    "vol",
                )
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

            ticker_link = cells[symbol_index].find("a")
            symbol = (
                ticker_link.get_text(strip=True)
                if ticker_link
                else cells[symbol_index].get_text(strip=True)
            )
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
        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS stock_snapshots (
                id BIGINT NOT NULL AUTO_INCREMENT PRIMARY KEY,
                symbol VARCHAR(20) NOT NULL,
                source_url VARCHAR(2048) NOT NULL,
                price DECIMAL(16, 4) NOT NULL,
                volume BIGINT NOT NULL,
                fetched_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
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


def fetch_stock_html(url=DEFAULT_STOCK_URL):
    parsed_url = urlparse(url)
    if parsed_url.scheme not in ("http", "https") or not parsed_url.netloc:
        raise ValueError("Enter a valid HTTP or HTTPS stock page URL.")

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


def store_stock_page(conn, url):
    records = parse_stock_table(fetch_stock_html(url))
    cursor = conn.cursor()
    try:
        cursor.executemany(
            """
            INSERT INTO stock_snapshots (symbol, source_url, price, volume)
            VALUES (%s, %s, %s, %s)
            """,
            [
                (symbol, url, price, volume)
                for symbol, price, volume in records
            ],
        )
        conn.commit()
    finally:
        cursor.close()
    return records


def load_stock_snapshots(conn):
    cursor = conn.cursor()
    try:
        cursor.execute(
            """
            SELECT symbol, price, volume, source_url, fetched_at
            FROM stock_snapshots
            ORDER BY fetched_at DESC, id DESC
            LIMIT 100
            """
        )
        return cursor.fetchall()
    finally:
        cursor.close()


def gather_stock_data(conn, stock_data):
    if stock_data is None or stock_data.empty:
        raise ValueError("No historical stock data was returned.")

    try:
        history_dates = pd.DatetimeIndex(pd.to_datetime(stock_data.index))
    except (TypeError, ValueError) as err:
        raise ValueError("Historical stock data has invalid dates.") from err
    if history_dates.tz is not None:
        history_dates = history_dates.tz_localize(None)
    date_range = (history_dates >= pd.Timestamp(START_DATE)) & (
        history_dates < pd.Timestamp(END_DATE)
    )
    stock_data = stock_data.loc[date_range]
    if stock_data.empty:
        raise ValueError("No historical stock data was returned for the requested dates.")

    def get_history_values(field):
        if isinstance(stock_data.columns, pd.MultiIndex):
            matching_columns = [
                column
                for column in stock_data.columns
                if field.casefold()
                in {str(level).casefold() for level in column}
            ]
            ticker_columns = [
                column
                for column in matching_columns
                if "AAPL" in {str(level).upper() for level in column}
            ]
            matching_columns = ticker_columns or matching_columns
            if len(matching_columns) != 1:
                raise ValueError(f"Could not identify a unique {field} column.")
            values = stock_data[matching_columns[0]]
        else:
            if field not in stock_data.columns:
                raise ValueError(f"Historical stock data is missing {field}.")
            values = stock_data[field]

        if isinstance(values, pd.DataFrame):
            raise ValueError(f"Historical stock data has ambiguous {field} columns.")
        return pd.to_numeric(values, errors="coerce").dropna()

    close_values = get_history_values("Close")
    volume_values = get_history_values("Volume")
    if close_values.empty or volume_values.empty:
        raise ValueError("Historical stock data has no valid close prices or volumes.")

    average_price = Decimal(str(close_values.mean()))
    average_volume = Decimal(str(volume_values.mean())).quantize(
        Decimal("1"), rounding=ROUND_HALF_UP
    )
    if not average_price.is_finite() or average_price < 0:
        raise ValueError("Historical stock data has an invalid average close price.")
    if not average_volume.is_finite() or average_volume < 0:
        raise ValueError("Historical stock data has an invalid average volume.")
    records = [("AAPL", average_price, int(average_volume))]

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
    headers = ("Symbol", "Average Price", "Average Volume")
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
    password = "myLildiddle11"  # Temporary hardcoded password for testing; remove in production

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
            stock_data = yf.download(
                tickers="AAPL",
                start=START_DATE,
                end=END_DATE,
                auto_adjust=False,
                progress=False,
                threads=False,
                timeout=20,
            )
            count = gather_stock_data(conn, stock_data)
            print(f"Updated {count} annual average stock record(s).")

        except yf.exceptions.YFRateLimitError:
            print("Yahoo Finance rate-limited this refresh; showing saved data.")
        except ValueError as err:
            print(f"Could not parse the latest stock response ({err}); showing saved data.")
        print_stock_table(load_stock_data(conn))
    finally:
        conn.close()


if __name__ == "__main__":
    main()
