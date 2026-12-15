"""Synthetic QA case: an install script held as text; the read inside the string is not code."""

INSTALL = """#!/usr/bin/env python3
import os
insecure = os.environ.get("WT_INSECURE")
"""
