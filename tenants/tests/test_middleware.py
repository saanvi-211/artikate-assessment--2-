from django.test import TestCase, RequestFactory
from tenants.context import get_current_tenant
from tenants.middleware import TenantMiddleware
from tenants.models import Tenant


class TenantMiddlewareTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.tenant = Tenant.objects.create(name="Acme", subdomain="acme")

    def test_resolves_tenant_from_header_and_cleans_up_after(self):
        seen = {}

        def fake_view(request):
            seen["tenant"] = get_current_tenant()
            from django.http import HttpResponse
            return HttpResponse("ok")

        middleware = TenantMiddleware(fake_view)
        request = RequestFactory().get("/api/tenant-orders/", HTTP_X_TENANT_ID=str(self.tenant.pk))
        middleware(request)

        self.assertEqual(seen["tenant"], self.tenant)
        # after the middleware returns, context must be clear again
        self.assertIsNone(get_current_tenant())

    def test_missing_tenant_on_the_tenant_scoped_endpoint_is_forbidden(self):
        def fake_view(request):
            from django.http import HttpResponse
            return HttpResponse("ok")

        middleware = TenantMiddleware(fake_view)
        request = RequestFactory().get("/api/tenant-orders/")
        response = middleware(request)
        self.assertEqual(response.status_code, 403)

    def test_admin_path_is_exempt_from_requiring_a_tenant(self):
        def fake_view(request):
            from django.http import HttpResponse
            return HttpResponse("ok")

        middleware = TenantMiddleware(fake_view)
        request = RequestFactory().get("/admin/")
        response = middleware(request)
        self.assertEqual(response.status_code, 200)

    def test_section_1_orders_api_is_not_gated_by_tenant_resolution(self):
        # Regression test - the first version of this middleware treated
        # "everything except /admin and /silk" as requiring a tenant, which
        # silently 403'd Section 1's /api/orders/summary/ since that app has
        # nothing to do with tenants. Found this while generating profiler
        # evidence for Section 1, not from a unit test - which is exactly
        # why it's here now.
        def fake_view(request):
            from django.http import HttpResponse
            return HttpResponse("ok")

        middleware = TenantMiddleware(fake_view)
        request = RequestFactory().get("/api/orders/summary/")
        response = middleware(request)
        self.assertEqual(response.status_code, 200)
