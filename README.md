# Northstar: Secure Banking Workload Platform on Azure

An internal developer platform on Azure that lets application teams provision, secure, deploy and monitor workloads
in a standard, repeatable way: Terraform, AKS, passwordless identity, private networking, a shared CI/CD pipeline
with independent review, and alerting tested with a real incident drill.

> Northstar Bank is fictional. All customers, accounts, balances and exchange rates are **synthetic**. No real money.

## The problem
Northstar Bank's application teams each built their own infrastructure, pipelines, network access, identity and
monitoring. The result was inconsistent environments, duplicated effort, security gaps and painful operations.

The platform gives every team the same paved road: request a slice of the platform with one Terraform block, ship
through one pipeline, and get the same security and monitoring controls by default. Two teams run on it today, and
one depends on the other at runtime:

| Team | Workload | What it demonstrates |
|---|---|---|
| Payments (money movement) | `apps/payments`: React web, Python API, outbox dispatcher, worker, Azure SQL, Service Bus. Customers send money between CAD and USD accounts | Reliability: a payment is never lost or doubled, even when the worker fails |
| Markets | `apps/fx-rates`: API publishing the bank's synthetic exchange rates from its own database | Reuse: a second team onboarded through the [onboarding guide](docs/onboarding/README.md) and the platform's [onboarding runbook](docs/runbooks/onboard-a-team.md), without changing any shared module |

When a customer sends money to an account in another currency, the payments backend gets the rate from fx-rates,
shows the customer what the recipient will receive, and locks that rate on the payment. If fx-rates is down, only
cross-currency payments are refused; everything else keeps working ([ADR-0014](docs/decisions/0014-cross-currency-payments-and-fx-dependency.md)).

## Architecture

```mermaid
flowchart LR
  DEV["Engineer<br/>feature branch"] --> PR["Pull request<br/>CI: tests · Terraform checks · secret + vulnerability scans · image builds"]
  REV["Independent reviewer"] -->|approves| PR
  PR -->|"merge: app change"| PIPE["Shared deploy pipeline<br/>build once → Trivy scan → push"]
  PR -->|"merge: infra change"| TF["Terraform plan → review → apply"]
  PIPE --> D["*-dev + smoke test"] --> GATE{{"Reviewer approval"}} --> S["*-staging, same image + smoke test"]

  subgraph AZ["Azure · Canada Central"]
    direction TB
    subgraph AKS["AKS · private network"]
      P["payments-dev / -staging<br/>web · api · dispatcher · worker"]
      F["fx-rates-dev / -staging<br/>api"]
    end
    SQL[("Azure SQL<br/>one database per slice<br/>private endpoint")]
    KV["Key Vault per slice<br/>private endpoint"]
    SB[["Service Bus<br/>Entra ID only"]]
    MON["Log Analytics<br/>alerts · ops workbook"]
  end

  TF --> AZ
  D --> AKS
  S --> AKS
  P -->|"rates (in-cluster)"| F
  P --> SQL
  F --> SQL
  P --> SB
  P -.-> KV
  AKS -.-> MON
```

Detail: [architecture](docs/architecture/README.md) (network, identities, data model, payment flow).

## Key decisions and trade-offs
Every significant decision is recorded as an [Architecture Decision Record](docs/decisions/README.md).

| Decision | Why | Trade-off accepted | ADR |
|---|---|---|---|
| One shared AKS cluster; teams isolated by namespace, identity, database and Key Vault | Shares the expensive compute while keeping each team's data, secrets and permissions separate | Weaker isolation than cluster-per-team; production would separate prod from non-prod clusters | [0004](docs/decisions/0004-environment-strategy.md), [0010](docs/decisions/0010-private-endpoints-and-operator-access.md) |
| Dev and staging only, both on one platform; no production environment | Proves promotion and approval gates within a ~$10 budget | Staging shares infrastructure with dev; `environments/staging` defines a separate platform from the same modules but is not applied | [0004](docs/decisions/0004-environment-strategy.md) |
| Platform destroyed after every working session, rebuilt from code | Keeps cost near zero and proves the platform is fully reproducible | No always-on environment; rebuild takes ~15 minutes | [0001](docs/decisions/0001-budget-constrained-azure-design.md) |
| Independent reviewer account; no bypass on `main`, including for the owner | GitHub blocks self-approval, so every merge and staging deployment carries a recorded second approval | One person controls both accounts in this portfolio setting | [0006](docs/decisions/0006-source-control-and-review-model.md) |
| Passwordless everywhere: GitHub → Azure via OIDC, pods → Azure via workload identity | No secret to store, rotate or leak | Sign-in depends on Entra ID; a mismatched federated credential fails with a less obvious error than a wrong password | [0011](docs/decisions/0011-cicd-identity-oidc.md) |
| Private endpoints for SQL and Key Vault; Service Bus and ACR public with Entra ID only | Data stores are unreachable from the internet | Private Service Bus and ACR need Premium tiers, outside the budget | [0010](docs/decisions/0010-private-endpoints-and-operator-access.md) |
| One reusable deploy pipeline; build once, promote the same image by commit SHA | Every team gets the same scan, gates and smoke tests; staging runs exactly what dev tested | Teams adopt the platform's pipeline rather than writing their own | [0013](docs/decisions/0013-shared-deploy-pipeline.md) |
| Dependabot with grouped weekly updates; Trivy and gitleaks blocking in CI; risk acceptances expire | Dependencies don't silently age, and exceptions can't be forgotten | Weekly review effort; major upgrades are planned work | [0012](docs/decisions/0012-dependency-and-supply-chain-hygiene.md) |
| Transactional outbox and idempotency for payments | Correctness comes from database transactions, not from "exactly once" messaging | More moving parts (dispatcher, outbox table) | [0002](docs/decisions/0002-transactional-outbox-and-idempotency.md) |
| Payments calls fx-rates server-side and locks the rate on the payment; fx-rates outage refuses only cross-currency payments | Customers receive exactly what they were shown, and one team's outage has a small blast radius | A runtime dependency between teams that needs its own alerting and availability target | [0014](docs/decisions/0014-cross-currency-payments-and-fx-dependency.md) |
| Terraform modules versioned with Git tags; remote state in Azure Storage with Entra ID auth | Environments upgrade deliberately; no state on laptops or access keys | Module changes need a release step | [0008](docs/decisions/0008-terraform-remote-state.md), [0009](docs/decisions/0009-module-versioning-with-git-tags.md) |

## What's built
| Area | What's there |
|---|---|
| **Infrastructure as code** | Terraform with remote state; reusable modules (networking, aks, registry, database, messaging, monitoring, workload) pinned by Git tag |
| **Networking and security** | VNet with NSGs, private endpoints and private DNS for SQL and Key Vault, restricted Pod Security, non-root read-only containers |
| **Identity** | OIDC for the pipeline; one workload identity per team per environment; the pipeline may deploy only into namespaces the platform grants |
| **CI/CD** | Protected `main` (PR, independent approval, `ci-passed`). CI: lint, unit and integration tests against SQL Server, Terraform fmt/validate, gitleaks, pip-audit, npm audit, Trivy config scan, image builds. Deploy: build once → scan → push → dev → smoke test → approval → staging |
| **Kubernetes** | AKS with Entra ID sign-in and Azure RBAC; Kustomize base and overlays; probes and resource requests; namespaces per team per environment |
| **Reliability** | Outbox, idempotency keys and database constraints; at-least-once delivery with dead-lettering and a redrive tool |
| **Observability** | Container insights → Log Analytics; alerts (worker down, dead letters, payment pending > 10 min); an operations workbook; runbooks; a blameless incident report |
| **Onboarding** | A new team gets its namespace, identity, database and Key Vault from one Terraform block, and a deploy pipeline from a ~25-line workflow |

## Incident drill
The payments worker was scaled to zero on purpose while a customer sent a payment. The payment stayed **pending**
(no false completion, no double debit), the "worker down" alert paged on-call, and the "payment pending" alert
followed. After the worker was restored, the queued message was processed once and the payment completed.
Report: [2026-11-30 payments worker down](docs/incidents/2026-11-30-payments-worker-down.md).

## Repository layout
| Path | Owner | Purpose |
|---|---|---|
| `infrastructure/bootstrap/` | Platform | Remote-state storage and the pipeline identity (created once) |
| `infrastructure/modules/` | Platform | Reusable Terraform modules |
| `infrastructure/environments/` | Platform | `dev` (the applied platform, hosting dev and staging slices) and `staging` |
| `infrastructure/scripts/` | Platform | Workload setup, deploy and smoke-test scripts |
| `.github/workflows/` | Platform | CI, the shared deploy pipeline (`deploy-app.yml`) and each team's caller workflow |
| `apps/payments/` | Payments team | Web, backend (API, dispatcher, worker), Kubernetes manifests, tests |
| `apps/fx-rates/` | Markets team | API, Kubernetes manifests, tests |
| `docs/` | All | Architecture, decisions, onboarding, runbooks, incident reports |

## Running locally
Payments runs locally with Docker Compose (SQL Server and the Service Bus emulator): see
[apps/payments/README.md](apps/payments/README.md). fx-rates runs with an in-memory database: see
[apps/fx-rates/README.md](apps/fx-rates/README.md).

## Cost
About **$10 in total**. Free tiers first (Azure SQL free offer, Basic tiers); the cluster is destroyed after every
session and rebuilt from code. See [ADR-0001](docs/decisions/0001-budget-constrained-azure-design.md).

## Production gaps
What a production version would add:

- Separate platforms (and subscriptions) per environment, with production isolated.
- Premium Service Bus and ACR with private endpoints.
- Terraform plan on pull request and apply after approval, in the pipeline.
- Ingress with TLS and a web application firewall.
- Multiple replicas, pod disruption budgets and autoscaling; progressive delivery (canary or blue-green).
- The shared pipeline published for cross-repository use, so teams can keep their own repositories.
- Alerts and dashboards for every workload, not only payments, and an availability target for fx-rates.
- A NetworkPolicy so only payments can reach fx-rates.
