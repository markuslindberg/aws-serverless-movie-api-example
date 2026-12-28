# Architecture

[Project](README.md) · [Offline tour](docs/tour.html) · [Decisions](docs/adr/README.md)

This example uses AWS SAM to define an API Gateway REST API, one .NET 10 Lambda
per operation, and one on-demand DynamoDB table. It follows the
[pinned Azure HTTP contract](https://github.com/markuslindberg/azure-dotnet-movie-api-example/blob/d1303fc7a3e99c4b446cac85a0853a9cf0e8b55c/docs/api-contracts.md)
at the API boundary, not the database or host. The aim is to make the cost and
correctness of each access pattern visible in the code.

## Hosted topology and trust

![Hosted topology: the client signs requests to API Gateway; Gateway checks route permissions, then invokes a route Lambda. Movie operations and readiness may access DynamoDB; liveness does not.](docs/diagrams/hosted.svg)

Every hosted route uses IAM and SigV4. Readers can use movie GETs, writers can
read and mutate movies, and health callers can use only the health endpoints
unless separately granted movie access. These caller permissions do not grant
direct access to the table. Lambda execution roles have their own DynamoDB and
telemetry permissions. SAM local exercises application behavior, not these
hosted authorization boundaries.

The HTTP surface is seven movie operations: list, create, retrieve, replace and
delete movies, plus list the directors and character credits for a movie.
Signed `GET /health/live` does not use storage. Signed `GET /health/ready`
performs a bounded table read and succeeds even on an empty table if the read
works. See the [HTTP contract](docs/api-contracts.md) for wire details and
[security](docs/security.md) for route access and signing.

## Application responsibilities

![A REST proxy event enters the route adapter. Common transport handling validates inputs before an operation touches DynamoDB. Known failures become safe application errors.](docs/diagrams/application.svg)

[`src/MovieApi`](src/MovieApi) is the Lambda application;
[`test/MovieApi.Tests`](test/MovieApi.Tests) is the test project;
[`MovieApi.sln`](MovieApi.sln) builds both. The
[Lambda entry points](src/MovieApi/Http/Functions.cs) bridge the API Gateway
REST proxy event to a typed operation. Common transport code handles JSON,
request budgets, headers and error translation. Operations validate the command
and apply movie rules; the DynamoDB adapter implements the keys and transactions.
SDK clients can be reused by an execution environment. Local endpoint
configuration is explicit and is not part of a hosted deployment.

Per-operation functions avoid an extra HTTP host and let each function have
focused permissions and concurrency settings. The trade-off is more SAM
wiring, separate execution environments and potentially more cold starts. See
[ADR 0001](docs/adr/0001-lambda-per-operation.md).

## State and consistency

A versioned movie detail item embeds ordered relationships and the display
values the detail read needs. Reusable person and genre records and a
normalized genre-name mapping are separate items. A catalog summary and one
summary per genre provide range queries on the base table. No table scan or GSI
is needed to serve movie requests.

Create, replace and delete each use one DynamoDB transaction. A replace or
delete is conditional on the movie version associated with the caller's
`If-Match` tag. The same transaction changes the root and all affected summary
rows so no successful edit leaves stale genre listings. Deleting a movie
retains reusable reference records. The worst-case write budget is 73 actions
before coalescing; input limits keep the design inside DynamoDB's transaction
limits. See [core flows](docs/core-flows.md) and the [data model](docs/data-model.md).

Detail and summary queries use strongly consistent base-table reads. The
opaque cursor for a list is tied to its filters and records a continuation
position, not a snapshot. A sequence of pages during concurrent edits is not a
stable export. The `CATALOG` and popular-genre partition keys are deliberate
scale trade-offs for a sample, not guarantees of any throughput.

## Environments and delivery

[`infra/template.yaml`](infra/template.yaml) describes the hosted stack;
`Stage` selects `dev` or `prod`. `MOVIES_TABLE` names the table, and
`DYNAMODB_LOCAL_URL` is only for
local development and testing. The production environment is not a renamed
legacy stack: use new stack names, keep existing resources untouched, verify
side by side, and get separate approval for cutover and legacy retirement.

Local tests, CI evidence, and signed hosted evidence prove different things.
A release candidate packages the Lambda artifacts and deployable template once
on trusted main; gated dev and production jobs promote the same bytes rather
than rebuilding. This describes the workflow, not evidence that any AWS
environment has been provisioned, tested or measured. See
[testing](docs/testing.md), [observability](docs/observability.md), and
[deployment](docs/deployment.md).
