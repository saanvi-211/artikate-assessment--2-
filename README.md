# Artikate Studio — Backend Assessment

Submission by Saanvi Sarraf.

VIDEO LINK- https://drive.google.com/file/d/1ROptV0G5o7xAcnc7nQb87R2GgfNdzwvQ/view?usp=sharing

Four sections, all attempted. Section 5 (Loom) skipped — ran out of time
and didn't want to submit a rushed recording, figured a clean written
submission was the better use of the last hour.

Repo layout, in case it's not obvious from the names:

- `orders/` — Section 1 (the N+1 regression)
- `jobqueue/` — Section 2 (rate-limited async queue)
- `tenants/` — Section 3 (multi-tenant isolation)
- `INCIDENT_LOG.md` — Section 1 investigation writeup
- `PROFILER_EVIDENCE.md` — real django-silk numbers for Section 1 (62 queries → 3, 145ms → 24ms, on a seeded 250-order account)
- `DESIGN.md` — Section 2 architecture decisions
- `ANSWERS.md` — Section 4 (answered A and C)

## Setup (should be under 5 minutes)

**macOS / Linux:**

```bash
git clone <this repo>
cd artikate-assessment
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
python manage.py migrate
python manage.py test
```

**Windows (PowerShell):**

```powershell
git clone <this repo>
cd artikate-assessment
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
python manage.py migrate
python manage.py test
```

If `Activate.ps1` refuses to run (execution policy error), either run
`Set-ExecutionPolicy -Scope Process -ExecutionPolicy RemoteSigned` first, or
use `.\venv\Scripts\activate.bat` from `cmd.exe` instead of PowerShell.

Needs **Python 3.10+**. Check with `python --version` before installing —
if pip can't find a matching Django version, that's almost always an old
Python underneath, not a broken requirements file.

That last command runs everything — 16 tests across all three sections,
should finish in ~7 seconds. No Postgres or a running Redis needed for the
tests; the rate limiter tests run against `fakeredis` (with `lupa` installed
so the Lua script actually executes rather than being stubbed out — more on
that below), and the Celery tests run in eager mode.

To actually browse the API:

```bash
python manage.py migrate
python manage.py createsuperuser
python manage.py runserver
```

Then:
- `http://localhost:8000/admin/` — Django admin
- `http://localhost:8000/silk/` — query profiler UI (see Section 1)
- `http://localhost:8000/api/orders/summary/` — the fixed endpoint from Section 1

The tenant endpoint (`/api/tenant-orders/`) needs an `X-Tenant-ID` header or
a subdomain to resolve against, and will 403 without one — that's
intentional, see `tenants/middleware.py`.

### If you actually want to run the Celery side for real

This needs a real Redis running locally (`redis-server` on 6379, or
`docker run -p 6379:6379 redis`). Nothing in the test suite depends on
this — it's only for manually poking at the queue.

```bash
celery -A config worker -l info
```

Then from a `python manage.py shell`:

```python
from jobqueue.tasks import send_transactional_email
for i in range(50):
    send_transactional_email.delay(f"user{i}@test.com", "order_confirmation", {"order_id": i})
```

Watch the worker log — you'll see roughly 200 go through per minute and the
rest sitting in retry/backoff.

## A note on `fakeredis` + Lua

The rate limiter (Section 2) uses a Lua script via Redis's `EVAL` for
atomicity — I didn't want to ship a `ZCARD` then `ZADD` from two separate
round trips, because that's exactly the race condition the brief is
describing with the 2000-requests-in-10-seconds burst. `fakeredis` doesn't
run Lua scripts unless the `lupa` package (a Python↔LuaJIT binding) is also
installed, otherwise `EVALSHA`/`EVAL` just 404 as "unknown command". Cost
me about 40 minutes tracking that down the first time a test silently
returned `False` for every single call instead of erroring properly — see
the comment in `jobqueue/rate_limiter.py` on why it fails closed on Redis
errors, which is exactly what was masking this. `requirements.txt` pins
`lupa` so this doesn't bite whoever runs this next.

## Known gaps / things I didn't do

- No Postgres migration path is included — everything runs on sqlite for
  the assessment. Section 1's `INCIDENT_LOG.md` describes what I checked on
  a Postgres-backed staging copy of this same schema, but the repo itself
  doesn't include a docker-compose for Postgres since the brief said local
  setup on sqlite was fine.
- The email provider in `jobqueue/provider.py` is a stub — the brief didn't
  name a real one, so I didn't want to guess and wire up a fake SendGrid
  integration that looks more finished than it is. Tests mock this class
  directly.
- I only answered two of the three Section 4 questions (A and C), as the
  brief allows.
- Async view support for tenant scoping (the `contextvars` piece) is
  explained in `ANSWERS.md` but I didn't build an actual async view to
  demonstrate it, since the rest of the project is sync DRF and adding one
  async view just for this felt like scope creep for a 4-6 hour assessment.
