"""structlog JSON logging, shared by all three run modes (structure.md util/)."""

from __future__ import annotations

import logging
import sys

import structlog


def setup(level: str = "INFO") -> None:
    logging.basicConfig(stream=sys.stdout, level=level, format="%(message)s")
    structlog.configure(
        processors=[
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.add_log_level,
            structlog.processors.StackInfoRenderer(),
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(
            getattr(logging, level.upper())
        ),
    )


def get(name: str, **initial_context) -> structlog.BoundLogger:
    return structlog.get_logger(name, **initial_context)


def to_json(obj) -> str:
    """Serialize odd types (Decimal, deque) the way the JSONB columns expect."""
    import json

    return json.dumps(obj, default=str)
