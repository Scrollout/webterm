"""Synthetic self-test fixture (spec 001, T066): a parameterised query in its home."""


def f(con, n):
    con.execute("SELECT * FROM users WHERE name=?", (n,))
