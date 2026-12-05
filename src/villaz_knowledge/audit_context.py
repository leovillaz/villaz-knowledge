"""Correlation IDs generated internally, never supplied by clients."""
from contextvars import ContextVar
from uuid import uuid4

request_correlation = ContextVar("villaz_audit_correlation", default=None)


def correlation_id():
    return request_correlation.get() or str(uuid4())
