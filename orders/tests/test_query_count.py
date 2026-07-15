from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIRequestFactory

from orders.models import Customer, Order, OrderItem
from orders.views import OrderSummaryView, OrderSummaryViewBroken

User = get_user_model()


class OrderSummaryQueryCountTests(TestCase):
    """
    This is the test that would've caught the regression before it shipped.
    Numbers below are what I actually measured locally (sqlite, 5 orders,
    3 items each) - see INCIDENT_LOG.md for the silk output on Postgres
    with 200+ orders, which is where the timeout actually showed up.
    """

    @classmethod
    def setUpTestData(cls):
        for i in range(5):
            user = User.objects.create_user(username=f"cust{i}", password="x")
            customer = Customer.objects.create(user=user, phone="9999900000")
            order = Order.objects.create(customer=customer, total_amount="499.00")
            for j in range(3):
                OrderItem.objects.create(order=order, product_name=f"item-{j}", quantity=1, unit_price="100.00")

    def test_broken_view_query_count_scales_with_order_count(self):
        factory = APIRequestFactory()
        request = factory.get("/api/orders/summary/")

        with self.assertNumQueries(1 + 1 + 5 + 5 + 5):
            # 1 pagination COUNT(*), 1 for the order list itself, then per
            # row: customer, customer.user, items.count() - 15 extra queries
            # for 5 orders, and this grows 1:1 with order count. This is the
            # shape that turned into a 30s timeout at 200+ orders.
            view = OrderSummaryViewBroken.as_view()
            response = view(request)
            response.render()

    def test_fixed_view_query_count_is_constant(self):
        factory = APIRequestFactory()
        request = factory.get("/api/orders/summary/")

        # 1 pagination COUNT(*), 1 for the order list with customer +
        # customer.user folded in via select_related, 1 for
        # prefetch_related('items') - three queries total, and it stays at
        # three no matter how many orders are on the page.
        with self.assertNumQueries(3):
            view = OrderSummaryView.as_view()
            response = view(request)
            response.render()

        self.assertEqual(len(response.data["results"]), 5)
        self.assertEqual(response.data["results"][0]["item_count"], 3)
