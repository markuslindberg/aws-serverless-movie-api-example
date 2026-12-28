# ADR 0004: Conditional atomic changes

Status: Accepted · [Index](README.md)

**Context.** Concurrent edits must not overwrite each other, and updating a
root separately from summaries could leave stale search results.

**Decision.** PUT and DELETE require a single strong `If-Match` containing an
opaque version tag. Compute the summary diff from the old version and make the
root and all other actions part of one DynamoDB transaction. Distinguish stale
version, uniqueness conflict and uncertain commit outcomes.

**Consequences.** A stale editor re-reads and reconciles; a missing movie is
not upserted. There is no automatic replay of ambiguous POSTs. Shared
references survive movie deletion. See [conditional flow](../core-flows.md).
