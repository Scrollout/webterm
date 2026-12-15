"""SAST plant: weak hash for a security purpose (FR-003 crypto). Never imported."""
import hashlib


def token_digest(token):
    return hashlib.md5(token.encode()).hexdigest()  # PLANT: B324
