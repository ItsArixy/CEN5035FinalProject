import unittest
from decimal import Decimal
from unittest.mock import patch

import app


class StockPageParserTests(unittest.TestCase):
    def test_parses_yahoo_style_headers_and_compact_volume(self):
        html = """
        <table>
          <tr><th>Symbol</th><th>Name</th><th>Price (Intraday)</th><th>Volume</th></tr>
          <tr><td>ABC</td><td>Example Inc.</td><td>$123.45</td><td>1.2M</td></tr>
        </table>
        """

        self.assertEqual(
            app.parse_stock_table(html),
            [("ABC", Decimal("123.45"), 1_200_000)],
        )

    def test_parses_ticker_and_average_volume_headers(self):
        html = """
        <table>
          <tr><th>Ticker</th><th>Last Sale</th><th>Avg. Volume</th></tr>
          <tr><td>XYZ</td><td>$42.10</td><td>750K</td></tr>
        </table>
        """

        self.assertEqual(
            app.parse_stock_table(html),
            [("XYZ", Decimal("42.10"), 750_000)],
        )

    def test_prefers_price_column_and_accepts_abbreviated_volume(self):
        html = """
        <table>
          <tr><th>Symbol</th><th>Price / Vol</th><th>Price</th><th>Vol</th></tr>
          <tr><td>XYZ</td><td>metadata</td><td>$42.10</td><td>750K</td></tr>
        </table>
        """

        self.assertEqual(
            app.parse_stock_table(html),
            [("XYZ", Decimal("42.10"), 750_000)],
        )

    def test_parses_trailing_usd_currency_code(self):
        html = """
        <table>
          <tr><th>Symbol</th><th>Price</th><th>Vol</th></tr>
          <tr><td>XYZ</td><td>42.10USD</td><td>750K</td></tr>
        </table>
        """

        self.assertEqual(
            app.parse_stock_table(html),
            [("XYZ", Decimal("42.10"), 750_000)],
        )

    def test_extracts_ticker_link_without_company_name(self):
        html = """
        <table>
          <tr><th>Symbol</th><th>Price</th><th>Vol</th></tr>
          <tr>
            <td><a href="/symbols/NVDA/">NVDA</a><a href="/company/NVDA">NVIDIA Corporation</a></td>
            <td>150.57USD</td><td>264.35M</td>
          </tr>
        </table>
        """

        self.assertEqual(
            app.parse_stock_table(html),
            [("NVDA", Decimal("150.57"), 264_350_000)],
        )

    def test_rejects_non_http_urls_before_requesting(self):
        with patch("app.requests.get") as get:
            with self.assertRaisesRegex(ValueError, "HTTP or HTTPS"):
                app.fetch_stock_html("file:///etc/passwd")

        get.assert_not_called()

    def test_saves_each_parsed_record_with_its_source_url(self):
        class FakeCursor:
            rows = None
            query = None
            closed = False

            def executemany(self, query, rows):
                self.query = query
                self.rows = rows

            def close(self):
                self.closed = True

        class FakeConnection:
            cursor_instance = FakeCursor()
            committed = False

            def cursor(self):
                return self.cursor_instance

            def commit(self):
                self.committed = True

        conn = FakeConnection()
        url = "https://example.com/stocks"
        records = [("ABC", Decimal("123.45"), 1_200_000)]

        with patch("app.fetch_stock_html", return_value="<table></table>"):
            with patch("app.parse_stock_table", return_value=records):
                self.assertEqual(app.store_stock_page(conn, url), records)

        self.assertEqual(
            conn.cursor_instance.rows,
            [("ABC", url, Decimal("123.45"), 1_200_000)],
        )
        self.assertIn("INSERT INTO stock_snapshots", conn.cursor_instance.query)
        self.assertTrue(conn.committed)
        self.assertTrue(conn.cursor_instance.closed)


if __name__ == "__main__":
    unittest.main()
