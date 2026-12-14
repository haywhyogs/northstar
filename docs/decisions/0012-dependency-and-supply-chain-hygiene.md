# ADR-0012: Dependency updates and supply-chain checks

- **Status:** Accepted
- **Date:** 2026-11-25
- **Decided by:** Project owner

## Context
Base images, Python and npm libraries and GitHub Actions all age. Unpatched dependencies are one of the most common
sources of vulnerabilities, and a bank expects evidence that they are tracked, reviewed and either fixed or formally
accepted. Updates must not bypass the same review and CI that every other change goes through.

## Decision
- **Dependabot** opens update pull requests for Docker base images, Python (uv), npm and GitHub Actions.
  - Minor and patch updates are **grouped**: one PR per ecosystem per week, instead of one per package.
  - **Major versions are ignored** by the scheduled updates and planned as their own work, since they usually need
    code changes. Python version changes are planned the same way (image tags make them look like minor bumps).
  - **Security updates are never held back**, majors included.
- Dependabot PRs go through the normal process: CI, independent approval, squash merge.
- **Blocking checks in CI:** gitleaks (secrets), pip-audit and npm audit (known vulnerable libraries), Trivy
  configuration scan (high and critical), and a no-push image build so a broken base image fails the PR, not the deploy.
- **Image scan at deploy:** Trivy blocks images with fixable critical vulnerabilities before they are pushed.
- **Risk acceptance:** an exception goes in `.trivyignore.yaml` with the reason and an **expiry date**. After it
  expires, the finding blocks again, so exceptions can't be forgotten.

## Alternatives considered
- **Renovate**: more configurable, but Dependabot is built into GitHub and needs no extra app.
- **One PR per package**: more granular, but creates review noise that leads to rubber-stamping.
- **Auto-merge minor updates**: faster, but bypasses the independent review that the branch ruleset requires.

## Consequences
- ✅ Dependencies stay current, and every update has a recorded review and passing CI.
- ✅ Accepted risks are visible, justified and time-limited.
- ⚠️ Weekly review effort, and major upgrades accumulate until they are scheduled.
- Production would add image signing, an SBOM (software bill of materials) per build and an admission policy that only
  allows images from the platform registry.

## References
- Dependabot options: https://docs.github.com/code-security/dependabot/working-with-dependabot/dependabot-options-reference
- Trivy: https://trivy.dev/latest/docs/
- gitleaks: https://github.com/gitleaks/gitleaks
