# Movies API infrastructure

[`template.yaml`](template.yaml) is the authoritative AWS SAM template. Its regional
REST API references nine .NET 10 arm64 Lambda handlers and one on-demand DynamoDB
table. No legacy stacks, tables or rows are referenced.

## Run locally (no AWS account)

Use Docker with Compose v2, the repository's .NET 10 SDK, and Python 3.12. Install
SAM CLI in the same environment as Python so the helpers use its PyYAML and Botocore:

```bash
python3 -m venv .aws-sam/infra-tools
source .aws-sam/infra-tools/bin/activate
python -m pip install aws-sam-cli==1.176.0
./infra/local.sh serve
```

The script uses a locked .NET publish and a generated local-only template. SAM and
DynamoDB bind to `127.0.0.1:3000` and `127.0.0.1:8000`; Lambda containers use Docker
DNS to reach `dynamodb-local:8000`. Only the generated local template declares
`DYNAMODB_LOCAL_URL`. The launcher passes dummy credentials and disables ambient
profiles. The table initializer uses the SAM table's billing mode and key schema
with explicit loopback access; it does not provision AWS resources.

In another terminal:

```bash
curl -fsS http://127.0.0.1:3000/health/ready
./infra/local.sh seed
curl -fsS 'http://127.0.0.1:3000/movies?genre=Drama&pageSize=1'
python3 -B infra/tests/local_http.py -v
```

`seed` posts the OpenAPI example through the actual API. Each successful call creates
a new movie; POST is not idempotent. `up` starts DynamoDB Local alone and may be run
repeatedly without resetting the table. Stop SAM with Ctrl+C, then run
`./infra/local.sh down` to remove the local database and its **in-memory** data.
Restarting Docker or removing the container also loses local rows. Port 8000 and
the SAM HTTP port must be free. Cross-architecture Docker emulation is needed to run
the arm64 Lambda image on x86 hosts.

**SAM Local does not validate IAM, SigV4, hosted quotas, PITR, or observability.**
Never expose or use the emulator as a deployed service.

## Contract and offline checks

The embedded OpenAPI defines routes, integrations, and caller authentication. The
portable export removes Gateway extensions/intrinsics and exposes the create
example as standard OpenAPI JSON. Supply the actual base URL to your client; sign
hosted calls with SigV4 for `execute-api` in the API's Region. The authorization scheme
does not imply an API key.

```bash
python -B -m unittest discover -s infra/tests -v
SAM_CLI_TELEMETRY=0 sam validate --lint --region us-east-1 --template-file infra/template.yaml
python -B infra/export-openapi.py --output .aws-sam/openapi.json
```

Changes to routes must update the explicit integration, Lambda invoke permission and
caller policy. Review application budgets and IAM for data-access changes.
Use the repository's locked publish and custom `sam build` flow for release
artifacts. Bare `sam build` uses the native builder, which updates Lambda tools
and does not detect the centrally declared target framework.

## Hosted operation (requires authorized release)

Use the [deployment guide](../docs/deployment.md); the main template is not
authorization to deploy. Recommended stack names are `movie-api-v2-dev` and
`movie-api-v2-prod`. Keep custom stack names at most 45 characters for the named
runtime roles and use distinct names per stage. The release requires
`CAPABILITY_NAMED_IAM`, regional `dotnet10` on arm64, enough Lambda concurrency quota,
and an existing regional API Gateway Account CloudWatch Logs role. The shared
API Gateway account configuration must not be overwritten by this stack. With
`AttachSmokeRole=true`, bootstrap must supply the role named `<stack>-smoke`.

| Output | Use |
|---|---|
| `ApiEndpoint`, `ApiId` | Stage base URL and REST API identifier |
| `TableName` | Table operations, recovery and diagnosis |
| `ReaderInvokePolicyArn` | Movie GETs only |
| `WriterInvokePolicyArn` | Movie GETs and mutations; no health access |
| `HealthInvokePolicyArn` | GET `/health/live` and `/health/ready` only |
| `DashboardName` | CloudWatch operations dashboard |

Caller policies scope `execute-api:Invoke` to the stage, method and path in this
stack. IAM wildcards cover variable IDs and, for movie GETs, their child resources;
review those patterns before adding routes. No caller permission is attached by
default. Authorized bootstrap may attach writer + health for dev smoke or reader +
health for prod smoke. Production smoke is read-only. Each Lambda execution role
has its own log group, only its required table actions, and platform X-Ray write
permissions; X-Ray's write actions require `Resource: '*'`. Movie writes are
authorized only within `TransactWriteItems`. Liveness has no table access; readiness
can read only the reserved `HEALTH` partition to prove access even when no rows exist.

| Control | Dev | Prod |
|---|---:|---:|
| Per-method API request rate / burst target | 5/s / 10 | 25/s / 50 |
| Reserved Lambda concurrency per operation | 2 | 5 |
| DynamoDB on-demand read/write cap (request units/s) | 250 / 500 | 1,500 / 2,000 |
| Log retention | 14 days | 90 days |
| DynamoDB PITR / deletion protection | off | on |

Gateway throttling and DynamoDB caps are best-effort controls, not spending limits.
Functions use 512 MB and an 8-second deadline (3 seconds for health; the readiness
handler targets a one-second storage check). Application create/replace payloads
are limited to 128 KiB; the gate is in Lambda, not Gateway. API Gateway and Lambda
may reject larger envelopes at their own limits before the application can return
Problem Details. DynamoDB is KMS-encrypted at rest. The stack retains the table
on deletion, failed stack creation or replacement in both stages. Failed
provisioning can leave the named table behind; an owner must review it before a
retry. Enable production
CloudFormation termination protection separately before loading production data.

## Observability and recovery

- **API Gateway failures/throttling:** open `<stack>-operations`, inspect
  `/aws/apigateway/<stack>-access`, and group by route, status and response type.
  Raw paths, headers, query strings and bodies are not logged. The 429 alarm
  covers `THROTTLED`/`QUOTA_EXCEEDED` from Gateway, not arbitrary 4xx responses.
- **Lambda errors, throttles or slow operations:** use the per-function dashboard
  series, then look in `/aws/lambda/<stack>-<operation>`. Use the application's
  `X-Request-Id` with the Lambda log, or the access log's integration request ID
  and sampled X-Ray trace to follow the platform invocation. API and Lambda use
  native platform tracing; no X-Ray SDK or additional OTel instrumentation is
  included. The duration alarm compares p95 with 75% of each function's deadline.
- **DynamoDB throttles/conflicts:** compare consumed units with the configured caps;
  investigate account quotas, hot partitions and overlapping writes before raising
  caps. DynamoDB transaction conflicts are not the HTTP 412 stale-tag count.
  Read the latest state before retrying an edit; avoid blindly retrying uncertain POSTs.
- **Notifications:** supply a permitted same-Region SNS topic as `AlarmTopicArn`
  and confirm its subscribers receive notifications. Without it, alarms still
  evaluate but only appear in CloudWatch. Missing data is not breaching; the
  alarms are not an external availability probe. Treat thresholds as starting
  points, and verify alarm transitions/log correlation on an authorized dev run.
- **Dev teardown:** stop callers, save any evidence or data still required, and
  use the authorized stack teardown process. Verify named resources were removed
  and explicitly review the retained table before deleting it. Never apply this
  procedure to legacy or production resources.
- **Production recovery:** application rollback does not roll back data. Restore a
  permitted PITR point to a new table, validate it independently, and plan a
  separately reviewed cutover. Retired or restored named tables require an
  explicit owner decision; do not disable deletion protection casually.

Requests, compute, DynamoDB requests/storage/backups, logs, detailed metrics,
alarms, dashboard use, and tracing can incur charges. Retained or restored tables
can keep accruing charges after stack teardown. See also the
[observability guide](../docs/observability.md) and [security guide](../docs/security.md).
