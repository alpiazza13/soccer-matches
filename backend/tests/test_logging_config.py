"""configure_logging (issue #15): INFO shows locally and on AWS Lambda."""

import logging

import pytest

from app.logging_config import LOG_FORMAT, configure_logging


@pytest.fixture
def root_logger(monkeypatch):
    """The root logger, with its handlers and level restored after the test."""
    root = logging.getLogger()
    saved_handlers, saved_level = root.handlers[:], root.level
    monkeypatch.delenv("AWS_LAMBDA_LOG_LEVEL", raising=False)
    yield root
    root.handlers[:] = saved_handlers
    root.setLevel(saved_level)


@pytest.fixture
def bare_root(root_logger):
    """No handlers and level WARNING (Python's default). Cleared in the test body, because
    pytest adds its own capture handler to the root logger once the test starts."""

    def clear():
        root_logger.handlers.clear()
        root_logger.setLevel(logging.WARNING)
        return root_logger

    return clear


def test_local_run_gets_a_handler_at_info(bare_root):
    root = bare_root()
    configure_logging()
    assert root.level == logging.INFO
    assert len(root.handlers) == 1
    assert root.handlers[0].formatter._fmt == LOG_FORMAT


def test_calling_twice_adds_no_second_handler(bare_root):
    root = bare_root()
    configure_logging()
    configure_logging()
    assert len(root.handlers) == 1


def test_lambda_handler_is_kept_and_the_level_raised(bare_root):
    root = bare_root()
    # The Lambda runtime attaches its own handler and leaves the root at WARNING, where
    # basicConfig would do nothing and every info line would be dropped.
    lambda_handler = logging.StreamHandler()
    root.addHandler(lambda_handler)
    configure_logging()
    assert root.handlers == [lambda_handler]
    assert root.level == logging.INFO


def test_lambda_log_level_setting_is_respected(bare_root, monkeypatch):
    root = bare_root()
    monkeypatch.setenv("AWS_LAMBDA_LOG_LEVEL", "WARN")
    root.addHandler(logging.StreamHandler())
    root.setLevel(logging.WARNING)
    configure_logging()
    assert root.level == logging.WARNING


def test_boto_info_lines_are_quiet(bare_root):
    bare_root()
    configure_logging()
    assert not logging.getLogger("botocore").isEnabledFor(logging.INFO)
    assert logging.getLogger("botocore").isEnabledFor(logging.WARNING)


def test_api_lambda_request_logs_no_lifespan_lines(caplog):
    """Mangum's lifespan cycle (five INFO lines per request) is off; its access line stays."""
    from app.main import handler

    event = {
        "version": "2.0",
        "routeKey": "$default",
        "rawPath": "/health",
        "rawQueryString": "",
        "headers": {"host": "example.com"},
        "requestContext": {
            "http": {"method": "GET", "path": "/health", "sourceIp": "127.0.0.1"},
            "stage": "$default",
        },
        "isBase64Encoded": False,
    }
    with caplog.at_level(logging.INFO):
        response = handler(event, object())
    assert response["statusCode"] == 200
    assert not [r for r in caplog.records if r.name.startswith("mangum.lifespan")]
