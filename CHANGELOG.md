# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased] — breaking modernization

### Changed

- Moved the example to .NET 10, API Gateway REST with IAM authorization,
  per-operation Lambda functions, and a new DynamoDB single-table model.
- Replaced category, budget and box-office fields with the movie contract:
  server-generated canonical ULIDs, title, year, runtime, rating, genres,
  directors and character credits with actors.
- Lists now return summary pages with optional genre and year filters. PUT
  replaces the aggregate and both PUT and DELETE require the current quoted
  `ETag` as `If-Match`. This prevents a stale edit from overwriting a newer one.
- Replaced the legacy push-to-deploy path with credential-free pull-request
  validation and separately reviewed artifact promotion.

### Added

- Signed `/health/live` and `/health/ready`, application Problem Details with
  `traceId`, an AWS-free local development path, and isolated local integration
  tests.

### Removed

- `/characters/{characterId}/movies` and `/directors/{directorId}/movies`.
- Legacy data compatibility. The new deployment uses new stack names, a new
  table, and separate seed data. No automatic migration or retirement is
  performed. See [parallel verification and cutover](docs/deployment.md).

## [1.0.0] - 2022-08-20
### New
- Initial commit!