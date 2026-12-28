# Movies API on AWS

[![CI](https://github.com/markuslindberg/aws-serverless-movie-api-example/actions/workflows/ci.yml/badge.svg)](https://github.com/markuslindberg/aws-serverless-movie-api-example/actions/workflows/ci.yml)
[![.NET 10](https://img.shields.io/badge/.NET-10-512BD4)](https://dotnet.microsoft.com/download/dotnet/10.0)

A learning example for building a serverless API on .NET 10. API Gateway REST
routes requests to one Lambda function per operation; DynamoDB stores movie
details and the list views that make each query predictable. The seven movie
operations follow the [pinned Azure example](https://github.com/markuslindberg/azure-dotnet-movie-api-example/tree/d1303fc7a3e99c4b446cac85a0853a9cf0e8b55c)
without copying its hosting or storage design. Two separate health operations
check the runtime and table.

![A signed client calls API Gateway, which authorizes the route and invokes its .NET Lambda. The Lambda reads or writes DynamoDB only when the operation needs storage.](docs/diagrams/hosted.svg)

**Breaking change:** this is a greenfield AWS stack with a new table and seed
data, not an in-place upgrade of the .NET 8 sample. The legacy fields and reverse
lookups are gone. See the [changelog](CHANGELOG.md) and
[deployment guide](docs/deployment.md) before considering a cutover. Nothing in
the local quick start provisions AWS.

## Run locally

Install the [.NET 10 SDK](https://dotnet.microsoft.com/download/dotnet/10.0),
[Docker](https://docs.docker.com/get-docker/) with Compose, and Python 3.12.
Follow the [pinned SAM setup](docs/development.md#start-a-disposable-api) for
the local launcher.
On macOS, start the Docker engine before starting DynamoDB Local or SAM.

```sh
dotnet restore MovieApi.sln --locked-mode
dotnet test MovieApi.sln --no-restore --filter 'Category!=Integration'
./infra/local.sh serve
```

In another terminal, try `curl -fsS http://127.0.0.1:3000/health/ready`.
See [local development](docs/development.md) for all tool prerequisites and
how to create, list, edit and delete a movie. The walkthrough shows
how to reproduce a stale edit (`412`) without touching an AWS account. The
[integration suite](docs/testing.md) uses its own disposable DynamoDB Local
container, not the development table. Stop SAM and run `./infra/local.sh down`
to discard the local database.

## Learn the design

| Start here | What you'll learn |
| --- | --- |
| [Architecture](ARCHITECTURE.md) · [Offline tour](docs/tour.html) · [Architecture review](docs/architecture-review.md) | The runtime, access boundaries, request flows, release gates and evidence. Download or open `docs/tour.html` from a checkout to use the tour without a network. |
| [HTTP contract](docs/api-contracts.md) · [Core flows](docs/core-flows.md) | Requests, responses, ordered links, pagination and conditional changes. |
| [Data model](docs/data-model.md) · [Decisions](docs/adr/README.md) | Why one table supports the access patterns, and where that design stops scaling. |
| [Development](docs/development.md) · [Testing](docs/testing.md) | Repeatable local exercises and what each level of testing can prove. |
| [Security](docs/security.md) · [Observability](docs/observability.md) · [Deployment](docs/deployment.md) | IAM signing, diagnosis, AWS cost and recovery, and review before promotion. |
| [Contributing](CONTRIBUTING.md) · [Private reporting](SECURITY.md) | How to propose a change or responsibly report a security issue. |
