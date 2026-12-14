"""Helpers for turning exceptions into short, one-line text (logs, sync_metadata.last_error)."""


def first_line(error: BaseException) -> str:
    """The first line of the error's message, or its type name when it has no message. A
    database error's message goes on with the SQL and its parameters; this drops them."""
    return (str(error).splitlines() or [type(error).__name__])[0]
