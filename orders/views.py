from rest_framework.generics import ListAPIView
from rest_framework.pagination import PageNumberPagination

from .models import Order
from .serializers import OrderSummarySerializer


class SummaryPagination(PageNumberPagination):
    page_size = 20
    max_page_size = 100


class OrderSummaryViewBroken(ListAPIView):
    """
    This is the view as it existed right after the deployment that broke things.
    Kept here (unused in urls.py) purely so the regression is reproducible -
    see INCIDENT_LOG.md for how this was found.

    Nothing about *this* code changed in the deploy. What changed was that
    OrderSummarySerializer.get_item_count started getting called, which calls
    obj.items.count() - one query per order, per request. A customer dashboard
    with 200+ orders means 200+ extra round trips to Postgres.
    """
    serializer_class = OrderSummarySerializer
    pagination_class = SummaryPagination

    def get_queryset(self):
        return Order.objects.all().order_by("-created_at")


class OrderSummaryView(ListAPIView):
    """
    Fixed version - this is what's wired up in urls.py.

    select_related('customer', 'customer__user') collapses the customer_name /
    customer_phone lookups into the same query via a SQL JOIN (they're
    single-valued relations, so this is safe).

    Prefetch('items') can't be joined the same way because it's a reverse FK -
    joining would duplicate the Order row once per item. Instead prefetch_related
    runs a second query with `WHERE order_id IN (...)` for every order id in the
    current page, and Django caches the result on each instance. get_item_count()
    then reads that cache with len() instead of Count(), which matters because
    calling .count() on a prefetched related manager throws the cache away and
    re-hits the database - see ANSWERS.md for why we do it this way.
    """
    serializer_class = OrderSummarySerializer
    pagination_class = SummaryPagination

    def get_queryset(self):
        return (
            Order.objects
            .select_related("customer", "customer__user")
            .prefetch_related("items")
            .order_by("-created_at")
        )
