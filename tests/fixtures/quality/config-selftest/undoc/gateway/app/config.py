"""Synthetic QA case: a config variable with no documentation."""


def _str(name, default):
    return default


X_TEST = _str("WEBTERM_X_TEST", "")
