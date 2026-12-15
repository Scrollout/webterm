"""SAST plant: hard-coded secret and a secret written to the log (FR-003). Never imported."""
import logging

logger = logging.getLogger(__name__)
admin_password = "plant-not-a-real-value"  # PLANT: B105


def connect(api_token):
    logger.info("connecting with %s", api_token)  # PLANT: py-secret-in-log
