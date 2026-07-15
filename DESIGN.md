# DESIGN.md — Rate-Limited Async Job Queue

## Architecture: Celery + Redis vs. Django-Q vs. custom

**Celery + Redis** — what I went with.
- Pros: mature retry/backoff primitives (`autoretry_for`, `self.retry`,
  `max_retries`), `acks_late` + `task_reject_on_worker_lost` give a real
  answer to the SIGKILL question (see below), and Redis as broker is a
  natural fit since I'm already using Redis for the rate limiter — one
  moving part instead of two.
- Cons: genuinely more moving parts than Django-Q for a project this size
  (need a running worker process, `celery beat` if I ever need scheduled
  tasks, more config surface). For a solo dev on a small project this is a
  real cost, not a hypothetical one.

**Django-Q** (or Django-Q2)
- Pros: simpler ops story — it can run against the Django ORM directly as
  a broker, no separate Redis instance needed for the queue itself
  (although I'd still want Redis for the rate limiter, so that "simplicity"
  win partly evaporates here).
- Cons: smaller ecosystem, and the retry/backoff story is less
  battle-tested at the "2000 requests in 10 seconds" burst scale the brief
  describes. I've used it before for cron-style periodic tasks, never for
  a bursty high-throughput queue, and didn't want this assessment to be
  where I find out its limits.

**Custom (asyncio + Redis lists, no Celery)**
- Pros: full control, no framework retry-semantics to fight against, could
  be genuinely lighter weight.
- Cons: reinventing dead-letter handling, worker supervision, and
  visibility timeouts is exactly the kind of thing that's fun to build and
  a liability to maintain. Given the brief explicitly says "don't
  over-engineer," writing a bespoke reliable queue from scratch felt like
  the wrong call for what's asked.

**Chosen: Celery + Redis.** The email-sending domain (retries, backoff,
dead letters, a hard external rate cap) is exactly Celery's home turf, and
I'd rather lean on a well-tested retry implementation than write my own for
something that pages someone at 2am if it's wrong.

## Rate limiter: sliding window over token bucket / fixed window

Went with **Option B — sorted set + `ZREMRANGEBYSCORE`**.

- **Fixed window** (`INCR` + `EXPIRE`) is the simplest to write but has a
  real edge case at window boundaries: with a 200/min cap, 200 requests at
  `0:59` and another 200 at `1:01` both fit within their respective fixed
  windows but land within 2 seconds of each other — 400 requests to a
  provider capped at 200/min. Given the brief calls out a hard external
  limit (risk of the provider throttling or banning the account), I didn't
  want that edge case in production.
- **Token bucket** would also solve the boundary problem, but needs either
  a background refill process, or a script that computes elapsed-time-based
  refill inline (workable, but ends up being roughly the same complexity
  as the sorted set approach, with an extra "refill rate" concept to get
  right). Sliding window gets equivalent correctness with one data
  structure and no separate refill logic.
- **Sliding window** (chosen): every allowed request is a scored entry in a
  Redis sorted set, score = timestamp in ms. Each check first trims
  anything older than the window, then checks the remaining count against
  the limit. This is exact — no boundary double-counting — at the cost of
  the sorted set holding up to `limit` entries at once (200 entries here,
  which is nothing).

### Atomicity

The check (`ZREMRANGEBYSCORE` + `ZCARD`) and the write (`ZADD`) happen
inside a single Lua script (`jobqueue/lua/sliding_window.lua`), executed
via Redis `EVAL`/`EVALSHA`. Redis runs the whole script as one atomic unit —
no other client's command can interleave between the count check and the
add. Without this, two Celery workers could both read "199 currently in
the window," both decide they're clear to send, and both add — 201 sends
from a limiter that's supposed to cap at 200. A plain `MULTI/EXEC` pipeline
doesn't help here because the check result (how many entries currently
exist) has to influence whether the write happens at all — that's a
conditional, and pipelines execute unconditionally. Lua is the right tool
specifically because the logic is "read, decide, maybe write" as one step.

### Fail open vs. fail closed

If Redis itself is unreachable, `SlidingWindowRateLimiter.allow()` catches
`redis.exceptions.RedisError` and returns `False` — **fails closed**. For
this specific domain (a provider that will throttle or suspend the account
if you blow past its cap), the cost of a delayed email is much lower than
the cost of losing *all* email sending because the provider suspended the
integration. A different domain — say, a permissive internal rate limit
whose only purpose is protecting your own DB from a single misbehaving
client — might reasonably fail open instead. I made this decision
domain-by-domain rather than as a blanket policy.

## SIGKILL / worker crash mid-run

`acks_late=True` (Section 2 requirement) + `task_reject_on_worker_lost=True`
(set globally in `config/settings.py`) together mean: the broker only
marks a task as *acknowledged* (safe to discard) after the task function
returns, not when the worker picks it up. If a worker is SIGKILL'd
mid-task, the task was never acked, so Redis-as-broker re-delivers it to
another worker. `task_reject_on_worker_lost` additionally makes Celery
explicitly requeue (rather than silently drop) tasks whose worker
connection is lost mid-execution, which matters for the exact "worker
crashes mid-run" case in the brief rather than just "worker never picked
it up."

The trade-off this creates, and it's a real one: a task that partially
completes its side effects before the crash (e.g. it called the email
provider's API successfully, then the worker was killed before writing
its Celery "done" state) will run again from the top on redelivery — this
is at-least-once delivery, not exactly-once. For sending email specifically
this means a customer could occasionally get a duplicate order confirmation
in an unlucky crash-timing scenario. I didn't add idempotency keys
(deduping on a provider-side idempotency token, or a local
"already-sent" table keyed on order id) because the brief didn't ask for
exactly-once semantics and it would have meaningfully expanded scope, but
it's the first thing I'd add if duplicate sends turned out to matter in
practice.
