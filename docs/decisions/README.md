# Architecture Decision Records (ADRs)

Each record captures one significant decision: its context, the choice, the alternatives and the consequences.

| # | Decision | Status |
|---|---|---|
| [0002](0002-transactional-outbox-and-idempotency.md) | Transactional outbox + idempotent worker for payments | Accepted |
| [0004](0004-environment-strategy.md) | One applied platform, namespace environments, brief staging proof | Accepted |
| [0006](0006-source-control-and-review-model.md) | Source control, authentication and two-account review model | Accepted |
| [0008](0008-terraform-remote-state.md) | Terraform remote state in Azure Storage, created by a bootstrap configuration | Accepted |
| [0009](0009-module-versioning-with-git-tags.md) | Version Terraform modules with Git tags; environments pin a tag | Accepted |
| [0010](0010-private-endpoints-and-operator-access.md) | Private endpoints, per-workload resources, temporary operator IP access | Accepted |
| [0011](0011-cicd-identity-oidc.md) | GitHub Actions signs in to Azure as a managed identity, through OIDC | Accepted |
| [0012](0012-dependency-and-supply-chain-hygiene.md) | Dependency updates and supply-chain checks | Accepted |
| [0013](0013-shared-deploy-pipeline.md) | One shared deploy pipeline; build once, promote the same image | Accepted |
| [0014](0014-cross-currency-payments-and-fx-dependency.md) | Cross-currency payments depend on fx-rates; the rate is fixed at acceptance | Accepted |

