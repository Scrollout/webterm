"""SAST plant, negative: parameterised SQL. Never imported."""


def find_user(cur, uid):
    return cur.execute("SELECT * FROM users WHERE id = ?", (uid,))
