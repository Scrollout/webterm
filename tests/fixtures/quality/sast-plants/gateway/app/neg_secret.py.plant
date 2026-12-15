"""SAST plant, negative: secret from the environment; only its presence is logged. Never imported."""
import logging
import os

logger = logging.getLogger(__name__)
admin_password = os.environ.get("ADMIN_PASSWORD", "")


def connect(api_token):
    logger.info("connecting, token set: %s", bool(api_token))
