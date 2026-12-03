"""Conditions that end a trace session early."""

from __future__ import annotations


class TraceAbort(Exception):
    """Base class: the session cannot continue. ``error_type`` goes on the wire."""

    error_type = "TraceAbort"


class TraceCancelled(TraceAbort):
    error_type = "Cancelled"


class TraceTimeout(TraceAbort):
    error_type = "TimeoutError"


class StepBudgetExceeded(TraceAbort):
    error_type = "StepLimitExceeded"


class GdbProcessError(TraceAbort):
    """GDB exited, closed its pipes, or could not be started."""

    error_type = "DebuggerError"
