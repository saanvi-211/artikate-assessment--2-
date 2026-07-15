from django.urls import path
from .views import OrderListView

urlpatterns = [
    path("tenant-orders/", OrderListView.as_view(), name="tenant-order-list"),
]
