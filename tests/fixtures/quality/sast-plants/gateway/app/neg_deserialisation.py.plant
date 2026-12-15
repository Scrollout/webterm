"""SAST plant, negative: safe parsers. Never imported."""
import json

import yaml


def load_session(blob):
    return json.loads(blob)


def load_config(text):
    return yaml.safe_load(text)
