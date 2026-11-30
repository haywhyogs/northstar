# Incident report: payments worker down in payments-dev (drill)

| | |
|---|---|
| **Date** | 2026-11-30 |
| **Environment** | payments-dev (dev AKS cluster) |
| **Type** | Planned drill (the worker was stopped on purpose) |
| **Severity** | Sev 1 (customer payments delayed) |
| **Duration** | 6 minutes of worker outage (12:38–12:44) |
| **Customer impact** | One $250 payment stayed Pending for ~6 minutes. No money lost, no duplicate debit or credit. |
| **Status** | Resolved |

## Summary
The payments worker (which credits the recipient of a transfer) was scaled to zero at 12:38. A customer's $250 transfer at 12:39
was accepted and stored as Pending. The worker-down alert fired at 12:42 (4 minutes after the stop). The on-call engineer found the
worker scaled to 0/0, restored it at 12:44, and the pending payment completed within a minute. Balances were checked: the sender was
debited once and the recipient credited once.

## Timeline (all times local)
| Time | Event |
|---|---|
| 12:38 | Worker Deployment scaled from 1 to 0 (`ScalingReplicaSet` event); its pod was deleted |
| 12:39 | Customer sends $250. The API saves the payment, the sender's debit and an outbox message in **one database transaction**; the payment shows **Pending** |
| 12:39–12:44 | The dispatcher publishes the message to the Service Bus queue; with no worker, it waits there safely |
| 12:42 | Azure Monitor alert **"payments-dev: worker is down"** fires (Sev 1); email to on-call |
| 12:43 | Investigation: `kubectl get deployments -n payments-dev` shows the worker at `0/0` (scaled down, not crashing); `kubectl get events` shows the scale-down at 12:38 |
| 12:44 | Worker scaled back to 1 replica |
| < 12:45 | The worker reads the queued message, credits the recipient; the payment shows **Completed** |
| 13:02 | Alert auto-resolves ("Resolved" email) |

## Detection
Container insights sends a pod inventory to Log Analytics every 5 minutes. A log search alert checks the latest snapshot every
5 minutes and fires when no `payments-worker` pod is Running. **Time to detect: 4 minutes.**
An earlier version of the alert counted pods over a 10-minute window and detected the same outage ~19 minutes late; it was changed
to look only at the latest snapshot before this drill.

## Root cause
The worker Deployment was scaled to zero replicas (deliberately, for the drill). In a real incident the same symptom could come from a
crash loop, a bad release, or someone scaling it down by mistake. `0/0` (wanted 0) points to a deliberate change; `0/1` (wanted 1,
running 0) would point to a crash, a scheduling problem or a bad image.

## Why no money was lost or duplicated
- **One transaction:** the payment, the sender's debit and the outbox message commit together, or not at all.
- **Durable queue:** the message waited in Service Bus until a worker was back (the queue's time-to-live is 1 day; after that it
  dead-letters, see [dead-letter runbook](../runbooks/dead-letter-redrive.md)).
- **Idempotent worker:** crediting checks the payment ID, so a redelivered message can't credit twice.
Service Bus delivers *at least once*; correctness comes from the transaction, the outbox and idempotency, not from the queue.

## Resolution
`kubectl scale deployment payments-worker -n payments-dev --replicas=1`, then confirmed the payment completed and balances were correct.

## What went well
- The alert fired within 4 minutes and named the problem.
- `get deployments` → `get events` found the cause in under a minute.
- The design held: no lost or duplicated money, and the backlog cleared by itself once the worker returned.

## What could be better (prevention and follow-ups)
| # | Action | Why |
|---|---|---|
| 1 | Turn on the AKS **audit log** (control-plane diagnostic setting to Log Analytics) | Events show **what** happened, not **who** ran the scale command |
| 2 | Run **2 worker replicas** (plus a PodDisruptionBudget) in production | One pod being lost or drained doesn't stop payments |
| 3 | Limit who can scale production Deployments (only the pipeline identity; humans read-only, break-glass for emergencies) | Prevents accidental scale-downs |
| 4 | Add an **alert processing rule** (maintenance window) for planned work and rebuilds | The alert also fires when the workspace has no data yet (seen during a rebuild); mute it during planned work |
| 5 | Add a **"payment pending too long"** alert | Catches customer impact from any cause, not just a missing worker |
| 6 | Faster detection in production (metrics, 1-minute checks) | 4 minutes is fine for dev; production may need 1–2 minutes (more cost) |

## Related
- Alert definition: [infrastructure/environments/dev/alerts.tf](../../infrastructure/environments/dev/alerts.tf)
- Runbook: [worker down](../runbooks/worker-down.md)
