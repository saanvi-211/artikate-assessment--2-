from rest_framework.generics import ListAPIView
from rest_framework import serializers
from .models import Order


class TenantOrderSerializer(serializers.ModelSerializer):
    class Meta:
        model = Order
        fields = ["id", "reference", "amount", "created_at", "client"]


class OrderListView(ListAPIView):
    """
    Notice there is no tenant filtering here at all. That's the point -
    Order.objects.all() already only returns the current tenant's rows
    because of TenantManager. A dev who forgets to filter by tenant here
    still can't leak data through this endpoint.
    """
    serializer_class = TenantOrderSerializer
    queryset = Order.objects.all()
