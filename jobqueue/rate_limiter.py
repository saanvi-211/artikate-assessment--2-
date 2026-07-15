import time
import uuid
from pathlib import Path

import redis
from django.conf import settings

_LUA_PATH = Path(__file__).parent / "lua" / "sliding_window.lua"


class SlidingWindowRateLimiter:
    """
    Redis sorted-set sliding window limiter. Chose this over the other two
    options from the brief - reasoning is in DESIGN.md, short version:
    fixed-window (INCR + EXPIRE) lets through up to 2x the limit right at
    the window boundary, which with a hard third-party cap of 200/min is
    exactly the kind of edge case that gets you rate-limited or banned by
    the provider. Token bucket is a good fit too but needs a background
    refill process or a more involved script to model the refill rate
    correctly; the sorted set gets the same correctness with one data
    structure and no separate refill timer.

    Atomicity comes from the Lua script - Redis runs the whole script as a
    single operation, so there's no window between "check the count" and
    "add my entry" for another worker to sneak into. A plain
    ZCARD-then-ZADD from Python without the script would have exactly that
    race under the burst load described in the brief (2000 requests in 10s).
    """

    def __init__(self, redis_client=None, key="ratelimit:email_send", limit=200, window_ms=60_000):
        self.client = redis_client or redis.Redis.from_url(settings.REDIS_URL)
        self.key = key
        self.limit = limit
        self.window_ms = window_ms
        self._script = self.client.register_script(_LUA_PATH.read_text())

    def allow(self) -> bool:
        """Returns True if this call is allowed to proceed right now."""
        now_ms = int(time.time() * 1000)
        member = f"{now_ms}:{uuid.uuid4().hex}"
        try:
            result = self._script(keys=[self.key], args=[now_ms, self.window_ms, self.limit, member])
        except redis.exceptions.RedisError:
            # Fail-open vs fail-closed is a real product decision, not just
            # an implementation detail - see DESIGN.md. For transactional
            # email specifically we fail CLOSED: if Redis is down we'd
            # rather delay/retry sends than risk blowing through the
            # provider's 200/min cap and getting the account throttled or
            # suspended, which would stop every email, not just these ones.
            return False
        return bool(result)

    def wait_time_hint_ms(self) -> int:
        """
        Rough hint for how long to back off before retrying, used by the
        Celery task's countdown rather than a tight retry loop. Not exact -
        just "when does the oldest entry in the window fall out of it".
        """
        oldest = self.client.zrange(self.key, 0, 0, withscores=True)
        if not oldest:
            return 0
        _, oldest_score = oldest[0]
        now_ms = int(time.time() * 1000)
        remaining = int(oldest_score) + self.window_ms - now_ms
        return max(remaining, 250)
