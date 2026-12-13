# Onboarding a new application team to Northstar

This guide takes a team from "we have an app" to "it runs in dev and staging, behind the same security controls as
payments". Follow it top to bottom. Every command is run from the repository root (`~/Desktop/Northstar`) unless it
says otherwise. In the examples, replace **`<app>`** with your app's name: lowercase letters, digits and hyphens,
e.g. `fx-rates`.

If something here is wrong or missing, that's a bug in the platform: open an issue or a PR against this guide.

> **How this guide was tested:** the Markets team's `fx-rates` app was onboarded with it. Steps 1–2 were done by
> following the guide as written, which exposed 8 gaps (unclear queue settings, hyphens vs underscores, where the
> shared pipeline list lives, local checks before a PR, and more). All were fixed here. Steps 3–5 use the real
> fx-rates files as the worked example.

---

## 1. What the platform gives you

**Words used in this guide:**
- **Platform** = the shared things every team runs on (cluster, SQL server, registry, network, pipeline). The platform team owns it.
- **Slice** = one team's own resources in one environment: a namespace, an identity, a database, a Key Vault, and
  queues if needed. `payments-dev` is one slice, `payments-staging` another. Onboarding = asking for two slices.
- **Namespace** = a named area inside the shared Kubernetes cluster. Names, permissions and limits apply per namespace,
  so teams don't clash, but every namespace shares the same nodes.

| You get | What it is | You don't have to… |
|---|---|---|
| **Your own namespaces** | `<app>-dev` and `<app>-staging` on the shared AKS cluster, with the Kubernetes `restricted` security policy | run a cluster |
| **Your own Azure identity per environment** | `id-<app>-<env>`, linked to your pods through **workload identity** | store passwords, keys or connection strings anywhere |
| **Your own database per environment** | On the shared Azure SQL server, reached through a **private endpoint**. Only your identity is granted access. | manage a server or firewall rules |
| **Your own Key Vault per environment** | Private endpoint; your identity can read secrets | handle secret values by hand |
| **Queues (optional)** | Service Bus queues on the shared namespace, Entra ID roles only | |
| **A container registry** | Shared ACR; images are tagged with the Git commit SHA | |
| **The deploy pipeline** | build once → vulnerability scan → push → dev (automatic) → smoke test → **reviewer approval** → staging (same image) | write or maintain a pipeline |
| **Monitoring** | Container insights collects your pods' logs and status into the shared Log Analytics workspace automatically | install agents |

**Isolation:** teams share the cluster, SQL server and Service Bus namespace, but each team has its **own** identity,
database, queues and Key Vault. Your pods can't read another team's data or secrets, and the pipeline can only deploy
into the namespaces listed for it.

## 2. What your app must do (the contract)

Your app is a container. The platform expects it to:

- [ ] **Run as a non-root user** (a numeric `USER` in the Dockerfile, e.g. `USER 10001`). The namespace refuses root pods.
- [ ] **Not write to its filesystem** except `/tmp` (mount an `emptyDir` there). The root filesystem is read-only.
- [ ] **Read configuration from environment variables**, e.g. `DB_SERVER`, `DB_NAME`, `KEY_VAULT_URI`. The platform fills them in.
- [ ] **Sign in to Azure with workload identity**, never with a password. In Python, `DefaultAzureCredential` does this
      automatically. For Azure SQL, use an Entra access token; there's no SQL password.
- [ ] **Expose a health endpoint** that returns 200 when the app can serve traffic (e.g. `/health/ready`).
      The pipeline's smoke test calls it after every deploy.
- [ ] **Log JSON lines to stdout**, so the lines can be searched in Log Analytics.
- [ ] **Use synthetic data only.** Never real customer data.

## 3. How a change reaches production (branches and reviews)

- `main` is protected: every change goes through a **pull request** with **one approval** from someone other than the
  author, and the **`ci-passed`** check must be green. Nobody can bypass this, including admins.
- Branch names: `feature/<short-description>` (or `fix/…`). PRs are **squash-merged**.
- **What CI checks on every PR:** secret scan (gitleaks), Terraform format and validate, Trivy misconfiguration scan of
  Terraform and Kubernetes files, plus the payments app's tests and image builds.
  > Known gap: CI's *app* tests are payments-specific today. Your images are still built and scanned by the deploy
  > pipeline before anything is pushed. To add your own tests, add a job to `.github/workflows/ci.yml` and list it under
  > `ci-passed` → `needs`.
- **How to read a failure:** open the PR → **Checks** → the red job → expand the red step. The last lines say what failed.

## 4. Onboarding, step by step

There are two PRs and one script, in this order. Order matters: the pipeline can only deploy into namespaces that already exist and
that it's allowed to write to.

```
PR 1  Terraform: your Azure resources + pipeline permission   → plan → review → apply
      Setup:     namespace, database access, secrets          (one script, per environment)
PR 2  App:       code, Dockerfile, Kubernetes files, pipeline caller → merge = first deploy
```

### Step 1: Ask the platform for Azure resources (PR 1)

All edits are in **`infrastructure/environments/dev/`** (`main.tf` and `outputs.tf`). Today both your dev and staging
slices live in the dev platform (ADR-0004).
> Don't edit `infrastructure/modules/…` (that's the shared module every team uses) or anything under `.terraform/`
> (a downloaded copy that Terraform overwrites). **Save the files** before running Terraform.

> **Hyphens vs underscores (easy to mix up).** Your app name `<app>` uses **hyphens**, e.g. `fx-rates`. It becomes your
> namespace, database and Key Vault names, and Kubernetes and Key Vault reject underscores. Only the Terraform
> **module label** (the name in quotes after `module`, and in `module.<label>` references) uses **underscores**,
> e.g. `module "fx_rates"`, by Terraform convention. Change **every** `payments` in your copied blocks: a forgotten
> `kv-payments-dev-…` would clash with payments' own Key Vault.

**1a. Add two `module` blocks to `main.tf`**, one per environment, next to `module "payments"` and
`module "payments_staging"`. Copy those two blocks, paste them below, and change these lines:

```hcl
module "<app_with_underscores>" {            # e.g. module "fx_rates"
  source = "<same source and ?ref= as payments>"   # use the SAME workload module version as payments

  app            = "<app>"
  environment    = local.environment                   # dev
  key_vault_name = "kv-<app>-dev-${random_string.suffix.result}"   # 24 characters max in total
  queues         = []              # ADD this line: [] = no queue (see "Queues" below)
  # every other line: exactly as in module "payments"
}

module "<app_with_underscores>_staging" {
  source = "<same as above>"

  app            = "<app>"
  environment    = "staging"
  database_name  = "<app>-staging"   # both environments share one SQL server, so the names must differ
  key_vault_name = "kv-<app>-stg-${random_string.suffix.result}"
  queues         = []                # CHANGE payments' line to this: [] = no queue
  # every other line: exactly as in module "payments_staging"
}
```

**Queues.** A queue is a mailbox one part of your app drops work into and another part picks up later (payments' API
→ worker). If you don't set `queues`, the module creates **one queue named after the app**: that's why
`module "payments"` has no `queues` line, and `payments_staging` names its own (`["payments-staging"]`), because two
queues can't share a name. **No queue needed?** Use `queues = []` in **both** blocks. Need one? Leave the line out of
the dev block, and use `queues = ["<app>-staging"]` in the staging block.

**1b. Let the pipeline deploy into your namespaces.** Don't add a new block: further down `main.tf`, in the section
*"What the CI/CD pipeline may do in dev"*, there's one shared list for all teams (it's a `locals` value, not part of
any module, which is why it isn't next to the payments blocks). Add your two namespaces to that existing line:

```hcl
# before
pipeline_namespaces = ["payments-dev", "payments-staging"]
# after
pipeline_namespaces = ["payments-dev", "payments-staging", "<app>-dev", "<app>-staging"]
```
Terraform turns each name into one role assignment: "the pipeline may deploy into this namespace, and nowhere else".

**1c. Publish your slices for the scripts and the pipeline.** Open `outputs.tf` → `output "workloads"`. It holds a
list of every team's slices: namespace name = the module that built it. Leave the payments lines as they are and add
yours **inside the same list**:

```hcl
    for namespace, workload in {
      "payments-dev"          = module.payments
      "payments-staging"      = module.payments_staging
      "<app>-dev"     = module.<app_with_underscores>            # add
      "<app>-staging" = module.<app_with_underscores>_staging    # add
      } : namespace => {
```
Why: the setup script and the pipeline find your database, identity and Key Vault names by looking up your namespace
in this output. Without it, they fail with `No workload '<app>-dev'`. (`terraform fmt` lines up the `=` signs.)

**1d. Check locally, then PR, plan, apply.** Terraform is never applied from an unreviewed branch: merge first, then plan
and apply from `main`. First catch typos on your laptop (CI runs the same two checks and fails the PR on them):

```bash
cd infrastructure/environments/dev && terraform fmt && terraform init && terraform validate && cd -
```
`Success! The configuration is valid.` means you can open the PR.

```bash
git switch -c feature/<app>-platform && git add infrastructure/environments/dev && git commit -m "Dev: onboard <app> (dev + staging slices)" && git push -u origin feature/<app>-platform && gh pr create --fill --base main
```
**If CI fails on your PR:** don't open a new PR. Fix the file, then commit and push to the **same branch**: the PR
updates itself and CI runs again.
```bash
git add infrastructure/environments/dev && git commit -m "Fix: <what you fixed>" && git push
```
After approval and merge:
```bash
git switch main && git pull
```
```bash
cd infrastructure/environments/dev && export TF_VAR_operator_ip="$(curl -s https://api.ipify.org)" && terraform init && terraform plan -out tfplan
```
**Read the plan before applying.** Expect only **additions**, for each environment: an identity, a federated
credential, a database, a Key Vault with its private endpoint and role assignments, plus 2 pipeline role assignments.
**Nothing should be changed or destroyed.** If anything is, stop and ask the platform team.
```bash
terraform apply tfplan
```

### Step 2: One-off setup per environment

This creates the namespace, gives your identity access to its database, and generates any secrets you listed (see
step 3e). It's safe to run again. It needs the same terminal as step 1d (`TF_VAR_operator_ip` set), `az login` as the SQL admin, and `kubectl` connected (`az aks get-credentials -g rg-northstar-dev -n aks-northstar-dev`).

```bash
~/Desktop/Northstar/infrastructure/scripts/workload-setup.sh <app> dev
```
```bash
~/Desktop/Northstar/infrastructure/scripts/workload-setup.sh <app> staging
```
Each run ends with `Done: <app>-<env>.`

### Step 3: Add your app's Kubernetes files (PR 2)

**What you're doing:** telling Kubernetes how to run your app. You create 6 small files under
`apps/<app>/kubernetes/`. Kubernetes reads them and creates your pods, gives them an address, and connects them to your
Azure identity.

**Worked example:** the files below are the real ones for **fx-rates**. For another app, copy them and replace every
`fx-rates` with your app name (and `api`, `8000`, `/health/...` with your image folder, port and health paths).

**Before you start:** your app's code and Dockerfile are already in `apps/<app>/<image-folder>/`. For fx-rates that's
`apps/fx-rates/api/` (one image, port `8000`, health at `/health/ready` and `/health/live`, see `apps/fx-rates/README.md`).
Every folder with a Dockerfile becomes an image named `<app>-<folder>`, e.g. `fx-rates-api`.

**What you'll end up with:**
```
apps/fx-rates/kubernetes/
├── base/                          the same in every environment
│   ├── kustomization.yaml         3e: the list of files + shared settings
│   ├── serviceaccount.yaml        3b: who the pods are (links to the Azure identity)
│   └── api/
│       ├── deployment.yaml        3c: how to run the container
│       └── service.yaml           3d: a stable address inside the cluster
└── overlays/
    ├── dev/kustomization.yaml     3f: base + dev's namespace, Azure addresses, image
    └── staging/kustomization.yaml 3f: base + staging's
```
**Why a base and overlays (Kustomize):** write the app once (base), then each environment adds only what differs
(overlay): its namespace, its Azure names, its image version. Kustomize is built into `kubectl`.

#### 3a. Make the folders
```bash
cd ~/Desktop/Northstar && mkdir -p apps/fx-rates/kubernetes/base/api apps/fx-rates/kubernetes/overlays/dev apps/fx-rates/kubernetes/overlays/staging
```

#### 3b. `apps/fx-rates/kubernetes/base/serviceaccount.yaml`: who the pods are
- **What:** a Kubernetes identity for your pods.
- **Why:** in step 1 Terraform created a trust rule: "pods using the service account **`fx-rates`** in namespace
  `fx-rates-<env>` may act as Azure identity `id-fx-rates-<env>`". The name **must** be your app name, or Azure won't
  trust the pods and the database login fails. The client ID is a placeholder: the overlay fills in the real one.
```yaml
# The identity fx-rates pods run as inside Kubernetes. The annotation links it to the Azure identity
# id-fx-rates-<env> (created in guide step 1). The real client ID is filled in by the overlay at deploy time.
apiVersion: v1
kind: ServiceAccount
metadata:
  name: fx-rates
  annotations:
    azure.workload.identity/client-id: SET-BY-OVERLAY
```

#### 3c. `apps/fx-rates/kubernetes/base/api/deployment.yaml`: how to run the container
- **What:** "keep 1 copy of this container running; restart it if it dies".
- **Why each part matters:**
  - `azure.workload.identity/use: "true"` + `serviceAccountName: fx-rates` → the pod gets an Azure token (no passwords).
  - `securityContext` (non-root, read-only filesystem, drop all capabilities) → **required**: the namespace refuses pods without it.
  - `readinessProbe` / `livenessProbe` → Kubernetes only sends traffic when the app is ready, and restarts it if it hangs.
  - `resources.requests` → how much CPU and memory to reserve on a node. Keep it small: the nodes are shared.
  - `envFrom: fx-rates-config` → the settings (database address etc.) arrive as environment variables.
  - `image:` is a placeholder; the overlay replaces it with the image the pipeline built.
```yaml
# The fx-rates API: one pod running the image built from apps/fx-rates/api.
apiVersion: apps/v1
kind: Deployment
metadata:
  name: fx-rates-api
spec:
  replicas: 1
  selector:
    matchLabels:
      app.kubernetes.io/name: fx-rates-api
  template:
    metadata:
      labels:
        app.kubernetes.io/name: fx-rates-api
        azure.workload.identity/use: "true" # inject the Azure identity into this pod
    spec:
      serviceAccountName: fx-rates
      securityContext:
        runAsNonRoot: true
        seccompProfile:
          type: RuntimeDefault
      containers:
        - name: api
          image: fx-rates-api # replaced per environment: <registry>/fx-rates-api:<git-sha>
          ports:
            - name: http
              containerPort: 8000
          envFrom:
            - configMapRef:
                name: fx-rates-config
          readinessProbe: # ready = database reachable; until then the Service sends it no traffic
            httpGet:
              path: /health/ready
              port: http
            periodSeconds: 10
            failureThreshold: 3
          livenessProbe: # live = process not stuck; if this fails, Kubernetes restarts the container
            httpGet:
              path: /health/live
              port: http
            initialDelaySeconds: 10
            periodSeconds: 20
          resources:
            requests: # what the scheduler reserves on a node (keep small: the cluster is shared)
              cpu: 50m
              memory: 128Mi
            limits:
              memory: 256Mi
          securityContext:
            allowPrivilegeEscalation: false
            readOnlyRootFilesystem: true
            capabilities:
              drop: ["ALL"]
          volumeMounts:
            - name: tmp
              mountPath: /tmp
      volumes:
        - name: tmp
          emptyDir: {}
```

#### 3d. `apps/fx-rates/kubernetes/base/api/service.yaml`: a stable address
- **What:** a fixed name, `fx-rates-api:8000`, that always points at the running pod (pods get new IPs when replaced).
- **Why:** the pipeline's smoke test calls `http://fx-rates-api:8000/health/ready` after every deploy (step 4).
```yaml
# A stable in-cluster address for the API: http://fx-rates-api:8000 (only reachable inside the cluster).
apiVersion: v1
kind: Service
metadata:
  name: fx-rates-api
spec:
  selector:
    app.kubernetes.io/name: fx-rates-api
  ports:
    - name: http
      port: 8000
      targetPort: http
```

#### 3e. `apps/fx-rates/kubernetes/base/kustomization.yaml`: the list + shared settings
- **What:** lists the files above, labels everything as part of `fx-rates`, and creates the `fx-rates-config` settings
  that are the same in every environment.
- **Why:** this is what `kubectl apply -k` reads. A file not listed here is ignored.
```yaml
# fx-rates: the parts that are the same in every environment.
apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization

labels:
  - pairs:
      app.kubernetes.io/part-of: fx-rates
    includeSelectors: false

resources:
  - serviceaccount.yaml
  - api/deployment.yaml
  - api/service.yaml

# Settings that are the same everywhere. Addresses, not secrets.
configMapGenerator:
  - name: fx-rates-config
    literals:
      - DB_AUTH=entra
      - DB_PORT=1433
      - LOG_LEVEL=INFO
```

#### 3f. `apps/fx-rates/kubernetes/overlays/dev/kustomization.yaml` (and `staging`): per environment
- **What:** "take the base, put it in namespace `fx-rates-dev`, add dev's Azure addresses, use this image".
- **Why:** the Azure names (database server, identity's client ID, registry) change every time dev is rebuilt, so they
  can't be written in Git. At deploy time `deploy-workload.sh` writes two git-ignored files next to this one:
  `platform.env` (`DB_SERVER`, `DB_NAME`, `KEY_VAULT_URI`) and `deploy.env` (`IDENTITY_CLIENT_ID`, `API_IMAGE`).
  The `replacements` copy the client ID into the service account and the image into the deployment.
- **For staging:** create the same file in `overlays/staging/`, with **two changes**: the comment's first line and
  `namespace: fx-rates-staging`.
```yaml
# fx-rates in dev = the base + this environment's Azure addresses and image version.
# platform.env and deploy.env are written by infrastructure/scripts/deploy-workload.sh at deploy time (git-ignored).
apiVersion: kustomize.config.k8s.io/v1beta1
kind: Kustomization

namespace: fx-rates-dev

resources:
  - ../../base

configMapGenerator:
  # Azure addresses: DB_SERVER, DB_NAME, KEY_VAULT_URI (added to the base's settings)
  - name: fx-rates-config
    behavior: merge
    envs:
      - platform.env
  # Deploy-time values: the identity's client ID and the image reference
  - name: fx-rates-deploy
    envs:
      - deploy.env

# Copy the deploy-time values into the right places.
replacements:
  - source:
      kind: ConfigMap
      name: fx-rates-deploy
      fieldPath: data.IDENTITY_CLIENT_ID
    targets:
      - select:
          kind: ServiceAccount
          name: fx-rates
        fieldPaths:
          - metadata.annotations.[azure.workload.identity/client-id]
  - source:
      kind: ConfigMap
      name: fx-rates-deploy
      fieldPath: data.API_IMAGE
    targets:
      - select:
          kind: Deployment
          name: fx-rates-api
        fieldPaths:
          - spec.template.spec.containers.[name=api].image
```

**Secrets (not needed for fx-rates):** never put a secret value in Git. If your app needs a random secret (e.g. a
signing key), list its **name** in `apps/<app>/generated-secrets.txt`, one per line, and rerun step 2: the script
generates the value straight into your Key Vault. **Database schema (not needed for fx-rates):** if your base has a
Job named `<app>-migrate`, the deploy waits for it before rolling out (see payments' `migrate/job.yaml`).

#### 3g. Check that it renders (catches typos before the PR)
```bash
cd ~/Desktop/Northstar/apps/fx-rates/kubernetes/overlays/dev && printf 'DB_SERVER=test\nDB_NAME=test\nKEY_VAULT_URI=test\n' > platform.env && printf 'IDENTITY_CLIENT_ID=test-client-id\nAPI_IMAGE=test-image\n' > deploy.env && kubectl kustomize . | grep -E "namespace:|image:|client-id" ; cd ~/Desktop/Northstar
```
**Expect:** lines showing `namespace: fx-rates-dev`, `image: test-image` and `client-id: test-client-id`, no error.
The two test files are git-ignored (the pipeline overwrites them). Repeat with `overlays/staging` (expect
`fx-rates-staging`).

### Step 4: Turn on deployments: `.github/workflows/deploy-fx-rates.yml` (still PR 2)

- **What:** your team's small "ticket" for the platform's shared pipeline (`deploy-app.yml`). No deploy logic of your own.
- **Why:** after every merge that changes `apps/fx-rates/`, it builds, scans and deploys your image to dev, runs the
  smoke test, then waits for the reviewer before staging: the same controls as payments.
- **The three inputs:** `app` (your folder and namespace prefix), `images` (your image folders), `smoke-url` (the
  Service address from 3d + your health path).

```yaml
# The Markets team's deploy: calls the platform's shared pipeline (deploy-app.yml).
name: deploy-fx-rates

on:
  push:
    branches: [main]
    paths:
      - apps/fx-rates/**
      - .github/workflows/deploy-fx-rates.yml
  workflow_dispatch: {} # "Run workflow" button: redeploy after dev is rebuilt

# One fx-rates deployment at a time; never cancel one halfway through.
concurrency:
  group: deploy-fx-rates
  cancel-in-progress: false

permissions:
  contents: read
  id-token: write # lets the pipeline get an OIDC token to sign in to Azure (no stored secret)

jobs:
  deploy:
    uses: ./.github/workflows/deploy-app.yml
    with:
      app: fx-rates
      images: '["api"]'
      smoke-url: http://fx-rates-api:8000/health/ready
```

**Open PR 2** with the app code, the Kubernetes files, the workflow and this guide:
```bash
cd ~/Desktop/Northstar && git switch main && git pull && git switch -c feature/fx-rates-app && git add apps/fx-rates .github/workflows/deploy-fx-rates.yml docs/onboarding/README.md && git status
```
Check the list: `apps/fx-rates/...` files, the workflow and the guide in green, and **no** `platform.env` / `deploy.env`. Then:
```bash
git commit -m "fx-rates: app, Kubernetes files and deploy pipeline" && git push -u origin feature/fx-rates-app && gh pr create --fill --base main
```

### Step 5: First deploy

Merging PR 2 starts **deploy-fx-rates** in GitHub Actions (Actions tab):

1. **build**: builds `fx-rates-api`, scans it (Trivy blocks fixable critical vulnerabilities), pushes it.
2. **deploy-dev**: applies `overlays/dev`, waits until the pod is ready, runs the smoke test.
3. **deploy-staging**: **waits for the reviewer's approval**, then deploys the **same image** and runs the smoke test.

Check it yourself:
```bash
kubectl get deployments,pods -n fx-rates-dev
```
`READY 1/1`, `STATUS Running` = healthy. Try the API (Ctrl+C to stop):
```bash
kubectl port-forward -n fx-rates-dev svc/fx-rates-api 8000:8000
```
Open http://localhost:8000/rates. Expect a list of rates, each with `"synthetic": true`.

## 5. Monitoring: where to look

| Question | Where |
|---|---|
| Are my pods running and restarting? | Portal → AKS cluster → **Monitoring → Insights** → Containers, filter by namespace |
| My app's logs | Log Analytics workspace → **Logs**: `ContainerLogV2 \| where PodNamespace == "<app>-dev" \| order by TimeGenerated desc` |
| Pod status history | `KubePodInventory \| where Namespace == "<app>-dev"` |
| Fired alerts | Portal → **Monitor → Alerts** |

Logs arrive about every 5 minutes. Alerts are per team: today the alert rules and the ops workbook cover payments
(`infrastructure/environments/dev/alerts.tf`, `workbook.tf`). To get your own, copy a rule, change the namespace,
and send it as a Terraform PR (step 1d flow).

## 6. Troubleshooting

| Symptom | Likely cause | Check |
|---|---|---|
| Deploy fails: `No workload '<app>-dev' in the dev platform's outputs` | Step 1c missing, or not applied | `terraform output workloads` |
| Deploy fails: `forbidden` | Namespace not in `pipeline_namespaces` (1b), or not applied | the plan from step 1d |
| Deploy fails: `namespaces "<app>-dev" not found` | Step 2 not run since dev was last rebuilt | run step 2 |
| Pod `CreateContainerConfigError` / rejected: `violates PodSecurity "restricted"` | Missing security settings | step 3c checklist; `kubectl describe pod` |
| Pod stays `Pending` | Not enough CPU on the nodes for its requests | `kubectl describe pod` → Events (`Insufficient cpu`); lower requests or ask the platform team |
| App can't reach the database | Identity not granted (step 2) or wrong ServiceAccount name | rerun step 2; ServiceAccount must be `<app>` |
| Smoke test fails | Wrong `smoke-url`, or app not ready | `kubectl logs deploy/<name> -n <app>-dev` |
| Staging job waits forever | Nobody approved | GitHub → Actions → the run → **Review deployments** |

Runbooks: [worker down](../runbooks/worker-down.md) · [dead-letter redrive](../runbooks/dead-letter-redrive.md) ·
[dev session](../runbooks/dev-session.md) · [Terraform state recovery](../runbooks/terraform-state-recovery.md).

**After dev is rebuilt** (it's destroyed between sessions to save money): run step 2 for each environment again, then
**Actions → deploy-\<app> → Run workflow**.
