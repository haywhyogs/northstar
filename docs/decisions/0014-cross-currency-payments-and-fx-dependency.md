# ADR-0014: Cross-currency payments depend on fx-rates; the rate is fixed at acceptance

- **Status:** Accepted
- **Date:** 2026-12-13
- **Decided by:** Project owner

## Context
Northstar Bank customers hold CAD or USD accounts. A payment between accounts in different currencies needs an
exchange rate, which the Markets team publishes through its fx-rates API. This creates the platform's first
runtime dependency between two teams' services, so three questions need an answer: who calls fx-rates, which rate a
payment uses, and what happens to payments when fx-rates is unavailable.

## Decision
- **Only the payments backend calls fx-rates**, over in-cluster Service DNS in the same environment
  (`fx-rates-api.fx-rates-<env>.svc.cluster.local:8000`, set as `FX_RATES_URL`). The browser never calls fx-rates
  and never supplies a rate. fx-rates stays internal, with no public address.
- **The rate is fixed when the payment is accepted.** The API fetches it, converts with banker's rounding to whole
  cents, and stores `fx_rate`, `credit_amount_cents` and `credit_currency` on the payment in the same transaction as
  the debit. The worker credits the stored amount and never calls fx-rates, so a rate change or an fx-rates outage
  between acceptance and settlement cannot change what the recipient receives.
- **Quotes are indicative.** `GET /fx/quote` and `GET /fx/rates` let the customer see the amount before sending; the
  rate is fetched again at acceptance.
- **Graceful degradation.** Calls use a 2-second timeout. If fx-rates is unavailable, cross-currency payments are
  refused with 503 before anything is written, and same-currency payments are unaffected. Payments readiness does
  not depend on fx-rates, so an fx-rates outage never takes payments pods out of service.
- Every call carries `X-Correlation-ID`, so one payment can be traced across both teams' logs.

## Alternatives considered
- **Browser calls fx-rates directly:** exposes another team's service publicly and lets the client influence the rate.
- **Worker converts at settlement:** the recipient could receive a different amount than the customer was shown,
  and an fx-rates outage would block settlement and fill the dead-letter queue.
- **Cache rates in payments:** survives short outages, but adds staleness rules the Markets team should own.
  A reasonable next step, with a maximum rate age.
- **Service Bus event for rate updates:** decouples the teams further, but is more than this scale needs.

## Consequences
- ✅ What the customer sees is what the recipient receives, with the rate recorded for audit.
- ✅ An fx-rates outage has a small, predictable blast radius.
- ⚠️ payments now depends on fx-rates for cross-currency payments; fx-rates needs its own alerting and an agreed
  availability target.
- Next: a NetworkPolicy so only payments namespaces (and fx-rates' own smoke test) can reach fx-rates (Cilium network
  policy is enabled on the cluster; the pipeline's namespace role must be confirmed to allow NetworkPolicy objects).

## References
- Kubernetes Service DNS: https://kubernetes.io/docs/concepts/services-networking/dns-pod-service/
- Kubernetes NetworkPolicy: https://kubernetes.io/docs/concepts/services-networking/network-policies/
