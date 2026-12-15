"""SAST plant: SQL built by string formatting (FR-003 injection). Never imported."""


def find_user(cur, uid):
    return cur.execute(f"SELECT * FROM users WHERE id = {uid}")  # PLANT: B608
