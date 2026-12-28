# Contributing

Start with the [local setup](docs/development.md). Keep a pull request focused
and describe the behavior change, how you verified it, and any effects on the
HTTP contract, stored items, IAM or operations. Follow the
[code of conduct](CODE_OF_CONDUCT.md) and report security issues
[privately](SECURITY.md).

Before opening a pull request:

1. Use the repository's .NET SDK, locked dependencies and `.editorconfig`.
   Run the appropriate [build and test commands](docs/testing.md).
2. Update the OpenAPI contract and examples when changing the API. If a data
   access pattern changes, document its keys, write budget, consistency and
   failure behavior. Add focused assertions that would fail without the change.
3. Keep the [architecture diagrams](docs/diagrams/README.md) in sync with their
   source and check the rendered SVGs and offline tour.
4. Report exactly what you ran. Emulator results do not prove IAM, cloud
   telemetry or production readiness. CI on a pull request does not need AWS
   credentials; do not commit credentials, local output, or deployment evidence
   containing account-sensitive information.

Release proposals go through [gated promotion](docs/deployment.md); a code
review is not authorization to provision or delete cloud resources.
