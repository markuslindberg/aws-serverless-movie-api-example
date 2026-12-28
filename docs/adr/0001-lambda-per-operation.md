# ADR 0001: One Lambda per operation

Status: Accepted · [Index](README.md)

**Context.** The API has a small, known set of synchronous operations with
different storage permissions. A single hosted router could simplify handler
wiring but would share the execution role and concurrency pool.

**Decision.** Use nine Lambda integrations in API Gateway REST and share typed
transport code inside one .NET application project; do not add a separate web
host. Keep liveness free of storage dependencies.

**Consequences.** Route-level wiring is explicit and IAM permissions and
concurrency can be scoped to each function. More functions mean more template
surface and independent cold starts. Verify route/handler drift when changing
the API; revisit this split if the wiring cost exceeds the isolation benefit.
