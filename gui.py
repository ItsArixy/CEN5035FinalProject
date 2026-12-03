from decimal import Decimal

import PySimpleGUI as sg
import requests

import app


sg.theme("DarkGrey5")
sg.set_options(font=("Helvetica", 12), button_element_size=(10, 1))

URL_KEY = "-STOCK-URL-"
STATUS_KEY = "-STATUS-"
TABLE_KEY = "-STOCK-TABLE-"


def format_snapshot_rows(records):
    rows = []
    for symbol, price, volume, source_url, fetched_at in records:
        captured = fetched_at.strftime("%Y-%m-%d %H:%M:%S")
        rows.append(
            (
                str(symbol),
                f"${Decimal(price):,.4f}",
                f"{int(volume):,}",
                str(source_url),
                captured,
            )
        )
    return rows


def show_error(window, error):
    window[STATUS_KEY].update("Could not fetch or save stock data.")
    sg.popup_error(str(error), title="Stock Data Fetcher")


def run():
    layout = [
        [sg.Text("Stock page URL"), sg.Input(app.DEFAULT_STOCK_URL, key=URL_KEY, expand_x=True)],
        [sg.Button("Fetch and save", key="-FETCH-"), sg.Text("", key=STATUS_KEY, expand_x=True)],
        [
            sg.Table(
                values=[],
                headings=("Symbol", "Price", "Volume", "Source URL", "Captured"),
                key=TABLE_KEY,
                auto_size_columns=True,
                expand_x=True,
                expand_y=True,
                justification="left",
                num_rows=15,
            )
        ],
    ]
    window = sg.Window(
        title="Stock Data Fetcher",
        layout=layout,
        margins=(10, 10),
        resizable=True,
        finalize=True,
    )

    while True:
        event, values = window.read()
        if event == sg.WIN_CLOSED:
            break
        if event != "-FETCH-":
            continue

        url = values[URL_KEY].strip()
        window[STATUS_KEY].update("Fetching stock data...")
        window.refresh()
        try:
            conn = app.connection.connect_from_environment()
            try:
                app.initialize_database(conn)
                records = app.store_stock_page(conn, url)
                snapshots = app.load_stock_snapshots(conn)
            finally:
                conn.close()
            window[TABLE_KEY].update(values=format_snapshot_rows(snapshots))
            window[STATUS_KEY].update(
                f"Saved {len(records)} stock row(s); showing the latest {len(snapshots)} snapshots."
            )
        except (ConnectionError, RuntimeError, ValueError, requests.RequestException) as err:
            show_error(window, err)
        except app.connection.database_error_types() as err:
            show_error(window, err)

    window.close()


if __name__ == "__main__":
    run()