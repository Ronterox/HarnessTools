"""A store of orders, in SQLite."""
import os
import sqlite3

DB = os.environ.get("SHOP_DB", "shop.sqlite")
SCHEMA = "CREATE TABLE IF NOT EXISTS orders (id INTEGER PRIMARY KEY, item TEXT)"


class Store:
    def __init__(self):
        self.conn = sqlite3.connect(DB)
        self.conn.executescript(SCHEMA)

    def add(self, item):
        self.conn.execute("INSERT INTO orders (item) VALUES (?)", (item,))
        return self.count()

    def count(self):
        return self.conn.execute("SELECT count(*) FROM orders").fetchone()[0]


def load_prices():
    with open("prices.json") as f:
        return f.read()
