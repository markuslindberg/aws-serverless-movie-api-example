# HTTP contract

[Project](../README.md) · [Local requests](development.md) · [Core flows](core-flows.md)

Use JSON and a canonical, 26-character movie ULID in the path. On AWS, sign each
request with SigV4 for `execute-api`, using the API's region. A writer can also
make movie reads; health access is separate. See [security](security.md) for
hosted caller policies. SAM local does not enforce the hosted IAM policy.

| Method and path | Success | Hosted access |
| --- | --- | --- |
| `GET /movies` | `200`, summary `items` and optional `nextCursor` | Reader or writer |
| `POST /movies` | `201`, details, `Location` and `ETag` | Writer |
| `GET /movies/{movieId}` | `200`, details and `ETag` | Reader or writer |
| `PUT /movies/{movieId}` | `200`, replacement details and new `ETag` | Writer |
| `DELETE /movies/{movieId}` | `204`, no body | Writer |
| `GET /movies/{movieId}/characters` | `200`, ordered credit array with nested actors | Reader or writer |
| `GET /movies/{movieId}/directors` | `200`, ordered person array with IDs and names | Reader or writer |
| `GET /health/live` | `200` with `{"status":"Healthy"}`, no storage call | Health |
| `GET /health/ready` | `200` with `{"status":"Healthy"}`, bounded table read succeeded; empty table is valid | Health |

These are seven movie **operations**, not seven distinct URI templates, plus
two health operations. The two legacy reverse lookup routes are not supported.
The [SAM template](../infra/template.yaml) is the OpenAPI source; use the
[local guide](development.md#export-the-openapi-contract) to export a portable copy.

## Listing and paging

For example:

```http
GET /movies?genre=Drama&yearMin=2000&yearMax=2025&pageSize=50
```

`genre`, `yearMin` and `yearMax` are optional; year bounds are inclusive and
must form a valid range (default 1000–9999). Supply `pageSize` from 1 through
100 (default 50). Results are ordered by year, then
movie ULID. A summary contains `movieId`, `title`, `year`, `runtime` and
`rating`; use detail GET to retrieve links before editing.

If a response contains `nextCursor`, pass that opaque string as `cursor` with
the same filters. URL-encode it rather than interpreting it. If the read
truncates before the end, a continuation can be returned even for a short page.
On the final page `nextCursor` is omitted; absence, not the number of items,
signals completion. Malformed, oversized and filter-mismatched cursors are
rejected. The genre filter is limited to 80 characters and a cursor to 1024
characters. Concurrent inserts, edits and deletes can change later pages: there
is no cross-page snapshot.

## Creating and replacing a movie

Send `Content-Type: application/json` with UTF-8 data. Unknown JSON fields
are rejected. `POST /movies` creates a movie and returns its server-assigned
IDs, a `Location` such as `/movies/01J00000000000000000000001`, and a quoted
`ETag`. On the default API Gateway domain, `Location` includes the stage
prefix (for example `/dev/movies/01J00000000000000000000001`). Resolve it
against the origin without adding the stage again.

```json
{
  "title": "The Lantern Archive",
  "year": 2025,
  "runtime": 104,
  "rating": 8.2,
  "genres": [{"name": "Drama"}],
  "directors": [{"name": "Jamie Park", "key": "jamie"}],
  "characters": [{"name": "Robin", "role": "Lead", "actor": {"ref": "jamie"}}]
}
```

The director and actor in this example resolve to the same person ID. Use
`{"id":"<existing ULID>"}` to reuse a person or genre; use a name instead of an
ID to define a person or look up a genre by normalized name. Person names are
not unique: two identical names without a shared key or ID do not imply the
same person. Person `key` and `ref` only connect people within one request.
Genre names resolve by trimmed, uppercase form. Duplicate genres, duplicate
director identities, repeated credit IDs and unknown references are invalid.
An actor can appear in more than one credit.

To replace a movie, construct a **new input** from its details. Do not echo the
response: an existing named reference takes the ID instead of the name. Use the
route ID, include all scalar fields and the `genres`, `directors` and
`characters` arrays, and include an existing credit's ID only to keep a credit
that belongs to this movie. Omit a credit ID to add a new credit. Array order is
preserved and `[]` explicitly clears links; null or omitted arrays do not.

PUT and DELETE require a single strong, quoted `If-Match` copied from the
current `ETag`. Treat it as opaque. Wildcards, lists and weak tags are not
accepted. Use the refreshed tag from a successful PUT on the next change. If a
change returns `412`, re-read and reconcile rather than replaying the old edit.
POST is not idempotent; an uncertain outcome should not trigger a blind retry.

### Limits

| Input | Bound |
| --- | --- |
| Decoded HTTP body | 128 KiB |
| Title | 200 characters |
| Year | 1000–9999 |
| Runtime | 1–1440 minutes |
| Rating | 0–10 |
| Genres + directors + character credits | 40 combined, at most 10 genres and 30 directors |
| Genre name | 80 characters |
| Person or character name | 150 characters |
| Character role | 100 characters |
| Request-local person key | 50 characters |

The movie behavior tracks the [pinned Azure contract](https://github.com/markuslindberg/azure-dotnet-movie-api-example/blob/d1303fc7a3e99c4b446cac85a0853a9cf0e8b55c/docs/api-contracts.md)
but uses IAM instead of Azure role claims, limits the relationship fan-out for
DynamoDB transactions, and uses an AWS-specific opaque cursor and tag. Do not
try to reuse tokens across implementations.

## Errors and retries

Application errors use `application/problem+json` and include `traceId` for
diagnostics. The application also returns `X-Request-Id`. Gateway errors may
use a different body and may not include an application trace ID. Branch on
HTTP status, not the exact error title.

| Status | Meaning and response |
| --- | --- |
| `400` | Fix invalid JSON, fields, references, query inputs, cursor or malformed `If-Match`. |
| `403` | Check the deployed URL, signature, region, credentials and route policy. An API Gateway rejection may occur before Lambda. |
| `404` | The requested movie does not exist. Neither PUT nor DELETE creates it. |
| `409` | A conflicting concurrent change, such as a genre-name uniqueness race. Reload relevant state before trying again. |
| `412` / `428` | Reconcile against a fresh detail response, or supply the required `If-Match`, respectively. |
| `413` | Reduce the size of the decoded request. |
| `415` | Send a nonempty edit or create body with `Content-Type: application/json` and UTF-8 encoding. |
| `429` | Back off with jitter; retry only when the operation is safe to retry. Check API Gateway throttling. |
| `500` / `503` / `504` | Check diagnostics, dependency availability or the request deadline. Verify the outcome of an uncertain write before retrying. Readiness reports `503` when its table check fails. |

See [observability](observability.md) for correlating errors without exposing
request bodies, credentials or opaque tokens.
