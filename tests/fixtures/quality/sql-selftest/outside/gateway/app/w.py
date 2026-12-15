"""Synthetic self-test fixture (spec 001, T066): connection-type SQL outside conntypes.py."""


async def f(db):
    return await db.fetchone("SELECT coalesce(connection_type,'agent') FROM hosts WHERE id=?", 1)
