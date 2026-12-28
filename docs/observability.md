# Observability and diagnosis

[Architecture](../ARCHITECTURE.md) · [Deployment](deployment.md) · [Security](security.md)

![API Gateway and the Lambda report operational evidence to CloudWatch. Compare gateway rejection with application errors, and use traceId to correlate a failure when Lambda ran.](diagrams/telemetry.svg)

Start with the exact UTC time, stage, method and path template, status, and
`traceId` if the application returned one. A gateway rejection may never
reach Lambda, so it may not have an application trace ID. Cross-check gateway
logs and request identifiers, then the operation's Lambda logs. On AWS use
the CloudWatch metrics for the corresponding API, functions and table in the
same region and time window. Trace sampling means a request need not have a
recorded trace; do not use absence of a span as proof a request did not run.
The application `traceId` matches its `X-Request-Id` header and Lambda request
ID; do not treat it as an X-Ray trace identifier.
The Lambda log's `gatewayId` matches `extendedRequestId` in the API Gateway
access log. If Lambda's JSON logging wraps the event, query the application
fields with `jsonParse(message)`.

For stack `<stack>`, start with the `<stack>-operations` dashboard, the API
access log `/aws/apigateway/<stack>-access` and the Lambda log
`/aws/lambda/<stack>-<operation>` (for example `-list` or `-ready`). SAM
configures active platform tracing and log retention of 14 days in dev and 90
days in prod. Dashboard configuration is not proof that signals are flowing.

The application logs an allowlisted operation, status, elapsed time,
correlation ID, safe failure type and boolean `commit` indicator. A false
indicator is not proof that a timed-out write did not commit. Do not log request
or response bodies, raw events, headers, credentials, the actual ETag or cursor,
or personal data from movie payloads. Treat tracing and raw log access as
privileged operations.

| Signal | First question | Next check |
| --- | --- | --- |
| Gateway `4XXError` or `429` | Was the request authorized, valid and within limits? | Check stage/method/path and IAM signing. Compare gateway access logs with Lambda invocations before diagnosing storage. |
| Gateway `5XXError`, high latency | Did the integration fail, or did an application response report a dependency error? | Check gateway latency and integration latency, then Lambda `Errors`, `Duration`, `Throttles` and deadline outcomes. A returned application 5xx need not increment Lambda `Errors`. |
| Readiness `503` while liveness is `200` | Can this Lambda perform the bounded table read? | Check `MOVIES_TABLE`, table status, region, execution role, dependency throttling and timeout. The reserved `HEALTH` key need not exist. |
| Elevated DynamoDB throttles or request latency | Is load concentrated on `CATALOG` or a busy genre? | Inspect table read/write throttles, capacity, and query patterns. Do not increase limits before identifying the bottleneck and cost. |
| Rising `409` / `412` or transaction conflicts | Are writers competing for the same genre name or movie version? | Check outcome logs and the table's `TransactionConflict` metric where applicable. Client reconciliation, not blind retry, is the correct response to stale edits. |
| Write timeout / uncertain response | Did the operation commit before the connection failed? | Verify the persisted state first. Do not blindly replay a POST. Use a fresh GET and tag before another conditional change. |

Use the [SAM definition](../infra/template.yaml) and
[deployment guide](deployment.md) for what is configured, retention and alarm
handling. Before promoting, confirm a signed dev request appears where
expected, compare gateway and Lambda evidence, and check alarms and log
redaction. Local tests can check response shapes and safe logging behavior;
they do not prove hosted dashboards, alarms, traces or latency. This guide
reports no measured baselines.

Budget before deployment: on-demand DynamoDB still charges for requests and
storage, and API Gateway, Lambda, CloudWatch, tracing and retained artifacts can
incur costs. Traffic, write fan-out and log volume all matter. Use account and
region-specific pricing and separate any retained resources from teardown.
