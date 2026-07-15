from django.contrib import admin
from .models import Tenant, Client, Order

admin.site.register(Tenant)
admin.site.register(Client)
admin.site.register(Order)
