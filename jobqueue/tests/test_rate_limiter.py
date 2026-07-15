import time
import uuid

import fakeredis
from django.test import TestCase

from jobqueue.rate_limiter import SlidingWindowRateLimiter


class SlidingWindowRateLimiterTests(TestCase):
    """
    Uses fakeredis so this runs in CI without a real Redis instance. The Lua
    script still executes for real against fakeredis's Redis-compatible
    engine, so this is testing the actual atomic logic, not a mock of it.
    """

    def setUp(self):
        self.redis = fakeredis.FakeStrictRedis()
        self.key = f"ratelimit:test:{uuid.uuid4().hex}"

    def test_allows_up_to_the_limit_then_blocks(self):
        limiter = SlidingWindowRateLimiter(redis_client=self.redis, key=self.key, limit=5, window_ms=60_000)
        results = [limiter.allow() for _ in range(7)]
        self.assertEqual(results, [True, True, True, True, True, False, False])

    def test_old_entries_fall_out_of_the_window(self):
        # Window widened from an earlier 200ms to 3s - on a slower machine
        # (first-call warmup in lupa's embedded LuaJIT, in particular) the
        # three back-to-back Redis round trips below could themselves eat
        # into a 200ms window and make the "still blocked" assertion flaky
        # depending purely on machine speed, which isn't what this test is
        # supposed to be checking.
        limiter = SlidingWindowRateLimiter(redis_client=self.redis, key=self.key, limit=2, window_ms=3000)
        self.assertTrue(limiter.allow())
        self.assertTrue(limiter.allow())
        self.assertFalse(limiter.allow())
        time.sleep(3.2)
        # the first two entries are now outside the 3s window
        self.assertTrue(limiter.allow())

    def test_500_submissions_never_exceed_the_limit_in_any_window(self):
        limiter = SlidingWindowRateLimiter(redis_client=self.redis, key=self.key, limit=200, window_ms=60_000)
        allowed_count = sum(1 for _ in range(500) if limiter.allow())
        # all 500 hit the same (effectively instantaneous) window in this test,
        # so exactly `limit` should be allowed through and the rest blocked
        self.assertEqual(allowed_count, 200)
        blocked_count = 500 - allowed_count
        self.assertEqual(blocked_count, 300)
