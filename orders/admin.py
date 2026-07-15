from django.contrib import admin
from .models import Customer, Order, OrderItem


class OrderItemInline(admin.TabularInline):
    model = OrderItem
    extra = 0


@admin.register(Order)
class OrderAdmin(admin.ModelAdmin):
    list_display = ("id", "customer", "status", "total_amount", "created_at")
    list_select_related = ("customer", "customer__user")
    list_filter = ("status",)
    inlines = [OrderItemInline]


admin.site.register(Customer)
