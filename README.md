# CEN5035FinalProject
Documentation of Final Project for Software Engineering Project.

## Welcome to the current Stock PArser Ver. 0.01!

The current project is in heavy early testing and serves as a proof of concept for my CEN4010 Class.
Details of the report with code and console output will be detailed in this markdown below.
![Project Logo](./images/logo.png)

## Running the local stock GUI

Set `DB_HOST`, `DB_USER`, and `DB_PASSWORD` in the environment, then run `python gui.py`.
The GUI connects to MySQL through `connection.py`; on the first fetch, it creates the
`stock_data` database and its summary and snapshot tables. The same schema is available
in `stockdatabases.sql` for manual testing. Keep database credentials out of source files.

Enter an HTTP or HTTPS stock page containing a server-rendered table with symbol, price,
and volume columns. The parser accepts common header variations such as `Ticker`,
`Price (Intraday)`, `Last Sale`, and `Vol`. Each fetch adds timestamped rows to
`stock_snapshots` and shows the latest 100 saved snapshots. This is a local desktop GUI;
it does not open a network port.
