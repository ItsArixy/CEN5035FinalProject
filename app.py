import os
from decimal import Decimal, InvalidOperation

import requests
from bs4 import BeautifulSoup

import connection


DATABASE_NAME = "stock_data"
STOCK_URL = "https://finance.yahoo.com/most-active"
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
        return Decimal(cleaned) * multiplier
    except InvalidOperation as err:
        raise ValueError(f"Invalid stock value: {value!r}") from err


def parse_stock_table(html):
    """Extract (symbol, price, volume) records from a stock table."""
    soup = BeautifulSoup(html, "html.parser")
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

        records = []
        for row in table.find_all("tr"):
            cells = row.find_all("td")
            if not cells or max(symbol_index, price_index, volume_index) >= len(cells):
                continue

            symbol = cells[symbol_index].get_text(strip=True)
            if not symbol:
                continue
            price = _parse_market_value(cells[price_index].get_text(strip=True))
            volume = int(_parse_market_value(cells[volume_index].get_text(strip=True)))
            records.append((symbol, price, volume))

        if records:
            return records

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


def gather_stock_data(conn, url=STOCK_URL):
    response = requests.get(url, timeout=20)
    response.raise_for_status()
    records = parse_stock_table(response.text)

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
        count = gather_stock_data(conn)
        print(f"Stored {count} stock records in {DATABASE_NAME}.")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
