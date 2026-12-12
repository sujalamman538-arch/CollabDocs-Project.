
import threading
import sys
import time
import uuid

from django.conf import settings


_audit_context = threading.local()


def set_audit_actor(actor):
    _audit_context.actor = actor


def get_audit_actor():
    return getattr(_audit_context, 'actor', None)


def _logging_enabled():
    """Print logs normally; stay quiet while manage.py test runs."""
    return getattr(
        settings,
        'REQUEST_LOGGING_ENABLED',
        'test' not in sys.argv,
    )


class AuditContextMiddleware:
    """Keep the current request's authenticated user available to audit signals."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        actor = getattr(request, 'user', None)
        request_id = str(uuid.uuid4())

        if actor is not None and not actor.is_authenticated:
            actor = None

        request.request_id = request_id
        set_audit_actor(actor)

        try:
            response = self.get_response(request)
            response['X-Request-ID'] = request_id
            return response
        finally:
            # Prevent one request's actor leaking into another request.
            set_audit_actor(None)


class RequestLoggingMiddleware:
    """Print request method, path, status and execution time."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        start = time.perf_counter()
        response = self.get_response(request)

        elapsed_ms = (time.perf_counter() - start) * 1000

        if _logging_enabled():
            print(
                f'[REQUEST] {request.method} {request.path} '
                f'-> {response.status_code} ({elapsed_ms:.2f} ms)',
                flush=True,
            )

        return response
