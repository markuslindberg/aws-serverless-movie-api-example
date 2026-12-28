# Testing and evidence

[Project](../README.md) · [Local walkthrough](development.md) · [Deployment](deployment.md)

## Local checks

From the repository root, use the .NET 10 SDK and the dependency lockfiles:

```sh
dotnet restore MovieApi.sln --locked-mode
dotnet build MovieApi.sln -c Release --no-restore
dotnet test MovieApi.sln -c Release --no-build --filter 'Category!=Integration'
```

Fast tests cover transport, input rules, projections and parsing boundaries.
Exercise the REST proxy request shape, not just a domain method, for status
codes, JSON, ETags, URL input and error bodies. Keep expectations for
application failures separate from API Gateway-generated errors.

Run the integration category with a local Docker engine:

```sh
dotnet test MovieApi.sln -c Release --no-build --filter 'Category=Integration'
```

The integration tests use a disposable DynamoDB Local container and isolated
test data. They do not use the development Compose instance, resolve a
deployed stack, or discover default AWS credentials. Start Docker separately;
do not add a cloud fallback if tests cannot reach Docker. Check persisted
state as well as HTTP results for atomic writes, stale-edit races, genre
uniqueness, ordered credits, removal of old summaries, retained references,
and paging across tied years.

Use `dotnet format MovieApi.sln --verify-no-changes --no-restore` for local style
verification. See the [diagram export guide](diagrams/README.md) for
offline assets. SAM validation and handler checks exercise the packaging
boundary separately from unit and integration tests.

With the [local launcher](development.md#start-a-disposable-api) already
running on loopback, use the HTTP smoke test to check the SAM API boundary.
It creates and deletes a test movie in the disposable development table:

```sh
python3 -B infra/tests/local_http.py -v
```

This is separate from the isolated .NET integration suite and does not
exercise hosted IAM, quotas, or telemetry.

## Benchmarks

Use the opt-in Release workload in the test project against disposable
emulator data, not the normal test path or a deployed stack. With Docker
running and the solution built in Release:

```sh
MOVIE_BENCHMARK=1 dotnet test MovieApi.sln -c Release --no-build \
  --filter 'Category=Integration&Workload=Benchmark' --logger 'console;verbosity=detailed'
```

The workload seeds 120 movies, then measures a genre page and a catalog
create with 10 warm-up operations and 50 measured samples each. It reports
p50/p95/p99, sequential throughput, SDK operation calls and emulator capacity
units. For comparisons, also record build SHA, machine and emulator image.
Local timing does not measure Lambda cold starts, deployed latency, AWS cost
or production capacity. See the [recorded local benchmark](benchmark-results.md)
for an example with its evidence and limitations.

## What each kind of evidence proves

| Evidence | Can prove | Does not prove |
| --- | --- | --- |
| Unit tests / OpenAPI and template checks | Input rules, routes and packaging structure | Actual credentials, deployed integrations or live metrics |
| Isolated integration tests | Transaction and query behavior with DynamoDB Local | Production latency, cloud quotas, IAM integration or hosted alarms |
| CI run and package evidence | Checks passed for the identified commit, with artifacts for the built bytes | That the artifact has been deployed or verified in any account |
| Signed dev smoke | Authorized gateway behavior and AWS dependencies for that reviewed artifact in dev | Production readiness by itself |
| Signed production smoke | Read-only checks in the specified production stack and window | Write behavior under load or future availability |

When reporting a result, identify which suite, commit, configuration and
environment produced it. The local Release run for this modernization passed
22 regular tests, with 90.30% line and 67.55% branch coverage. CI publishes TRX
and Cobertura and checks the initial measured floor of 88.7% line and 65.0%
branch coverage. Use the [deployment guide](deployment.md) for hosted smoke
scope and approvals.
