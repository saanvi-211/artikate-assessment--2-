"""
Celery's eager mode does not loop retries for you - self.retry() under
apply() just raises/returns a Retry once, the same way the real worker
would hand a retried task back to the broker rather than looping in
place. So to exercise the full retry -> backoff -> dead-letter chain in
a test without running an actual worker, this helper drives that loop
itself, the way the worker would across successive deliveries of the
same task.
"""
from celery.exceptions import Retry


def run_task_to_completion(task, args, max_attempts=10):
    """Repeatedly `.apply()`s a bound task, feeding the retry count back in
    each time, until it returns a real result or gives up."""
    retries = 0
    for _ in range(max_attempts):
        result = task.apply(args=args, retries=retries, throw=False)
        if result.state == "RETRY":
            retries += 1
            continue
        if result.state == "FAILURE":
            result.get()  # re-raises, surfaces the real error in test output
        return result.get()
    raise AssertionError(f"task did not settle after {max_attempts} simulated deliveries")
