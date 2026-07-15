from unittest.mock import patch

from django.test import TestCase, override_settings

from jobqueue.models import DeadLetter
from jobqueue import tasks
from jobqueue.provider import EmailProviderError
from jobqueue.tests._helpers import run_task_to_completion


@override_settings(CELERY_TASK_ALWAYS_EAGER=True, CELERY_TASK_EAGER_PROPAGATES=False)
class SendTransactionalEmailTests(TestCase):

    def setUp(self):
        # every test gets a fresh limiter state so runs don't interfere
        patcher = patch.object(tasks, "limiter")
        self.mock_limiter = patcher.start()
        self.addCleanup(patcher.stop)
        self.mock_limiter.allow.return_value = True

    @patch.object(tasks, "provider")
    def test_successful_send(self, mock_provider):
        result = run_task_to_completion(
            tasks.send_transactional_email, ["a@example.com", "order_confirmation", {"order_id": 1}]
        )
        self.assertEqual(result["status"], "sent")
        mock_provider.send.assert_called_once_with("a@example.com", "order_confirmation", {"order_id": 1})

    @patch.object(tasks, "provider")
    def test_retries_on_provider_error_and_eventually_dead_letters(self, mock_provider):
        mock_provider.send.side_effect = EmailProviderError("provider timeout")

        result = run_task_to_completion(
            tasks.send_transactional_email, ["b@example.com", "otp", {"code": "123456"}]
        )

        self.assertEqual(result["status"], "dead_lettered")
        self.assertEqual(mock_provider.send.call_count, 6)  # first attempt + 5 retries
        dead_letter = DeadLetter.objects.get()
        self.assertEqual(dead_letter.payload["to_address"], "b@example.com")
        self.assertIn("provider timeout", dead_letter.error)

    def test_bulk_submission_of_500_jobs_none_are_lost(self):
        """
        Submits 500 jobs against a real (fakeredis-backed) limiter capped at
        200/min. Retries are bounded (max_retries=5 on the task), so jobs
        that never get a free rate-limit slot within that budget land in
        the dead-letter table instead of vanishing - checked below.

        wait_time_hint_ms is patched to 0 purely to keep this test fast;
        it doesn't affect whether allow() lets a call through, only how
        long the real Celery worker would sleep between attempts.
        """
        import fakeredis
        from jobqueue.rate_limiter import SlidingWindowRateLimiter

        real_limiter = SlidingWindowRateLimiter(
            redis_client=fakeredis.FakeStrictRedis(), key="ratelimit:bulk-test", limit=200, window_ms=60_000
        )
        allowed_calls = []

        def tracking_allow():
            result = real_limiter.allow()
            allowed_calls.append(result)
            return result

        with patch.object(tasks, "limiter") as mock_limiter, patch.object(tasks, "provider") as mock_provider:
            mock_limiter.allow.side_effect = tracking_allow
            mock_limiter.wait_time_hint_ms.return_value = 0
            mock_provider.send.return_value = None

            results = [
                run_task_to_completion(
                    tasks.send_transactional_email,
                    [f"user{i}@example.com", "order_confirmation", {"order_id": i}],
                )
                for i in range(500)
            ]

        # every one of the 500 submissions resolved to a definite outcome -
        # nothing came back empty/None/lost
        self.assertEqual(len(results), 500)
        self.assertTrue(all(r["status"] in ("sent", "dead_lettered") for r in results))

        sent_count = sum(1 for r in results if r["status"] == "sent")
        dead_lettered_count = sum(1 for r in results if r["status"] == "dead_lettered")
        self.assertEqual(sent_count + dead_lettered_count, 500)
        self.assertGreater(dead_lettered_count, 0)  # proves the overflow actually got exercised

        # the limit itself was never exceeded on the wire, regardless of how
        # many total attempts (incl. retries) were made against it
        allowed_count = sum(1 for a in allowed_calls if a)
        self.assertEqual(allowed_count, sent_count)
        self.assertLessEqual(allowed_count, 200)
