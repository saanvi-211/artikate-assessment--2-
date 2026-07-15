import logging

from celery import shared_task
from celery.exceptions import MaxRetriesExceededError

from .models import DeadLetter
from .rate_limiter import SlidingWindowRateLimiter
from .provider import EmailProviderClient, EmailProviderError

logger = logging.getLogger(__name__)

limiter = SlidingWindowRateLimiter()
provider = EmailProviderClient()


@shared_task(
    bind=True,
    max_retries=5,
    # acks_late + reject_on_worker_lost (set globally in settings.py) is what
    # actually answers the SIGKILL question from the brief - see ANSWERS.md.
    acks_late=True,
)
def send_transactional_email(self, to_address: str, template: str, context: dict):
    """
    Sends one transactional email, respecting the 200/min provider cap.

    Two different failure paths handled differently on purpose:
      - rate limit not available right now -> retry soon, this isn't the
        job's fault and shouldn't count against it as a "real" failure
      - provider actually rejected/errored on the send -> exponential
        backoff retry, and after max_retries, dead-letter it
    """
    if not limiter.allow():
        wait_ms = limiter.wait_time_hint_ms()
        # short countdown, not a time.sleep() - the worker is freed up to
        # pull other work while this one waits in the queue. Bounded by the
        # task's normal max_retries rather than retrying forever - if the
        # limiter is still full after 5 backoffs something upstream is
        # wrong (e.g. the limit key never expiring), and piling up infinite
        # retries would just hide that.
        try:
            raise self.retry(countdown=max(wait_ms / 1000, 0.5))
        except MaxRetriesExceededError:
            DeadLetter.objects.create(
                task_name=self.name,
                payload={"to_address": to_address, "template": template, "context": context},
                error="rate limit never freed up within retry budget",
                attempts=self.request.retries,
            )
            return {"status": "dead_lettered", "to_address": to_address}

    try:
        provider.send(to_address, template, context)
    except EmailProviderError as exc:
        logger.warning("send failed for %s: %s (attempt %s)", to_address, exc, self.request.retries)
        try:
            # Not passing exc= here on purpose - retry() re-raises whatever
            # you hand it via exc once retries are exhausted instead of
            # MaxRetriesExceededError, which would skip right past the
            # except clause below. Letting retry() raise its own
            # MaxRetriesExceededError is what we actually want to catch.
            raise self.retry(countdown=2 ** self.request.retries)
        except MaxRetriesExceededError:
            DeadLetter.objects.create(
                task_name=self.name,
                payload={"to_address": to_address, "template": template, "context": context},
                error=str(exc),
                attempts=self.request.retries,
            )
            logger.error("dead-lettered send to %s after %s attempts", to_address, self.request.retries)
            return {"status": "dead_lettered", "to_address": to_address}

    return {"status": "sent", "to_address": to_address}
