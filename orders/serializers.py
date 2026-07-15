from rest_framework import serializers
from .models import Order, OrderItem


class OrderItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrderItem
        fields = ["product_name", "quantity", "unit_price"]


class OrderSummarySerializer(serializers.ModelSerializer):
    customer_name = serializers.CharField(source="customer.user.get_username")
    customer_phone = serializers.CharField(source="customer.phone")
    item_count = serializers.SerializerMethodField()

    class Meta:
        model = Order
        fields = ["id", "status", "total_amount", "created_at", "customer_name", "customer_phone", "item_count"]

    def get_item_count(self, obj):
        # obj.items.count() would issue a fresh SELECT COUNT(*) even when
        # prefetch_related('items') has already loaded everything - .count()
        # ignores the prefetch cache by design. len() on the already-fetched
        # queryset reuses it instead. This one line is the entire fix for
        # section 1, once select_related/prefetch_related is added upstream.
        return len(obj.items.all())
