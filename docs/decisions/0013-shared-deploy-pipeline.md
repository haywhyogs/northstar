# ADR-0013: One shared deploy pipeline; build once, promote the same image

- **Status:** Accepted
- **Date:** 2026-12-09
- **Decided by:** Project owner

## Context
With a second team onboarding, copying the payments deploy workflow would give each team its own version of the
pipeline. The copies would drift, and security controls (image scanning, approval gates, smoke tests) would depend on
each team keeping its copy up to date.

## Decision
- The platform owns one **reusable workflow**, `.github/workflows/deploy-app.yml` (`on: workflow_call`).
- Each team adds a small caller workflow with three inputs: the app name, its image folders and its smoke-test URL.
- Every app gets the same stages: build once → Trivy scan → push → deploy `<app>-dev` → smoke test →
  **reviewer approval** → deploy `<app>-staging` → smoke test.
- **Images are built once** and tagged with the Git commit SHA. Staging receives the exact image that passed dev;
  nothing is rebuilt per environment.
- The deploy scripts are app-generic: steps that don't apply (no migration Job, no queue, no generated secrets) are
  skipped, so a new team needs no platform code changes.
- Each team's deploys are serialized with a concurrency group and never cancelled midway.

## Alternatives considered
- **A workflow per team, copied from a template**: simple, but controls drift and fixes must be repeated per team.
- **GitOps (Argo CD or Flux)**: strong for many clusters and teams, but adds components to run and secure; out of
  scope for one small cluster.

## Consequences
- ✅ A pipeline improvement reaches every team at once; onboarding is ~25 lines of workflow.
- ✅ What was tested is what gets promoted.
- ⚠️ The pipeline lives in this repository. Teams in their own repositories would need it published for cross-repo
  use (`uses: <org>/<repo>/.github/workflows/deploy-app.yml@<tag>`), with the deploy scripts versioned alongside it.

## References
- Reusing workflows: https://docs.github.com/actions/sharing-automations/reusing-workflows
- Deployment environments: https://docs.github.com/actions/managing-workflow-runs-and-deployments/managing-deployments/managing-environments-for-deployment
