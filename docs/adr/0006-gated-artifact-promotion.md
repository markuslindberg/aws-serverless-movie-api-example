# ADR 0006: Promote one reviewed artifact

Status: Accepted · [Index](README.md)

**Context.** Rebuilding at deploy time can introduce unreviewed changes and the
legacy push-to-deploy path gave one workflow too much production authority.

**Decision.** Build once on trusted main; package the deployment template and
artifacts with checksums, provenance and inventory. Use scoped OIDC
credentials and review AWS change sets before execution. Verify dev with
signed smoke checks, then require an independent production approval to
promote identical bytes.

**Consequences.** Promotion stops if provenance, checks, approvals or
prerequisites are absent. Rollback selects a known-good package;
table restore is a separate owner-approved operation. See
[deployment and recovery](../deployment.md).
