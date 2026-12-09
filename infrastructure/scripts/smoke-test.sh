#!/usr/bin/env bash
# Smoke test: one real request from INSIDE the namespace, to the address the app's team chose, e.g. for payments
#   web (nginx) -> payments-api -> database (private endpoint, workload identity):
#   infrastructure/scripts/smoke-test.sh payments dev http://payments-web:8080/api/health/ready
# Passes only if the address answers 2xx. Runs a short-lived curl pod that meets the "restricted" policy.
set -euo pipefail

usage="usage: smoke-test.sh <app> <env> <in-cluster-url>"
app="${1:?$usage}"
env="${2:?$usage}"
url="${3:?$usage}"
namespace="${app}-${env}"

overrides='{
  "spec": {
    "securityContext": {"runAsNonRoot": true, "runAsUser": 100, "seccompProfile": {"type": "RuntimeDefault"}},
    "containers": [{
      "name": "smoke",
      "image": "curlimages/curl:8.11.1",
      "args": ["-fsS", "--retry", "10", "--retry-delay", "3", "--retry-all-errors", "'"${url}"'"],
      "securityContext": {"allowPrivilegeEscalation": false, "capabilities": {"drop": ["ALL"]}}
    }]
  }
}'

echo "== Smoke test: GET ${url} (namespace ${namespace})"
kubectl run "smoke-$(date +%s)" -n "${namespace}" --rm -i --restart=Never \
  --image=curlimages/curl:8.11.1 --overrides="${overrides}"
echo
echo "== Smoke test passed"
