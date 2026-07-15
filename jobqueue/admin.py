from django.contrib import admin
from .models import DeadLetter


@admin.register(DeadLetter)
class DeadLetterAdmin(admin.ModelAdmin):
    list_display = ("task_name", "attempts", "created_at")
    readonly_fields = ("task_name", "payload", "error", "attempts", "created_at")
