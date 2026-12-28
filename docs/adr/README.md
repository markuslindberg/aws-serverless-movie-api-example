# Architecture decision records

[Architecture](../../ARCHITECTURE.md) · [Data model](../data-model.md)

These are decisions for the greenfield AWS example. Revisit an ADR before
changing the assumptions that make it work.

| ADR | Decision |
| --- | --- |
| [0001](0001-lambda-per-operation.md) | Keep a Lambda per operation, with common transport code. |
| [0002](0002-dynamodb-access-patterns.md) | Use one table and transactional catalog and genre summaries. |
| [0003](0003-identity-and-references.md) | Use server-generated ULIDs and immutable shared references. |
| [0004](0004-conditional-aggregate-writes.md) | Condition aggregate mutations on an opaque version. |
| [0005](0005-list-cursors.md) | Use opaque filter-scoped cursors, without a snapshot promise. |
| [0006](0006-gated-artifact-promotion.md) | Build once on trusted main and promote identical bytes through reviewed gates. |
