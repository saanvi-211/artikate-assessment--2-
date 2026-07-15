from django.test import TestCase
from tenants.context import set_current_tenant, reset_current_tenant
from tenants.models import Tenant, Client, Order


class TenantIsolationTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.tenant_a = Tenant.objects.create(name="Acme", subdomain="acme")
        cls.tenant_b = Tenant.objects.create(name="Globex", subdomain="globex")

        cls.client_a = Client.objects.create(tenant=cls.tenant_a, name="Alice", email="alice@acme.test")
        cls.client_b = Client.objects.create(tenant=cls.tenant_b, name="Bob", email="bob@globex.test")

        # created via the unscoped manager because at setup time there's no
        # request context / current tenant bound yet
        Order.all_tenants.create(tenant=cls.tenant_a, client=cls.client_a, reference="A-001", amount="100.00")
        Order.all_tenants.create(tenant=cls.tenant_b, client=cls.client_b, reference="B-001", amount="200.00")

    def test_tenant_a_only_sees_its_own_orders(self):
        token = set_current_tenant(self.tenant_a)
        try:
            refs = list(Order.objects.values_list("reference", flat=True))
        finally:
            reset_current_tenant(token)
        self.assertEqual(refs, ["A-001"])

    def test_tenant_b_cannot_see_tenant_a_data_through_any_orm_call(self):
        token = set_current_tenant(self.tenant_b)
        try:
            # .all()
            self.assertNotIn("A-001", list(Order.objects.all().values_list("reference", flat=True)))
            # .filter() with an unrelated condition
            self.assertNotIn(
                "A-001",
                list(Order.objects.filter(amount__gte=0).values_list("reference", flat=True)),
            )
            # .get() by pk - proves scoping survives a direct primary-key lookup,
            # which is the case people most often assume is "safe" and forget
            a_order = Order.all_tenants.get(reference="A-001")
            with self.assertRaises(Order.DoesNotExist):
                Order.objects.get(pk=a_order.pk)
        finally:
            reset_current_tenant(token)

    def test_no_tenant_in_context_returns_nothing_not_everything(self):
        # simulates a management command / shell session that never went
        # through the middleware - this is the "fail closed" behaviour
        self.assertEqual(list(Order.objects.all()), [])

    def test_calling_all_directly_does_not_bypass_scoping(self):
        token = set_current_tenant(self.tenant_a)
        try:
            all_refs = list(Order.objects.all().values_list("reference", flat=True))
        finally:
            reset_current_tenant(token)
        self.assertEqual(all_refs, ["A-001"])
