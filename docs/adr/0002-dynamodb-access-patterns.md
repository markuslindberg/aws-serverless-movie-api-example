# ADR 0002: Single-table access patterns

Status: Accepted · [Index](README.md)

**Context.** Details and relationship endpoints need an ordered aggregate; the
list can filter by genre and inclusive year with stable key ordering. A scan
does not scale predictably, and GSIs don't support strongly consistent reads.

**Decision.** Store details as a document. Materialize compact `CATALOG` and
`GENRE#NORMALIZED` summary rows in the base table, keyed by year and movie
ULID. Use strongly consistent base-table reads and one transaction for writes.
Cap total links and genre fan-out so a conservative replacement is 73 actions.

**Consequences.** List queries need one partition and a sort-key range at the
cost of write amplification and possible hot keys. Measure before sharding;
re-evaluate item size, transaction size and write actions if relationships or
index rows grow. See [key patterns and limits](../data-model.md).
