# Core flows

[Architecture](../ARCHITECTURE.md) · [HTTP contract](api-contracts.md) · [Local walkthrough](development.md)

## Create: validate, resolve, commit

![POST validates the request and resolves reusable references before one conditional transaction. A successful commit returns 201; a competing genre-name claim returns 409 without a partial movie.](diagrams/create.svg)

The API rejects invalid input before mutations. The operation allocates the
movie ID, resolves reusable person and genre references, expands request-local
person references, and builds the ordered aggregate plus summaries. A single
transaction includes new reusable records and genre-name mappings where
needed. Only a known success returns `201` with the persisted details,
`Location` and `ETag`. A uniqueness conflict never leaves some of the rows
written; an unknown outcome is a different case and POST is not idempotent.

## Replace or delete: one winner for a version

![PUT or DELETE checks If-Match, reads the old aggregate, and commits the root and summary diff only if the version still matches. A competing writer sees 412.](diagrams/conditional.svg)

Read the current details and keep the quoted `ETag`. PUT supplies a complete
replacement and DELETE supplies no replacement body, but both require
`If-Match`. On a syntactically valid request, a missing movie is not upserted.
The app uses the old root to construct the summary-key difference and then
conditions the root change on the expected version. If two edits observe the
same version, at most one can win; a stale writer receives `412`. A successful
PUT returns the persisted details and a new tag; a successful DELETE returns
`204` and leaves shared people and genres available for reuse.
A concurrent transaction can also fail transiently (`503`); verify the
persisted state before deciding whether to retry.

## List: one partition, a bounded continuation

![GET validates filters and an optional cursor, queries the catalog or one genre partition by year and ULID, and returns a nextCursor only when the query can continue.](diagrams/pagination.svg)

The app derives the only allowed partition and sort-key range from the
normalized filters. A supplied cursor must match that scope; it is not an
arbitrary DynamoDB key. The query consumes a continuation using an exclusive
start key. DynamoDB can stop at its page boundary (1 MB), and application work
is bounded too: continue from `nextCursor` when present, even if a page
contains fewer rows than requested. The API does not promise a fixed snapshot
between requests.

## Health: distinguish the process from its dependency

Liveness answers without contacting DynamoDB; it should not start failing just
because storage is unavailable. Readiness attempts a bounded read and returns
`503` if the table cannot be read. An empty table is a valid result. Neither
probe writes or requires movie permissions from the caller. A local probe
does not validate the hosted IAM policy or route wiring.
