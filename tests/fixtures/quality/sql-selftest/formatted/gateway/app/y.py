"""Synthetic self-test fixture (spec 001, T066): SQL built with an f-string."""


def f(con, n):
    con.execute(f"SELECT * FROM users WHERE name='{n}'")
