import os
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


def connect_from_environment():
    """Connect using the standard DB_* environment variables."""
    password = os.environ.get("DB_PASSWORD")
    if not password:
        raise RuntimeError("Set the DB_PASSWORD environment variable before running.")

    return connect_to_database(
        os.environ.get("DB_HOST", "localhost"),
        os.environ.get("DB_USER", "root"),
        password,
    )


def database_error_types():
    """Return connector exceptions for handling database operation errors."""
    try:
        connector = importlib.import_module("mysql.connector")
    except ImportError:
        return ()
    return (connector.Error,)
