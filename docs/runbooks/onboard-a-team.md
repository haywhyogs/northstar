# Runbook: onboard an application team

**Owner:** platform team. The app team's side is in the [onboarding guide](../onboarding/README.md).

**Input:** an onboarding request from the team (app name, image folders, port, health path, queue yes/no,
generated secrets). **Output:** two slices, `<app>-dev` and `<app>-staging`, each with a namespace, a workload
identity, a database, a Key Vault, optional queues and pipeline permission. Hand the result back to the team.

Naming: `<app>` uses hyphens (`fx-rates`); the Terraform module label uses underscores (`fx_rates`).
Key Vault names are limited to 24 characters.

## 1. Terraform change (one PR)

All edits are in `infrastructure/environments/dev/`. Both slices live in the dev platform (ADR-0004).

**1a. `main.tf`: two workload module blocks**, next to `module "payments"` and `module "payments_staging"`. Copy
both and change:

```hcl
module "<app_label>" {
  source = "<same source and ?ref= as payments>"

  app            = "<app>"
  environment    = local.environment
  key_vault_name = "kv-<app>-dev-${random_string.suffix.result}"
  queues         = []   # omit to get one queue named after the app
}

module "<app_label>_staging" {
  source = "<same as above>"

  app            = "<app>"
  environment    = "staging"
  database_name  = "<app>-staging"
  key_vault_name = "kv-<app>-stg-${random_string.suffix.result}"
  queues         = []   # or ["<app>-staging"] if the team needs a queue
}
```
Replace every `payments` in the copied blocks. Queue names must be unique across the Service Bus namespace.

**1b. `main.tf`: pipeline permission.** Add both namespaces to the shared list:
```hcl
pipeline_namespaces = ["payments-dev", "payments-staging", "<app>-dev", "<app>-staging"]
```

**1c. `outputs.tf`: publish the slices.** Add both to `output "workloads"`:
```hcl
      "<app>-dev"     = module.<app_label>
      "<app>-staging" = module.<app_label>_staging
```
The setup script and the deploy pipeline look slices up by namespace in this output.

**1d. Validate and open the PR.**
```bash
cd infrastructure/environments/dev && terraform fmt && terraform init && terraform validate && cd -
```
```bash
git switch -c feature/<app>-platform && git add infrastructure/environments/dev && git commit -m "Dev: onboard <app> (dev + staging slices)" && git push -u origin feature/<app>-platform && gh pr create --fill --base main
```

**1e. After merge: plan, review, apply from `main`.**
```bash
git switch main && git pull
cd infrastructure/environments/dev && export TF_VAR_operator_ip="$(curl -s https://api.ipify.org)" && terraform init && terraform plan -out tfplan
```
Expect **additions only**, per environment: an identity, a federated credential, a database, a Key Vault with its
private endpoint and role assignments, and two pipeline role assignments. Stop if anything changes or is destroyed.
```bash
terraform apply tfplan
```

## 2. Workload setup (per environment)

Creates the namespace, grants the identity access to its database and generates any secrets listed in
`apps/<app>/generated-secrets.txt`. Idempotent. Needs `TF_VAR_operator_ip` set, `az login` as the SQL admin, and
`kubectl` connected.

```bash
infrastructure/scripts/workload-setup.sh <app> dev
infrastructure/scripts/workload-setup.sh <app> staging
```
Each run ends with `Done: <app>-<env>.` Repeat after every rebuild of dev (see [dev session](dev-session.md)).

## 3. Alerts (optional, on request)

Alert rules live in `infrastructure/environments/dev/alerts.tf` and send to the shared action group. To give the team
a pod-down alert, copy `payments_worker_down`, change the name, namespace and container filter, and ship it through
the same PR → plan → apply flow.

## 4. Hand back to the team

Tell the team their slices are ready: namespaces `<app>-dev` and `<app>-staging`, service account name `<app>`,
and that they can open their app PR (Kubernetes files and deploy workflow).

## Troubleshooting

| Symptom | Cause | Check |
|---|---|---|
| Plan wants to change or destroy existing resources | Edited a shared module or another team's block | `git diff` on the PR |
| Key Vault name rejected | More than 24 characters, or underscores | shorten `<app>` in the name |
| Deploy fails: `No workload '<app>-dev'` | 1c missing or not applied | `terraform output workloads` |
| Deploy fails: `forbidden` | 1b missing or not applied | the applied plan |
| Deploy fails: `namespaces "<app>-dev" not found` | Step 2 not run since the last rebuild | run step 2 |
| App can't reach its database | Step 2 not run, or the service account isn't named `<app>` | rerun step 2; check the team's `serviceaccount.yaml` |
