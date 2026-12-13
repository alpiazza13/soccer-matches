"""Logging setup, called once at startup by each entry point (issue #15).

Modules log through `logger = logging.getLogger(__name__)`; this only decides where records
go and which levels show. Entry points: `app.main` (API, uvicorn and the API Lambda) and
`app.scripts.sync_db.sync_data` (the sync Lambda and the CLI). Never log the API token, the
JWT signing key or a database URL: log ids, counts and exception messages instead.
"""

import logging
import os

LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"

# Third-party loggers whose INFO lines are noise here (botocore: "Found credentials in
# environment variables" each time the sync route creates a client). Their warnings still show.
QUIET_LOGGERS = ("boto3", "botocore")


def configure_logging(level: int = logging.INFO) -> None:
    """Show INFO and above. Safe to call more than once.

    Locally the root logger has no handler, so one is added (stderr, `LOG_FORMAT`). On AWS
    Lambda the runtime has already attached its own handler, which sends each record to
    CloudWatch, and leaves the root level at WARNING: `basicConfig` would then do nothing, so
    the level is set directly. A level chosen in the Lambda's logging configuration
    (`AWS_LAMBDA_LOG_LEVEL`, with JSON log format) is left alone.
    """
    root = logging.getLogger()
    if not root.handlers:
        logging.basicConfig(level=level, format=LOG_FORMAT)
    elif not os.environ.get("AWS_LAMBDA_LOG_LEVEL"):
        root.setLevel(level)
    for name in QUIET_LOGGERS:
        logging.getLogger(name).setLevel(max(level, logging.WARNING))
