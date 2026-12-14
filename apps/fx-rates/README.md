# fx-rates (Markets team)

Publishes Northstar Bank's **synthetic** exchange rates from its own Azure SQL database, for other services to look
up. It is the second workload on the platform, onboarded with [docs/onboarding](../../docs/onboarding/README.md).

| | |
|---|---|
| Image folder | `api/` → image `fx-rates-api` |
| Port | `8000` |
| Health | `/health/live` (process up), `/health/ready` (database reachable; creates and seeds the table on first success) |
| Endpoints | `GET /rates`, `GET /rates?base=CAD`, `GET /rates/{base}/{quote}` (e.g. `/rates/CAD/USD`; inverses of published pairs are derived) |
| Consumers | payments backend, for cross-currency payments (ADR-0014) |
| Settings | `DB_AUTH=entra`, `DB_SERVER`, `DB_PORT`, `DB_NAME`, `LOG_LEVEL` |
| Azure access | workload identity → its own database (no queue, no secrets) |

The rates are fixed demo values, and every answer says `"synthetic": true`.

Run the tests locally (in-memory SQLite, no Azure):

```bash
cd apps/fx-rates/api && uv run pytest
```
