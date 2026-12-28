# Local development

[Project](../README.md) · [HTTP contract](api-contracts.md) · [Testing](testing.md)

## Start a disposable API

Use the repository's .NET 10 SDK, Docker Engine with Compose v2, Python 3.12, and
the pinned AWS SAM CLI. The HTTP exercise uses `curl` and `jq`. On macOS, start
Docker Desktop (or a compatible engine) first. Work from the repository root.
The emulator needs container images and the build needs packages, but neither
needs an AWS account, AWS CLI, or default AWS credentials.

Install the pin into a local environment and keep it active for the launcher,
which uses SAM's Python dependencies:

```sh
python3 -m venv .aws-sam/infra-tools
source .aws-sam/infra-tools/bin/activate
python -m pip install aws-sam-cli==1.176.0
```

```sh
dotnet restore MovieApi.sln --locked-mode
./infra/local.sh serve
```

`serve` publishes the locked .NET release build locally, initializes the
DynamoDB Local table from the SAM key schema, and starts SAM at
`http://127.0.0.1:3000`. If
you only need the development table, use `./infra/local.sh up`. Stop SAM with
Ctrl+C and run `./infra/local.sh down` when done. This destroys the disposable
local database, not an AWS resource.

[`infra/local-settings.json`](../infra/local-settings.json) points SAM's Lambda
containers at the Compose service and selects the `movies-local` table through
`MOVIES_TABLE`. Do not add
`DYNAMODB_LOCAL_URL` to hosted configuration. SAM local bypasses the hosted
IAM/SigV4 boundary; it is not evidence that a request will be authorized on
AWS. Do not bind the unsigned local endpoint to a public network interface.

```sh
curl -fsS http://127.0.0.1:3000/health/live
curl -fsS http://127.0.0.1:3000/health/ready
```

An empty table is ready. `./infra/local.sh seed` is optional and requires the API
to be running. Repeating it creates another example movie with a new ID; it
does not reset or overwrite data. See the [API contract](api-contracts.md) for
additional shapes and [verification](testing.md) for isolated testing.

## Exercise a complete edit

In another terminal, at the repository root, create a movie. The temporary
files below stay in the displayed working directory and can be removed at the
end. `curl -D` captures the actual response headers so you do not have to guess
the version tag.

```sh
base=http://127.0.0.1:3000
work=.local-movie-walkthrough
mkdir -p "$work"

curl -fsS -D "$work/create.headers" -o "$work/movie.json" \
  -H 'Content-Type: application/json' --data-binary @- "$base/movies" <<'JSON'
{
  "title": "The Lantern Archive",
  "year": 2025,
  "runtime": 104,
  "rating": 8.2,
  "genres": [{"name": "Drama"}],
  "directors": [{"name": "Jamie Park", "key": "jamie"}],
  "characters": [{"name": "Robin", "role": "Lead", "actor": {"ref": "jamie"}}]
}
JSON

movie_id=$(jq -er .movieId "$work/movie.json")
etag() { awk 'tolower($1) == "etag:" {sub(/\r$/, "", $2); print $2}' "$1"; }
old_tag=$(etag "$work/create.headers")
jq . "$work/movie.json"
```

See the catalog with a genre and inclusive year filter. Create or seed multiple
movies to see a continuation. Pass the value as `--data-urlencode
"cursor=$next_cursor"` on a request with the same filters; stop when the
response omits `nextCursor`.

```sh
curl -fsS -G "$base/movies" --data-urlencode 'genre=Drama' \
  --data-urlencode 'yearMin=2020' --data-urlencode 'pageSize=1'
curl -fsS "$base/movies/$movie_id/characters"
curl -fsS "$base/movies/$movie_id/directors"
```

Build a valid replacement: preserve returned identities using ID-only
references, keep the credit ID, and change the runtime. Keep the quotes from
the header around the tag.

```sh
jq '{title, year, runtime: (.runtime + 2), rating,
     genres: [.genres[] | {id}],
     directors: [.directors[] | {id}],
     characters: [.characters[] | {id, name, role, actor: {id: .actor.id}}]}' \
  "$work/movie.json" > "$work/edit.json"

curl -fsS -X PUT -D "$work/edit.headers" -o "$work/edited.json" \
  -H 'Content-Type: application/json' -H "If-Match: $old_tag" \
  --data-binary @"$work/edit.json" "$base/movies/$movie_id"
new_tag=$(etag "$work/edit.headers")

# A second edit using the old tag returns 412.
curl -sS -X PUT -w '\nHTTP %{http_code}\n' \
  -H 'Content-Type: application/json' -H "If-Match: $old_tag" \
  --data-binary @"$work/edit.json" "$base/movies/$movie_id"

# Delete with the refreshed tag. The success response is 204 with no body.
curl -fsS -X DELETE -w 'HTTP %{http_code}\n' \
  -H "If-Match: $new_tag" "$base/movies/$movie_id"
```

`GET /movies/$movie_id` should now report `404`. Clean up the walkthrough
files, then stop SAM and tear down the database.

```sh
rm "$work/create.headers" "$work/movie.json" "$work/edit.json" \
  "$work/edit.headers" "$work/edited.json"
rmdir "$work"
./infra/local.sh down
```

## Hosted read, only against an authorized stack

Do not run this as part of local setup. After an owner-approved deployment,
use a short-lived AWS CLI profile with reader access, the named API URL
including the stage, and the matching AWS region. This read-only example uses
optional `awscurl` and no authentication bypass:

```sh
awscurl --profile "$AWS_PROFILE" --region "$AWS_REGION" \
  --service execute-api "${API_URL%/}/movies?pageSize=1"
awscurl --profile "$AWS_HEALTH_PROFILE" --region "$AWS_REGION" \
  --service execute-api "${API_URL%/}/health/ready"
```

Use a profile with health-only access for `AWS_HEALTH_PROFILE`. Do not echo
credentials into logs. Use a writer profile only for an authorized dev smoke
that needs mutations. See
[security](security.md) and [deployment](deployment.md) for access and
promotion procedures.

## If something fails

| Symptom | Check first |
| --- | --- |
| Publish, SAM or container fails to start | `dotnet --info`, the active SAM Python environment, Docker engine and Compose, and available local ports. Restore with the committed lockfiles rather than silently updating them. |
| Local readiness is `503` | Database container started, its table initialized, and Lambda and Compose are on the same local network. Use the container hostname inside Lambda, not `127.0.0.1`. |
| Update returns `400`, `428` or `412` | Preserve the ETag quotes, include all three arrays, use IDs instead of echoed names, and re-read details before reconciling a stale edit. |
| Hosted response is `403` | Stage and region, current session credentials and caller route permissions. Local tests do not test IAM. |

## Export the OpenAPI contract

Export the portable client OpenAPI document from the SAM definition:

```sh
python3 infra/export-openapi.py --output movie-api.openapi.yaml
```

The export is a client contract, not a deployable gateway definition. See the
[infrastructure guide](../infra/README.md) for SAM commands and operator setup.
