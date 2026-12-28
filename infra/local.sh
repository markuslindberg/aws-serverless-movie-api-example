#!/usr/bin/env bash
set -euo pipefail

infra="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
root="$(dirname -- "$infra")"
api_endpoint=http://127.0.0.1:3000
runtime_image='public.ecr.aws/lambda/dotnet:10@sha256:53aad3ab46dfcd3d6ffcba27a6551bc8bb0232e27250d615b6418eef45c4cb2d'

export AWS_ACCESS_KEY_ID=local AWS_SECRET_ACCESS_KEY=local
export AWS_CONFIG_FILE=/dev/null AWS_SHARED_CREDENTIALS_FILE=/dev/null
export AWS_DEFAULT_REGION=us-east-1 AWS_REGION=us-east-1 AWS_EC2_METADATA_DISABLED=true
export SAM_CLI_TELEMETRY=0 PYTHONDONTWRITEBYTECODE=1
export NO_PROXY="localhost,127.0.0.1${NO_PROXY:+,$NO_PROXY}"
export no_proxy="$NO_PROXY"
unset AWS_PROFILE AWS_DEFAULT_PROFILE AWS_SESSION_TOKEN AWS_SECURITY_TOKEN

compose() {
  docker compose --project-name movie-api-local --file "$infra/compose.yaml" "$@"
}

setup_table() {
  compose up --detach
  python3 "$infra/sam_template.py" ensure-local-table
}

case "${1:-}" in
  up) setup_table ;;
  serve)
    cd -- "$root"
    build="$root/.aws-sam/movie-api-local"
    mkdir -p -- "$build/publish" "$build/tmp"
    export TMPDIR="$build/tmp"
    dotnet publish src/MovieApi/MovieApi.csproj --configuration Release \
      --no-self-contained -p:UseAppHost=false -p:RestoreLockedMode=true --output "$build/publish"
    python3 "$infra/sam_template.py" local-sam "$build/publish" >"$build/template.yaml"
    setup_table
    exec sam local start-api --template "$build/template.yaml" --env-vars "$infra/local-settings.json" \
      --docker-network movie-api-local_default --host 127.0.0.1 --port 3000 \
      --invoke-image "$runtime_image" --skip-pull-image
    ;;
  seed)
    exec curl --fail-with-body --silent --show-error --noproxy '*' "$api_endpoint/movies" \
      --header 'Content-Type: application/json' --data-binary "@$infra/local-seed.json"
    ;;
  down) compose down ;;
  *)
    printf 'Usage: %s {up|serve|seed|down}\n' "$0" >&2
    exit 2
    ;;
esac
