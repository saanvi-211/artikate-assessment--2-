from django.db import models


class DeadLetter(models.Model):
    """
    Where jobs land after they've exhausted retries. Deliberately a plain
    DB table instead of a Redis list - Redis is fine for transient queue
    state but I want dead letters to survive a `redis-cli flushall` someone
    runs while debugging something unrelated, and to be queryable/filterable
    from the admin without writing a Redis scan script.
    """
    task_name = models.CharField(max_length=255)
    payload = models.JSONField()
    error = models.TextField()
    attempts = models.PositiveIntegerField()
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.task_name} failed after {self.attempts} attempts"
