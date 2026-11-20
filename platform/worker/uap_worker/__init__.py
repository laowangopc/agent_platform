"""Execution worker. Business-domain identifiers belong only in domain packages."""

__version__ = "1.0.0"

from . import secrets as _secrets  # noqa: E402,F401  Docker secret files become the process configuration first
