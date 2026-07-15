"""
Holds "which tenant is this request for" for the duration of a request.

Using contextvars instead of threading.local on purpose - see ANSWERS.md
for the async explanation, but the short version is: threading.local is
keyed on OS thread, and Django's async views (and anything using
sync_to_async/database_sync_to_async, which is most of the ORM under
ASGI) can hop between threads or run several requests on one thread's
event loop. A thread-local set in request A can leak into request B, or
get lost entirely mid-request. contextvars.ContextVar is copied per
async task, so it follows the logical request instead of the OS thread.
"""
import contextvars

_current_tenant = contextvars.ContextVar("current_tenant", default=None)


def set_current_tenant(tenant):
    return _current_tenant.set(tenant)


def get_current_tenant():
    return _current_tenant.get()


def reset_current_tenant(token):
    _current_tenant.reset(token)
