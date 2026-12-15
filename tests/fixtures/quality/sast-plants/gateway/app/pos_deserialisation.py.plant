"""SAST plant: unsafe deserialisation (FR-003). Never imported."""
import pickle  # PLANT: B403

import yaml


def load_session(blob):
    return pickle.loads(blob)  # PLANT: B301


def load_config(text):
    return yaml.load(text, Loader=yaml.Loader)  # PLANT: B506
