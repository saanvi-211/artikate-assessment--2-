from django.db import models
from .managers import TenantManager, UnscopedManager


class Tenant(models.Model):
    name = models.CharField(max_length=255)
    subdomain = models.SlugField(unique=True)

    def __str__(self):
        return self.name


class Client(models.Model):
    """A tenant's own customer record - kept separate from orders.Customer
    from section 1 on purpose, see the note in Order below."""
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE, related_name="clients")
    name = models.CharField(max_length=255)
    email = models.EmailField()

    def __str__(self):
        return self.name


class Order(models.Model):
    """
    This is the scaffold from the brief, filled in. It's deliberately its own
    small model rather than reusing orders.Order from section 1 - that model
    has an unrelated N+1 bug to demonstrate and I didn't want the two
    sections' tests stepping on each other.
    """
    tenant = models.ForeignKey(Tenant, on_delete=models.CASCADE)
    client = models.ForeignKey(Client, on_delete=models.CASCADE, related_name="orders")
    reference = models.CharField(max_length=64)
    amount = models.DecimalField(max_digits=10, decimal_places=2)
    created_at = models.DateTimeField(auto_now_add=True)

    objects = TenantManager()
    all_tenants = UnscopedManager()  # deliberate, explicit escape hatch - see managers.py

    def __str__(self):
        return self.reference
