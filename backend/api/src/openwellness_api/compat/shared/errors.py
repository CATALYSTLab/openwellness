"""D-12: a compat failure is frame's fixed 500 for the client, one line for us.

Where frame would throw (``Boom.badRequest(error)`` echoing an internal
error, or an uncaught exception), the compat route answers the same status
and Boom shape with a fixed message and writes one de-identified line:

    compat_error route=<route template> step=<step> error=<ExceptionClass> record=<id or ->

Only the exception's class name is written, never its message, which can
carry document contents (T-11-10). The soak query counts these lines.

``openwellness_api.*`` lines reach Loki only through their own stdout
handler (uvicorn configures only its own loggers), so the lifespan calls
``install_compat_logger()``.
"""

from __future__ import annotations

import logging
from typing import Final

from ...google_health.bridge import install_stdout_handler

compat_logger: Final = logging.getLogger("openwellness_api.compat")

# Boom's default message for a 500, what hapi sends for any uncaught error.
FIXED_INTERNAL_MESSAGE: Final = "An internal server error occurred"


def install_compat_logger() -> None:
    """One stdout handler on the compat logger (idempotent), no propagation.

    ``propagate=False`` keeps a root handler, if one appears, from writing
    the line twice.
    """
    install_stdout_handler(compat_logger)
    compat_logger.propagate = False


def log_compat_error(
    *, route: str, step: str, exc: BaseException, record: str | None = None
) -> None:
    """Write the D-12 line; ``record`` is a document id, or ``-``."""
    compat_logger.error(
        "compat_error route=%s step=%s error=%s record=%s",
        route,
        step,
        type(exc).__name__,
        record or "-",
    )
