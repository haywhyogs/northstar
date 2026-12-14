# Architecture

> Living document. Diagrams use Mermaid, which GitHub renders automatically.

## 1. The four layers and the end-to-end journey

```mermaid
flowchart TB
  subgraph L1["1 · Developer workflow"]
    ENG["Platform/app engineer<br/>(main GitHub account)"] -->|feature branch| PR[Pull request]
    REV["Independent reviewer<br/>(second GitHub account)"] -->|approves| PR
  end

  subgraph L2["2 · Delivery platform: GitHub Actions"]
    CHK["CI checks (parallel)<br/>tests · terraform fmt/validate · scans · image builds"] --> BLD["Build image once<br/>tag = commit SHA"]
    BLD --> PUSH[Push to ACR]
    PUSH --> DEV["Deploy to *-dev<br/>+ smoke tests"]
    DEV --> GATE{{"Manual approval<br/>(reviewer)"}}
    GATE --> STG["Deploy same image to *-staging<br/>+ smoke tests"]
  end

  subgraph L3["3 · Azure foundation"]
    OIDC["Entra ID<br/>OIDC federation"]
    AKS[AKS cluster]
    ACR[(Container Registry)]
  end

  subgraph L4["4 · Workloads and operations"]
    APP["payments: web · api · worker<br/>fx-rates: api"]
    MON["Container insights · Log Analytics<br/>3 alerts · ops workbook"]
  end

  TF["Terraform plan → review → apply<br/>(operator, after merge)"]
  PR --> CHK
  PR -. infra changes .-> TF
  TF --> AKS
  L2 -. "no stored secrets" .-> OIDC
  PUSH --> ACR
  STG --> AKS
  AKS --> APP
  APP --> MON
```

## 2. Azure foundation (budget version: ADR-0001, ADR-0004)

One platform is applied (the `dev` folder). It hosts **four slices**: payments and fx-rates, each in dev and staging.
Shared pieces are the expensive engine that holds no team's data; each slice owns its identity, database, Key Vault
(and queues), so one team can't reach another's data.

```mermaid
flowchart LR
  OP["Operator<br/>kubectl port-forward"] --> WEB
  GH["GitHub Actions<br/>OIDC, no secrets"] -->|"deploy into listed namespaces only"| AKS
  GH -->|AcrPush| ACR
  subgraph RG["rg-northstar-dev · Canada Central"]
    subgraph VNet["VNet"]
      subgraph AKSsub["AKS subnet"]
        subgraph AKS["AKS cluster · 2 nodes · Entra ID + Azure RBAC"]
          subgraph NS1["ns: payments-dev · payments-staging"]
            WEB[web] --> API[api]
            DSP[dispatcher]
            WRK[worker]
          end
          subgraph NS2["ns: fx-rates-dev · fx-rates-staging"]
            FX[fx-rates api]
          end
          AMA["monitoring agents<br/>(Container insights)"]
        end
      end
      subgraph PEsub["Private endpoint subnet"]
        PESQL([SQL private endpoint])
        PEKV([Key Vault private endpoints · one per slice])
      end
    end
    DNS["Private DNS zones<br/>privatelink.database.windows.net<br/>privatelink.vaultcore.azure.net"]
    subgraph SQLS["Azure SQL server (shared, serverless free offer)"]
      DBP[(payments · payments-staging)]
      DBF[(fx-rates · fx-rates-staging)]
    end
    KV["Key Vaults<br/>one per slice"]
    SB[["Service Bus (Basic)<br/>queues: payments, payments-staging<br/>public endpoint · Entra-only"]]
    ACR[("ACR (Basic)<br/>public endpoint · Entra-only")]
    LAW["Log Analytics<br/>alerts → email · workbook"]
  end
  PESQL --- SQLS
  PEKV --- KV
  VNet -. resolves via .- DNS
  API --> PESQL
  WRK --> PESQL
  FX --> PESQL
  API -. workload identity .-> PEKV
  DSP --> SB --> WRK
  AKS -. AcrPull .-> ACR
  AMA -. logs + pod status .-> LAW
```

| Shared (platform team) | Per slice (team × environment) |
|---|---|
| AKS cluster and nodes, VNet + private DNS, SQL **server**, Service Bus **namespace**, ACR, Log Analytics, the deploy pipeline | Kubernetes namespace, managed identity (workload identity), **database**, queues (optional), **Key Vault** |

**Why SQL and Key Vault are private but Service Bus and ACR aren't:** private endpoints for Service Bus and ACR
need their Premium tiers (hundreds of USD per month). They stay on public endpoints that only accept Entra ID identities. See ADR-0001.

## 3. Three separate identities

| Identity | Who | How it authenticates | What it may do |
|---|---|---|---|
| CI/CD identity | GitHub Actions | OIDC federation (short-lived token, no stored secret) | Read the dev resource group, push to ACR, deploy into its listed namespaces only. It **can't** change infrastructure: Terraform is applied by an operator after review |
| Workload identity | Pods (one per app) | AKS workload identity (federated with a Kubernetes service account) | Only that app's SQL database, queue and Key Vault secrets |
| Customer identity | Bank customers | App login (password hash in SQL, session token) | Only their own accounts and transactions |

A compromised pipeline can't read customer data. A compromised pod can't change infrastructure. A customer can't see another customer's account.

## 4. Payments data model

Money is stored as whole **cents** (`BIGINT`). Source: `apps/payments/backend/migrations/versions/`.

```mermaid
erDiagram
    customers ||--o{ accounts : owns
    accounts ||--o{ payments : "sends (from)"
    accounts ||--o{ payments : "receives (to)"
    payments ||--|{ ledger_entries : "records money movement"
    accounts ||--o{ ledger_entries : "is moved on"
    payments ||--o{ outbox_messages : "announces"

    customers { uuid id PK
      nvarchar email UK
      nvarchar password_hash }
    accounts { uuid id PK
      nvarchar account_number UK
      char currency "CAD|USD"
      bigint opening_balance_cents
      bigint balance_cents "CHECK >= 0" }
    payments { uuid id PK
      bigint amount_cents "CHECK > 0, sender currency"
      bigint credit_amount_cents "recipient currency"
      decimal fx_rate "NULL = same currency"
      nvarchar status "pending|processing|completed|failed"
      nvarchar idempotency_key "UNIQUE per sender"
      nvarchar correlation_id }
    ledger_entries { bigint id PK
      nvarchar entry_type "debit|credit, UNIQUE per payment"
      bigint amount_cents }
    outbox_messages { uuid id PK
      nvarchar payload "JSON"
      datetime2 published_at "NULL = not sent yet" }
```

| Rule (enforced by the database) | Protects against |
|---|---|
| `ck_accounts_balance_non_negative` | Overdrafts, even if application code has a bug |
| `uq_payments_sender_idempotency_key` | **Double-click** creating two payments and two debits |
| `uq_ledger_entries_payment_entry_type` | **Duplicate Service Bus message** crediting twice |
| Reconciliation: `opening + credits − debits = balance` | Silent drift between the ledger and balances |

## 5. Payment flow (the reliability scenario)

```mermaid
sequenceDiagram
    autonumber
    actor A as Customer A (CAD)
    participant API as Payments API
    participant FX as fx-rates (Markets team)
    participant DB as Azure SQL (ledger)
    participant D as Outbox dispatcher
    participant SB as Service Bus
    participant W as Payment worker

    A->>API: Send 1,000.00 CAD to Customer B (USD account)
    API->>FX: GET /rates/CAD/USD (only when currencies differ; 2 s timeout)
    FX-->>API: 0.729927
    API->>DB: ONE transaction: payment (pending, rate + 729.93 USD locked) + debit A + outbox row
    API-->>A: "Pending: they receive 729.93 USD"
    D->>DB: Read unsent outbox rows
    D->>SB: Publish message (payment id, correlation id)
    D->>DB: Mark outbox row sent
    SB->>W: Deliver (at least once)
    W->>DB: ONE transaction: already processed? skip. Otherwise credit B the locked amount + mark completed
    W->>SB: Complete message
    Note over API,FX: fx-rates down → cross-currency payments refused (503), same-currency payments unaffected.
    Note over SB,W: Worker down → messages wait in the queue, payment stays pending.<br/>Repeated failures → dead-letter queue.
```
