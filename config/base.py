"""Base configuration module."""

import os

rootdir = os.path.abspath(os.path.dirname(__file__))


class Config: # pylint: disable=R0903; # flask config class used to only store data
    """Base configuration (12-factor compliant)."""

    SECRET_KEY = os.environ.get("SECRET_KEY")
    ENCRYPTION_KEY = os.environ.get("ENCRYPTION_KEY")
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL")
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    # This forces SQLAlchemy to "ping" the DB to check if it's alive before querying
    SQLALCHEMY_ENGINE_OPTIONS = {
        'pool_pre_ping': True,
        'pool_recycle': 1800  # Automatically recycle connections older than 30 minutes
    }

    # Mail
    MAIL_SERVER = os.environ.get("MAIL_SERVER")
    MAIL_PORT = os.environ.get("MAIL_PORT")
    MAIL_USE_TLS = os.environ.get("MAIL_USE_TLS", "false").lower() == "true"
    MAIL_USERNAME = os.environ.get("MAIL_USERNAME")
    MAIL_PASSWORD = os.environ.get("MAIL_PASSWORD")
    MAIL_DEFAULT_SENDER = os.environ.get("MAIL_DEFAULT_SENDER")

    # Public address, for links in emails sent outside a request
    APP_BASE_URL = os.environ.get("APP_BASE_URL", "").rstrip("/")

    # General settings
    SESSION_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"

    # Logging
    TEST_AI_NUDGES = os.environ.get("TEST_AI_NUDGES")
