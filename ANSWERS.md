# Written Answers

## Section 3 — async failure modes of thread-local tenant scoping

I used `contextvars` from the start (`tenants/context.py`) rather than
`threading.local`, but here's the reasoning the brief asks for on why
thread-locals specifically break under async Django.

`threading.local` keys its storage on the current OS thread. That's a fine
assumption under WSGI, where each request typically owns one thread for
its whole lifetime. It falls apart under ASGI for two reasons:

1. **Thread reuse across requests.** Django's async views still run most
   ORM calls through `sync_to_async`, which executes on a thread pool
   (`asgiref`'s `SyncToAsync`), not a dedicated thread per request. Thread
   A might handle the DB call for request 1, then get reused for a DB call
   from request 2 while request 1 is still logically "in flight" waiting
   on other async work. If tenant context is stored in `threading.local`
   and never explicitly cleared, request 2's ORM call can pick up request
   1's tenant — a direct cross-tenant leak, and the exact failure this
   section says must never happen.
2. **A single request can hop threads mid-flight.** Even within one
   request, `await`-ing different things can resume execution on a
   different worker thread than where it started, depending on the event
   loop and thread pool state. `threading.local` set at the start of the
   request may simply not be visible anymore by the time a later `await`
   resumes on a different thread — the tenant "disappears," which in
   `TenantManager.get_queryset()` means it fails to the `.none()` branch
   (safe, but broken) or, worse, some other in-flight context bleeds in.

`contextvars.ContextVar` fixes both cases because Python's async machinery
copies the current `contextvars.Context` into every `Task` it creates, and
`sync_to_async` similarly propagates the calling context into the thread
pool call. The value follows the *logical* request through however many
threads or task-hops it takes, instead of being pinned to whichever OS
thread happens to be running at a given moment.

What I'd still change to make this fully async-safe: bind and reset the
context var inside actual ASGI middleware (`async def __call__`) rather
than the WSGI-style middleware I wrote for this assessment, since Django's
sync middleware gets adapted with its own `sync_to_async` wrapper that
introduces exactly the thread-hop risk described above at the one place
(the outermost middleware) where it matters most. The `contextvars` piece
in `tenants/context.py` doesn't need to change either way — it's the
binding/reset call site that needs to move into a real async middleware
for a genuinely async-first version of this project.

---

## Section 4A — Django Admin Performance (500,000+ records)

With the PK indexed, three other things I'd look at, in the order I'd
actually check them:

**1. Missing `list_select_related` on the `ModelAdmin`.** If any column in
`list_display` touches a `ForeignKey` (e.g. showing a related customer's
name), the admin issues one query per row to resolve it by default — the
same N+1 shape as Section 1, just inside `django.contrib.admin` instead of
a hand-written view. Fix: set `list_select_related = (...)` naming the FK
fields actually rendered in the list, so Django folds them into the main
query via `JOIN`.

**2. `search_fields` doing an unindexed `LIKE '%term%'` scan.** Admin search
by default builds an `icontains` filter, which for a leading wildcard can't
use a standard B-tree index and forces a sequential-ish scan across
500k+ rows. On Postgres I'd either add a `GIN` index with `pg_trgm` for
trigram search on the specific field, or if exact/prefix search is
acceptable, switch to `istartswith` semantics so a normal index can be
used.

**3. `list_display` computing a Python-side or `SerializerMethodField`-
style property per row (a model `@property` referenced in `list_display`,
or an annotation missing from the queryset).** Same root cause as Section 1
— any per-row Python computation that hits the DB (a `.count()`,
a related lookup) multiplies out across the full page. Fix: move the
computation into the queryset itself via `.annotate()` (e.g.
`Count('related_set')`) so it's one aggregate query instead of N.

I'd also check `list_per_page` (defaults to 100 — fine) and whether
`show_full_result_count` is enabled, since that setting runs a full
`COUNT(*)` on the *entire* filtered table on every admin page load — on
500k+ rows with active filters that don't hit an index well, that count
alone can be a meaningful chunk of the page's total time. Setting
`show_full_result_count = False` trades an exact "500,342 results" for an
approximate ">1000 results," but skips the expensive count.

---

## Section 4C — File Upload Security

Five attack vectors, Django-application-layer mitigations only (no
CDN/WAF):

**1. Executable content disguised as a media file (extension/content-type
spoofing).** A `.php` or `.jsp` file renamed to `photo.jpg`, or a valid
image with a polyglot payload appended. Mitigation: never trust the
client-supplied extension or `Content-Type` header. Validate actual file
content — Pillow's `Image.open(...).verify()` for images, or a
magic-byte/`python-magic` check for other types — and re-derive the
extension server-side from the detected type rather than the upload's
filename.

**2. Path traversal via a crafted filename** (`../../settings.py`, or a
filename containing null bytes to truncate an extension check). Mitigation:
never use the client-supplied filename directly for the storage path.
Django's `FileField`/`Storage` API already generates a safe internal name
by default (`get_available_name`), but if a custom `upload_to` callable
builds paths from user input, sanitize it explicitly (e.g.
`django.utils.text.get_valid_filename`) and store the original filename
only as metadata, never as part of the actual path.

**3. Unbounded upload size (resource exhaustion / DoS).** A multi-GB upload
tying up worker memory or disk. Mitigation: `FILE_UPLOAD_MAX_MEMORY_SIZE`
and `DATA_UPLOAD_MAX_MEMORY_SIZE` in settings to cap what Django will
buffer in memory before erroring, plus explicit size validation in the
form/serializer (`forms.FileField` or a DRF `FileField` with a custom
`validate_file_size`) so oversized files are rejected with a clean 4xx
instead of silently exhausting a worker.

**4. Decompression bombs in archive or image uploads** (a zip that expands
to gigabytes, or a crafted image with an enormous decompressed pixel
count). Mitigation: set Pillow's `Image.MAX_IMAGE_PIXELS` explicitly rather
than relying on its default, and if archives are accepted at all, inspect
member sizes from the archive's central directory before extracting
anything, rejecting if the uncompressed total exceeds a sane cap.

**5. Stored XSS via an uploaded file served back with an inferred
content-type** (an SVG containing `<script>`, or an HTML file uploaded as
an "image" and served with a browser-sniffed content type that executes
it). Mitigation: force a fixed `Content-Disposition: attachment` and an
explicit, narrow `Content-Type` (never let the browser sniff it) when
serving user-uploaded files back, via a Django view that sets these
headers explicitly rather than serving uploads directly from
`MEDIA_URL`/`STATIC_URL` on the same origin as the main application — this
also means uploaded content can't run with the app's own cookies/session
in a browser tab.
