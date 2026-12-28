# ADR 0003: Explicit identities and reusable references

Status: Accepted · [Index](README.md)

**Context.** Names are not person identifiers, a credit belongs to the owning
movie, and different spellings or casing must not silently create multiple
genre identities for a normalized name.

**Decision.** Allocate canonical ULIDs on the server. Reuse people by explicit
ID or by request-local `key`/`ref`. Enforce normalized genre names through
conditional mapping rows. Keep shared reference records immutable and embed
ordered names/identities in movie details.

**Consequences.** Reads need no joins; removing a movie doesn't invalidate
shared references. An explicit rename or reference cleanup would need a new
design. No IDs are imported from the legacy dataset.
