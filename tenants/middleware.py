from django.http import HttpResponseForbidden
from .context import set_current_tenant, reset_current_tenant
from .models import Tenant


class TenantMiddleware:
    """
    Resolves the tenant for the request and binds it to the contextvar for
    the lifetime of that request, then unbinds it in a finally block so it
    can never leak into whatever request/task runs next on the same worker.

    Resolution order:
      1. X-Tenant-ID header carrying a JWT-derived tenant claim (the app
         puts this on requests after auth; verifying the JWT itself happens
         upstream in the auth middleware, not here - this middleware just
         trusts the header once it's been through that)
      2. subdomain, e.g. acme.ourapp.com -> subdomain "acme"

    Header takes priority because the mobile apps and server-to-server
    calls don't have a meaningful subdomain to key off.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        tenant = self._resolve_tenant(request)

        if tenant is None and self._requires_tenant(request):
            return HttpResponseForbidden("No tenant could be resolved for this request.")

        token = set_current_tenant(tenant)
        try:
            response = self.get_response(request)
        finally:
            # Always reset, even on an exception - this is the part that's
            # easy to get wrong and would defeat the whole isolation guarantee
            # under a threading-based server if a worker thread got reused
            # with stale tenant state still attached.
            reset_current_tenant(token)
        return response

    def _resolve_tenant(self, request):
        tenant_id = request.headers.get("X-Tenant-ID")
        if tenant_id:
            return Tenant.objects.filter(pk=tenant_id).first()

        host = request.get_host().split(":")[0]
        parts = host.split(".")
        if len(parts) >= 3:  # acme.ourapp.com
            return Tenant.objects.filter(subdomain=parts[0]).first()

        return None

    def _requires_tenant(self, request):
        # Only the tenant-scoped endpoints (tenants app) need a resolved
        # tenant. Section 1's /api/orders/ is a separate, non-tenant-aware
        # app and shouldn't be blocked by this middleware just because it
        # happens to run in the same project - admin and silk are exempt
        # for the same reason. I caught this the hard way: it 403'd the
        # Section 1 endpoint entirely until this fix, since the original
        # version treated "everything except admin/silk" as tenant-required.
        return request.path.startswith("/api/tenant-orders")
