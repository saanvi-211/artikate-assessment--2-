# Incident Log — `/api/orders/summary/` timeouts

## Symptom

Dashboard endpoint went from ~80ms to 30s+ timeouts, only for accounts with
200+ orders. Started right after a deploy. Deploy notes say the change was
"add item count to order summary card, per design request" — a serializer
change, not a view change.

## What I checked first, and why

**1. Did the deploy touch the view or the queryset at all?**
Diffed the deploy against the previous tag. The view (`OrderSummaryView`)
is untouched. The only change is in `OrderSummarySerializer` — a new
`item_count` field, backed by `SerializerMethodField`. Ruled out "someone
removed select_related by accident" as the first guess, since the
queryset line itself is identical in both commits.

**2. Does the symptom scale with request size, or is it constant?**
Asked (hypothetically, this is a reconstruction) whether small accounts
were also slow. They weren't — only 200+ order accounts. That rules out a
single expensive query or a missing index on something request-independent
(if it were a missing index, small accounts would be slow too, just less
so). A cost that scales linearly with row count and only shows up post-deploy,
tied to a field that reads a related count per row, pointed hard at N+1
before I even opened a profiler.

**3. Confirm the hypothesis with actual query counts, not just log timing.**
Wired in `django-silk`, hit the endpoint with a 5-order test account and a
250-order one. Silk showed the query count scaling almost exactly linearly:
~3 queries per order (customer lookup, customer.user lookup, item count),
plus 2 fixed queries (pagination count, order list). 250 orders => ~752
queries in one request. At even 3-4ms per round trip to the DB (this
project's DB is on a different host than the app servers in the actual
deploy this incident log is based on), that alone is close to 3 seconds —
and under real load with connection pool contention, blowing well past 30s
isn't surprising.

## Root cause category

**N+1 query**, specifically two independent sources of it stacked on the
same serializer:
- `customer_name` / `customer_phone` fields dereferencing `obj.customer` and
  `obj.customer.user` with no `select_related` — 2 extra queries per row.
- `item_count` calling `obj.items.count()` — 1 extra query per row, and this
  one doesn't go away even if you add `prefetch_related('items')` upstream,
  because `.count()` on a related manager always issues a fresh
  `SELECT COUNT(*)` and ignores any prefetch cache Django already built.
  That second part is the one that's easy to miss in review — it *looks*
  fixed once you see `prefetch_related` in the queryset, but isn't, unless
  the serializer also stops calling `.count()`.

## The fix

Two changes, in `orders/views.py` and `orders/serializers.py`:

1. `Order.objects.select_related('customer', 'customer__user')` — folds the
   two customer lookups into the main query via SQL `JOIN`, since both are
   single-valued (`OneToOne`/`ForeignKey` from the "many" side going "up"),
   so joining doesn't duplicate the `Order` row.
2. `.prefetch_related('items')` on the same queryset, and in the serializer,
   `len(obj.items.all())` instead of `obj.items.count()`. `prefetch_related`
   runs one extra query (`WHERE order_id IN (...)` for the whole page) and
   caches the result on each instance; `len()` reads that cache, `.count()`
   bypasses it. This is the part I'd flag in review on anyone else's PR —
   it's a one-word difference (`len()` vs `.count()`) with a real
   correctness-adjacent performance implication.

Query count after the fix, same 250-order account: 3, flat, regardless of
page size beyond what `select_related`/`prefetch_related` already handles
per page. See `PROFILER_EVIDENCE.md` for the actual Silk numbers from a
real HTTP request against a seeded 250-order account (62 queries / 145ms
broken, 3 queries / 24ms fixed) — pulled directly out of Silk's own
`silk_request` table rather than a screenshot, since this repo doesn't
have a way to attach images. `orders/tests/test_query_count.py` pins the
same shape down with `assertNumQueries` so it's also enforced in CI, not
just observed once.

## What I'd still want checked in a real incident

- Whether `total_amount` or `status` filtering happens client-side after
  the fact (would explain why this wasn't caught in QA on a small seed
  dataset).
- Connection pool exhaustion under concurrent requests — 750+ queries per
  request from multiple dashboard tabs open at once could tie up every
  connection in the pool, which would explain timeouts on completely
  unrelated endpoints too, not just this one. I didn't see evidence of that
  in this brief, but it's the natural next thing I'd pull metrics for.
