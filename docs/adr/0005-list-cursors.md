# ADR 0005: Opaque, filter-scoped list cursors

Status: Accepted · [Index](README.md)

**Context.** A bounded list must support DynamoDB continuation without
exposing a client-controlled table query or pretending there is a cross-page
snapshot.

**Decision.** Order by year and movie ULID. Return an opaque position tied to
the normalized list filters. Reject malformed, oversized or filter-mismatched
cursors and reconstruct the allowed partition and continuation key.

**Consequences.** Clients continue with `nextCursor` until omitted, including
on short pages. They must not persist tokens as permanent identifiers or
expect concurrent paging to behave like a database snapshot. Offset paging and
an externally exposed DynamoDB key are not supported.
