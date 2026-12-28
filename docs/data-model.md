# DynamoDB data model

[Architecture](../ARCHITECTURE.md) · [Core flows](core-flows.md) · [ADR 0002](adr/0002-dynamodb-access-patterns.md)

![One DynamoDB table stores a movie aggregate, reusable people and genres, a unique genre-name mapping, and summary rows grouped by catalog and genre.](diagrams/data.svg)

One on-demand table has string keys `PK` and `SK`. Names in the key patterns
below are placeholders, not literal IDs. `NORMALIZED` means the trimmed,
uppercase genre name.

| Item | `PK` | `SK` | Purpose |
| --- | --- | --- | --- |
| Movie aggregate | `MOVIE#ID` | `DETAIL` | Version and scalar fields, with ordered genre, director and credit links and their display values. |
| Person | `PERSON#ID` | `DETAIL` | Reusable immutable identity, for a director or actor. |
| Genre | `GENRE_ID#ID` | `DETAIL` | Reusable immutable genre identity and display name. |
| Genre-name mapping | `GENRE_NAME#NORMALIZED` | `DETAIL` | One canonical normalized name maps to one ID. |
| Catalog summary | `CATALOG` | `YYYY#ID` | Compact movie summary for an unfiltered-by-genre list. |
| Genre summary | `GENRE#NORMALIZED` | `YYYY#ID` | Same summary for a movie in this genre. |

Readiness performs a `GetItem` on the reserved `HEALTH` / `DETAIL` key. Its
Lambda role can read only that partition, and the item need not exist.

`YYYY` is the four-digit year; `ID` in a summary is the movie ULID. A base-table
`GetItem` reads the whole aggregate, including details and ordered links; no
join is needed for either relationship subresource. A strongly consistent
`Query` reads one summary partition using a single sort-key range for the
requested year bounds. Ordering follows the key: year, then ULID. Neither a
Scan nor a secondary index serves these access patterns.

## What goes into a write

The app validates input and resolves references before the transaction.
Reference IDs must already exist, unless they are allocated by the current
command. Equal names do not identify people. If two writes concurrently try to
create the same normalized genre name, the conditional name item lets at most
one create it. A losing writer can resolve the committed mapping on a later
attempt; it never creates an orphaned genre as part of the failed transaction.

For replacements the old aggregate identifies prior summary keys. A title
change can update a summary at the same key; a year change moves every summary
key, and a genre change adds or removes genre summaries. Coalesce each key to
one put, update or delete. A conditional root write and all summary/reference
actions commit together via `TransactWriteItems`. Reusable people and genres
remain after movie deletion; do not model them as garbage collected.

| Conservative bound for one replacement | Actions |
| --- | ---: |
| Conditional root | 1 |
| Old catalog and up to 10 old genre summaries | 11 |
| New catalog and up to 10 new genre summaries | 11 |
| New people and genre entities across at most 40 links | 40 |
| New normalized-name mappings | 10 |
| **Total before coalescing** | **73** |

This leaves action-count room under DynamoDB's limit of 100 distinct targets,
but size is a separate constraint: the service permits at most 400 KiB per
item and 4 MB per transaction. The [DynamoDB adapter](../src/MovieApi/Storage/DynamoCatalog.cs)
enforces a conservative 350 KiB item and 3,500,000-byte transaction budget,
counting UTF-8 data and keys with room for metadata. Re-check the budgets and
exercise maximum-size legal examples when changing the shape or bounds. The
API's 128 KiB decoded-body limit protects ingress; it is not the same as the
serialized DynamoDB item size. See the [DynamoDB transaction
limits](https://docs.aws.amazon.com/amazondynamodb/latest/APIReference/API_TransactWriteItems.html).

## Trade-offs

- Repeated summary rows amplify writes but keep reads to one base-table
  query. Base-table reads can request strong consistency; this does not create
  a snapshot across arbitrarily many pages.
- Popular genres and the single `CATALOG` key can concentrate reads and writes.
  Measure throttles, consumed capacity and access skew before considering
  buckets or shards. Sharding implies multi-query merge and a different
  continuation design, not just another key prefix.
- Shared records are immutable so the aggregate can safely embed display
  values. A future person or genre rename would require a new propagation
  design. Restoring a table is an operational procedure, not a feature of
  conditional writes or Lambda rollback.
