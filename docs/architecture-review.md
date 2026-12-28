# Modernization review

[Architecture](../ARCHITECTURE.md) | [Testing](testing.md) | [Deployment](deployment.md)

The review compared the legacy AWS example at
[`704c130`](https://github.com/markuslindberg/aws-serverless-movie-api-example/tree/704c1304c063012cda3b4aca558e03897e66c992)
with the [pinned Azure contract](https://github.com/markuslindberg/azure-dotnet-movie-api-example/blob/d1303fc7a3e99c4b446cac85a0853a9cf0e8b55c/docs/api-contracts.md).
The new example preserves the AWS service choices, not the legacy API, table or deployment topology.

| Priority | Legacy finding | Resolution and evidence |
| --- | --- | --- |
| P0 | A push to `main` could package and deploy to production using repository-wide credential variables and no protected environment. The workflow parsed stack outputs by array position. | Retired the legacy workflow in this release. The replacement separates trusted CI artifacts from manual promotion, uses environment-scoped OIDC and refers to named outputs. Repository settings, AWS trust and rollback still need an owner-run rehearsal. |
| P0 | Legacy test initialization could discover the dev stack with ambient credentials, seed a shared table and leave data behind. | Removed the cloud-writing test setup. Local integration tests provision an in-memory table in a disposable container and use explicit fixture-only credentials. Hosted smoke is a separate, gated operation. |
| P0 | An unconditioned `PutItem` could overwrite a key. Metadata updates could upsert, return the request rather than persisted identity, and leave old links. Deletes removed only the root. | Each edit versions the movie and its materialized projections in one conditional transaction. Integration tests assert one winner in a same-tag race, rollback on uniqueness conflict, no old list entries and continued reuse of shared references. |
| P1 | The legacy list built two conditions on the same sort key and used only the first DynamoDB page. Reverse lookups also lacked continuation. | The replacement uses `BETWEEN` and a validated filter-bound cursor over year and ULID. Tests cover inclusive boundaries, tied years and no cursor on the final page. The two reverse lookup endpoints are intentionally removed. |
| P1 | Movie validation checked the ID without validating the full body; response handling treated only 200 as a success. | The HTTP adapter has explicit 201, 204, 412, 413, 415 and 428 in addition to normal reads and Problem Details. Tests use REST proxy event shapes, including Base64 bodies and multiple header values. The new validation distinguishes omitted arrays from explicit clears. |
| P1 | Embedded data, environment fallbacks and broad roles made runtime behavior hard to predict. Full event logging risked exposing headers or bodies. | Explicit table configuration, scoped role actions, bounded SDK calls, reused clients and allowlisted logs replace the legacy design. Both AWS authorization and alarms still need hosted verification. |
| P1 | The legacy Release build failed in the old tracing weaver on the installed toolchain even with ReadyToRun disabled. Older packages and an unpinned SBOM download made maintenance difficult. | Moved the app and tests to .NET 10, AWS SDK v4, centralized NuGet versions, lock files and locked/audited restore. Removed the weaver, mediator, document mapping and other dependencies no longer required. The v4 SDK and new transport are exercised against DynamoDB Local. A package audit observed no advisories from the configured sources; it is not a security guarantee. |
| P2 | Documentation omitted the complete local workflow and operator trade-offs. | The new reference includes a runnable local path, ADRs, editable diagrams, an offline tour and reproducible test and deployment guidance. |

## Deliberate trade-offs

- **Atomic edits rather than staged publication.** The 40-link limit (10 genres) lets DynamoDB apply a worst-case replacement in 73 actions, below the 100-action limit. A maximum-sized replacement with multibyte text is exercised by the integration suite.
- **Strong reads; no snapshot across pages.** A scan-free query reads one partition. Catalog-wide traffic concentrates on `CATALOG`; validate capacity and hot-key limits before scaling beyond an example. Sharding a sorted list would also require a merge cursor.
- **IAM rather than application user accounts.** Intended callers already have AWS identities. Browser and consumer identity journeys are out of scope.
- **Greenfield rollout.** Provision a new stack and table. Verify in parallel, update clients to the new contract, and retire the old stack separately with owner approval. Do not copy legacy data or delete it as a side effect of this release.
- **Trace at the platform boundary first.** Native API Gateway/Lambda tracing avoids a replacement application weaver. Additional SDK spans, telemetry cost and a production alert rehearsal are follow-ups after the basic deployed signals are verified.
