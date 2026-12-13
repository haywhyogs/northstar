# Northstar: Secure Banking Workload Platform on Azure

A small but credible **Azure platform** that lets application teams provision, secure, deploy and monitor workloads
in a standard, repeatable way. It's a Cloud Platform / DevOps / SRE portfolio project, built and operated end to end.

> Northstar is fictional. All customers, accounts, balances and exchange rates are **synthetic**. No real money.

## The problem it solves
A fictional Canadian bank has every application team building its own infrastructure, pipelines, network access,
identity and monitoring. The result: inconsistent environments, duplicated effort, security gaps, painful operations.

Northstar is the **platform team's answer**: one standard way to get Azure resources, ship code and see what's running.
Two teams use it to prove it's reusable:

| Team | Workload | What it proves |
|---|---|---|
| Payments | `apps/payments`: React web, Python API, outbox dispatcher, worker, Azure SQL, Service Bus | Reliability: a payment is never lost or doubled, even when the worker dies |
| Markets | `apps/fx-rates`: small API serving synthetic exchange rates from its own database | Reuse: a second team onboards through the [onboarding guide](docs/onboarding/README.md), with no platform changes |

## How it fits together

```mermaid
flowchart LR
  DEV["Engineer<br/>feature branch"] --> PR["Pull request<br/>CI: tests · Terraform checks · secret + vulnerability scans · image builds"]
  REV["Independent reviewer<br/>(second GitHub account)"] -->|approves| PR
  PR -->|"merge: app change"| PIPE["Shared deploy pipeline<br/>build once → Trivy scan → push"]
  PR -->|"merge: infra change"| TF["Terraform plan → human review → apply"]
  PIPE --> D["*-dev + smoke test"] --> GATE{{"Reviewer approval"}} --> S["*-staging, same image + smoke test"]

  subgraph AZ["Azure · one resource group · Canada Central"]
    direction TB
    subgraph AKS["AKS · private network"]
      P["payments-dev / -staging<br/>web · api · dispatcher · worker"]
      F["fx-rates-dev / -staging<br/>api"]
    end
    SQL[("Azure SQL<br/>one database per slice<br/>private endpoint")]
    KV["Key Vault per slice<br/>private endpoint"]
    SB[["Service Bus<br/>Entra ID only"]]
    MON["Log Analytics<br/>3 alerts · ops workbook"]
  end

  TF --> AZ
  D --> AKS
  S --> AKS
  P --> SQL
  F --> SQL
  P --> SB
  P -.-> KV
  AKS -.-> MON
```

More detail: [architecture](docs/architecture/README.md) (network, identities, data model, payment flow) ·
[decisions (ADRs)](docs/decisions/README.md).

## What's built
| Area | What's there | Where |
|---|---|---|
| **Infrastructure as code** | Terraform with remote state, 8 reusable modules versioned with Git tags, one environment folder per platform | `infrastructure/` · ADR-0008, 0009 |
| **Networking and security** | VNet, private endpoints + private DNS for SQL and Key Vault, operator IP allow-listing, restricted Pod Security, non-root read-only containers | ADR-0010 |
| **Identity (passwordless)** | GitHub → Azure via **OIDC**; pods → Azure via **AKS workload identity**, one identity per team per environment; no passwords or connection strings anywhere | ADR-0011 |
| **CI/CD** | Protected `main` (PR + independent approval + `ci-passed`); CI runs lint, unit and integration tests (real SQL Server), Terraform fmt/validate, gitleaks, pip-audit, npm audit, Trivy config scan, image builds. One **reusable** deploy pipeline: build once, scan, push, dev, smoke test, **approval**, staging | `.github/workflows/` |
| **Kubernetes** | AKS with Entra ID sign-in and Azure RBAC for Kubernetes; Kustomize base + overlays; probes, resource requests, namespaces per team per environment; the pipeline may deploy only into listed namespaces | `apps/*/kubernetes/` |
| **Reliability** | Transactional outbox + idempotency keys + one DB transaction per step; Service Bus at-least-once delivery with dead-lettering (correctness comes from the database, not from "exactly once") | ADR-0002 |
| **Observability** | Container insights → Log Analytics; alerts (worker down, dead letters, payment pending > 10 min) emailing on-call; an ops workbook; runbooks; a blameless incident report | `docs/runbooks/` · `docs/incidents/` |
| **Platform onboarding** | A guide a new team follows to get its own namespace, identity, database and Key Vault, and a deploy pipeline in ~25 lines | `docs/onboarding/` |

## The incident drill
The payments worker was scaled to zero on purpose. A customer sent a payment: it stayed **pending** (not falsely
completed, no double debit). The "worker down" alert emailed on-call within minutes; the "payment pending > 10 min"
alert followed. The worker was restored, the queued message was processed once, and the payment completed.
Report: [2026-11-30 payments worker down](docs/incidents/2026-11-30-payments-worker-down.md).

## Repository layout
| Path | Owner | Purpose |
|---|---|---|
| `infrastructure/bootstrap/` | Platform | Remote-state storage and the pipeline identity (created once) |
| `infrastructure/modules/` | Platform | Reusable building blocks: networking, aks, registry, database, messaging, identity, monitoring, workload |
| `infrastructure/environments/` | Platform | `dev` (the applied platform, hosting dev and staging slices) and `staging` (not applied, to save money: ADR-0004) |
| `infrastructure/scripts/` | Platform | Workload setup, deploy and smoke-test scripts (used by people and the pipeline) |
| `.github/workflows/` | Platform | CI, the shared deploy pipeline (`deploy-app.yml`), and each team's small caller |
| `apps/payments/` | Payments team | Web, backend (API, dispatcher, worker), Kubernetes files, tests |
| `apps/fx-rates/` | Markets team | API, Kubernetes files, tests |
| `docs/` | Everyone | Architecture, decisions, onboarding, runbooks, incident reports |

## Budget
About **$10 total**. Free tiers first (Azure SQL free offer, Basic tiers), AKS is **destroyed after every working
session** and rebuilt from code in ~15 minutes. See [ADR-0001](docs/decisions/0001-budget-constrained-azure-design.md)
and [ADR-0004](docs/decisions/0004-environment-strategy.md).

## Known limitations (honest list)
Choices made for budget or time, and what a production version would do instead:

- **One cluster hosts dev and staging slices.** Production would have separate platforms (and subscriptions) per environment, with prod isolated.
- **Service Bus and ACR use public endpoints** (Entra ID only). Private endpoints need Premium tiers.
- **Terraform is applied by a person**, after the plan is reviewed. Plan-on-PR and apply-on-approval in the pipeline is a next step.
- **No ingress or public URL**: the apps are reached with `kubectl port-forward`.
- **Single replicas, no autoscaling or pod disruption budgets**; rolling updates only (no canary or blue-green).
- **The shared pipeline lives in this repo** (monorepo). Teams with their own repositories would need it published for cross-repo use.
- Alerts and the dashboard cover payments only; other teams add their own.

## Built with AI assistance
Claude (Anthropic) wrote most of the code and drafts. I made the architecture, cost and security decisions, ran every
infrastructure and Git operation, reviewed every Terraform plan, ran the incident drill, and debugged the failures
along the way (documented in the incident report and runbooks).
