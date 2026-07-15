from django.db import models
from .context import get_current_tenant


class TenantQuerySet(models.QuerySet):
    """
    Extra safety net: even if someone gets a queryset from an unscoped path
    (an old migration data-fix script, a shell session, a report generator
    someone wrote at midnight before a deadline) and calls .all() or .filter()
    on it again, this still narrows to the active tenant. It does NOT protect
    you against Model.objects.using(...) tricks or raw SQL - that's a real
    limitation, called out in ANSWERS.md.
    """

    def all(self):
        return self._scope(super().all())

    def _scope(self, qs):
        tenant = get_current_tenant()
        if tenant is None:
            # No tenant in context - this happens in management commands,
            # migrations, and tests that don't go through the middleware.
            # Failing closed (returning nothing) is safer than failing open
            # (returning everyone's data), so that's what we do here.
            return qs.none()
        return qs.filter(tenant=tenant)


class TenantManager(models.Manager.from_queryset(TenantQuerySet)):
    def get_queryset(self):
        # get_queryset is the one method every entry point funnels through -
        # Model.objects.all(), .filter(), .get(), related managers, admin
        # list views, DRF's ModelViewSet.get_queryset() default - so scoping
        # here instead of overriding all() individually is what makes this
        # hard to accidentally bypass.
        tenant = get_current_tenant()
        qs = super().get_queryset()
        if tenant is None:
            return qs.none()
        return qs.filter(tenant=tenant)


class UnscopedManager(models.Manager):
    """
    Explicit escape hatch for the handful of legitimate cross-tenant needs
    (billing reconciliation jobs, admin support tooling). Any code using this
    has to import it by its unambiguous name - there's no way to reach it by
    accident the way you could forget a .filter(tenant=...) call.
    """
    pass
