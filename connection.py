import importlib


def connect_to_database(host, user, password, database=None):
    """Connect to MySQL, optionally selecting an existing database."""
    try:
        connector = importlib.import_module("mysql.connector")
    except ImportError as err:
        raise RuntimeError(
            "MySQL support is unavailable; install mysql-connector-python."
        ) from err

    config = {
        "host": host,
        "user": user,
        "password": password,
    }
    if database:
        config["database"] = database

    try:
        return connector.connect(**config)
    except connector.Error as err:
        raise ConnectionError(f"Could not connect to MySQL at {host!r}.") from err
