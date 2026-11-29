"""Cooperative cancellation primitive shared by the download/archive modules."""

from __future__ import annotations

import threading


class Cancelled(Exception):
    """Raised when an operation notices a CancelToken was cancelled."""


class CancelToken:
    def __init__(self) -> None:
        self._event = threading.Event()

    def cancel(self) -> None:
        self._event.set()

    def cancelled(self) -> bool:
        return self._event.is_set()
