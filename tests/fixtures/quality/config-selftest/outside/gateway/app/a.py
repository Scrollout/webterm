"""Synthetic QA case: an environment read outside config.py."""
import os

X = os.getenv("WEBTERM_X")
