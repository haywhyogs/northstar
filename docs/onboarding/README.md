# Onboarding guide for application teams

This guide takes your team from "we have an app" to "it runs in dev and staging, with the same security controls as
payments". The platform team provisions your Azure resources; you add your app, its Kubernetes files and a small
deploy workflow. Replace **`<app>`** with your app's name: lowercase letters, digits and hyphens, e.g. `fx-rates`.

**Reference implementation:** the Markets team's `fx-rates` app (`apps/fx-rates/`). Copy from it.

---

## 1. What you get

| You get | Details |
|---|---|
| **Two namespaces** | `<app>-dev` and `<app>-staging` on the shared AKS cluster, enforcing the Kubernetes `restricted` Pod Security Standard |
| **An Azure identity per environment** | `id-<app>-<env>`, linked to your pods through workload identity. No passwords, keys or connection strings |
| **A database per environment** | On the shared Azure SQL server, private endpoint only. Only your identity has access |
| **A Key Vault per environment** | Private endpoint only. Your identity can read its secrets |
| **Queues (optional)** | Service Bus queues, Entra ID access only |
| **The deploy pipeline** | build once → vulnerability scan → push → dev → smoke test → reviewer approval → staging (same image) |
| **Monitoring** | Your pods' logs and status are collected into Log Analytics automatically |

Your identity, database, queues and Key Vault are yours alone. Other teams' pods can't reach them, and the pipeline
can deploy only into your namespaces.

## 2. What your app must do

- [ ] Run as a **non-root user** (numeric `USER` in the Dockerfile, e.g. `USER 10001`).
- [ ] Write only to `/tmp` (an `emptyDir` mount). The root filesystem is read-only.
- [ ] Read configuration from **environment variables** (`DB_SERVER`, `DB_NAME`, `KEY_VAULT_URI`).
- [ ] Authenticate to Azure with **workload identity** (`DefaultAzureCredential` in Python; Entra access token for Azure SQL).
- [ ] Expose **readiness and liveness endpoints** returning 200 (e.g. `/health/ready`, `/health/live`).
- [ ] Log **JSON lines to stdout**.
- [ ] Use **synthetic data only**.

## 3. Request onboarding

Open a GitHub issue titled **"Onboard `<app>`"** for the platform team with:

| Field | Example (fx-rates) |
|---|---|
| App name | `fx-rates` |
| Image folders (each folder with a Dockerfile becomes an image `<app>-<folder>`) | `api` |
| Port and health paths | `8000`, `/health/ready`, `/health/live` |
| Queue needed? | No |
| Generated secrets (names only, never values) | None |
| Alert wanted? | Pod-down alert to on-call |

The platform team confirms when your slices are ready. Until then, the pipeline can't deploy into your namespaces.

## 4. Add your app (one PR)

### 4a. App code
Put your code and Dockerfile in `apps/<app>/<image-folder>/`.

### 4b. Kubernetes files
Copy `apps/fx-rates/kubernetes/` to `apps/<app>/kubernetes/` and replace every `fx-rates`:

```
apps/<app>/kubernetes/
├── base/
│   ├── kustomization.yaml         files list + settings shared by all environments
│   ├── serviceaccount.yaml        must be named <app> (the identity trusts only this name)
│   └── <image-folder>/
│       ├── deployment.yaml        container, probes, resources, security context
│       └── service.yaml           in-cluster address, e.g. http://<app>-api:8000
└── overlays/
    ├── dev/kustomization.yaml     namespace <app>-dev
    └── staging/kustomization.yaml namespace <app>-staging
```

Keep these exactly as in fx-rates, or the namespace will reject the pod or the identity won't work:
- `azure.workload.identity/use: "true"` on the pod and `serviceAccountName: <app>`
- the `securityContext` blocks (non-root, `RuntimeDefault` seccomp, read-only root filesystem, drop all capabilities)
- the `replacements` in each overlay (they insert the identity's client ID and the image at deploy time)

Adjust: port, health paths, `resources.requests` (keep them small; the nodes are shared).

**Secrets:** list secret **names** in `apps/<app>/generated-secrets.txt` and tell the platform team; values are
generated straight into your Key Vault. **Database schema:** a Job named `<app>-migrate` in your base runs before each
rollout (see `apps/payments/kubernetes/base/migrate/job.yaml`).

Check it renders:
```bash
cd apps/<app>/kubernetes/overlays/dev && printf 'DB_SERVER=test\nDB_NAME=test\nKEY_VAULT_URI=test\n' > platform.env && printf 'IDENTITY_CLIENT_ID=test-client-id\nAPI_IMAGE=test-image\n' > deploy.env && kubectl kustomize . | grep -E "namespace:|image:|client-id" ; cd -
```
Expect `namespace: <app>-dev`, `image: test-image` and `client-id: test-client-id`. Both `.env` files are
git-ignored. Repeat for `overlays/staging`.

### 4c. Deploy workflow: `.github/workflows/deploy-<app>.yml`
Calls the platform's shared pipeline. No deploy logic of your own.

```yaml
name: deploy-<app>

on:
  push:
    branches: [main]
    paths:
      - apps/<app>/**
      - .github/workflows/deploy-<app>.yml
  workflow_dispatch: {}

concurrency:
  group: deploy-<app>
  cancel-in-progress: false

permissions:
  contents: read
  id-token: write

jobs:
  deploy:
    uses: ./.github/workflows/deploy-app.yml
    with:
      app: <app>
      images: '["api"]'
      smoke-url: http://<app>-api:8000/health/ready
```

### 4d. CI job
In `.github/workflows/ci.yml`, copy the `fx-rates` job for your app and add it to `ci-passed` → `needs`.

### 4e. Open the PR
```bash
git switch main && git pull && git switch -c feature/<app>-app && git add apps/<app> .github/workflows && git status
```
Check that no `platform.env` or `deploy.env` is listed, then:
```bash
git commit -m "<app>: app, Kubernetes files and deploy pipeline" && git push -u origin feature/<app>-app && gh pr create --fill --base main
```

`main` is protected: the PR needs one approval from someone other than the author and a green `ci-passed` check.
Branches are `feature/<description>` or `fix/<description>`; PRs are squash-merged. To read a CI failure: PR →
**Checks** → the red job → the red step.

## 5. First deploy

Merging starts **deploy-`<app>`** in GitHub Actions:
1. **build**: builds, scans (Trivy blocks fixable critical vulnerabilities) and pushes your image, tagged with the commit SHA.
2. **deploy-dev**: deploys to `<app>-dev`, waits for readiness, runs the smoke test.
3. **deploy-staging**: waits for **reviewer approval**, then deploys the same image and runs the smoke test.

Verify:
```bash
kubectl get deployments,pods -n <app>-dev
```
```bash
kubectl port-forward -n <app>-dev svc/<app>-api 8000:8000
```
To redeploy without a code change (e.g. after the platform is rebuilt): **Actions → deploy-`<app>` → Run workflow**.

## 6. Logs and alerts

| Question | Where |
|---|---|
| Are my pods running? | Portal → AKS cluster → **Monitoring → Insights** → Containers, filter by namespace |
| My app's logs | Log Analytics → **Logs**: `ContainerLogV2 \| where PodNamespace == "<app>-dev" \| order by TimeGenerated desc` |
| Pod status history | `KubePodInventory \| where Namespace == "<app>-dev"` |
| Fired alerts | Portal → **Monitor → Alerts** |

Logs arrive about every 5 minutes. To request an alert, open an issue for the platform team.

## 7. Troubleshooting

| Symptom | Likely cause | Check |
|---|---|---|
| Deploy fails: `No workload`, `forbidden` or `namespace not found` | Your slices aren't ready, or the platform was rebuilt | Ask the platform team |
| Pod rejected: `violates PodSecurity "restricted"` | Missing security settings | Section 4b; `kubectl describe pod` |
| Pod stays `Pending` | Not enough CPU on the nodes | `kubectl describe pod` → Events; lower `resources.requests` |
| App can't reach its database | Service account not named `<app>` | `serviceaccount.yaml`, then ask the platform team |
| Smoke test fails | Wrong `smoke-url`, or the app isn't ready | `kubectl logs deploy/<app>-api -n <app>-dev` |
| Staging job waits | Nobody has approved yet | Actions → the run → **Review deployments** |

Runbooks: [worker down](../runbooks/worker-down.md) · [dead-letter redrive](../runbooks/dead-letter-redrive.md).
