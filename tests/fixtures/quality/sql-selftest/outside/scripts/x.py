"""Synthetic self-test fixture (spec 001, T066): SQL outside every home."""


def f(con):
    con.execute("SELECT 1 FROM hosts WHERE id=?", (1,))
