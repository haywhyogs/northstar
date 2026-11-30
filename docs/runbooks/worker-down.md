# Runbook: payments worker is down

**Alert:** `payments-<env>: worker is down` (Sev 1), from Azure Monitor.
**Symptom:** new payments stay **Pending**. Senders are debited; recipients aren't credited yet. No money is lost: the messages wait in
the Service Bus queue for up to 1 day (then they dead-letter, see [dead-letter runbook](dead-letter-redrive.md)).

## 1. What kind of problem is it?
```bash
kubectl get deployments -n payments-dev
```
| Worker shows | Means | Go to |
|---|---|---|
| `0/0` | Someone scaled it to zero | Step 2a |
| `0/1` | It should run but can't | Step 2b |
| `1/1` | It's running now (it was briefly down, or the alert has no data) | Step 3 |

## 2a. Scaled to zero
```bash
kubectl get events -n payments-dev --sort-by=.lastTimestamp | grep -i worker
```
Look for `ScalingReplicaSet ... from 1 to 0` and its time. Find out whether it was planned (a change or a drill). If not, restore it:
```bash
kubectl scale deployment payments-worker -n payments-dev --replicas=1
```

## 2b. Can't run
```bash
kubectl get pods -n payments-dev -l app.kubernetes.io/name=payments-worker
kubectl describe pod <worker-pod> -n payments-dev | sed -n '/^Events:/,$p'
kubectl logs <worker-pod> -n payments-dev --previous --tail=50
```
| Pod shows | Usual cause |
|---|---|
| `Pending` + `Insufficient cpu/memory` | The node is full (see the 2026-11-26 note: 2 nodes needed) |
| `ImagePullBackOff` | Wrong image tag or the registry is unreachable |
| `CrashLoopBackOff` | The app crashes on start: read `logs --previous` (database or Service Bus access? missing setting?) |

If a release caused it, roll back: `kubectl rollout undo deployment/payments-worker -n payments-dev` (or redeploy the previous commit's image).

## 3. Confirm recovery
- Pending payments turn **Completed** within a minute or two.
- Balances: each sender debited once, each recipient credited once.
- The alert sends **Resolved** (it can take 5–20 minutes after recovery).
- Check the dead-letter queue is empty (dead-letter runbook, step 1).

## 4. Afterwards
Write an incident report in [docs/incidents](../incidents/) (example: [2026-11-30 worker down](../incidents/2026-11-30-payments-worker-down.md)).
