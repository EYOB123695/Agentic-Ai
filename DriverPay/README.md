# DriverPay

DriverPay imports trucking payroll reports (XML), blocks loads that were already imported so drivers are not paid twice, and reports the result on Telegram.

## How it works

1. The n8n workflow starts manually or every 15 minutes.
2. It calls the reconciliation API: `POST http://host.docker.internal:8000/process-xml`.
3. The API records each new load, blocks repeated load numbers, and writes both outcomes to an audit log.
4. n8n sends a Telegram message: a duplicate warning or a success notice.

| Table | Purpose |
| --- | --- |
| `drivers` | Driver details and pay type |
| `loads` | One row per load. `net_pay = gross_pay + fuel_surcharge - advances - deductions` |
| `settlements` | Total payable per driver and payroll period |
| `audit_log` | `LOAD_IMPORTED` and `DUPLICATE_BLOCKED` events |

## Current status

**The pipeline does not run end to end yet.**

- **The reconciliation API is not in this repository.** Without it, the workflow stops at "Send XML to Reconciliation API".
- **The workflow does not attach an XML file to its request.** The API rejected earlier runs with "Field required".
- **The "Duplicates Blocked?" check always takes the duplicate branch**, even with 0 duplicates. Its condition needs to be recreated in the n8n editor.

## Run it

You need Docker Desktop.

1. In this folder, copy `.env.example` to `.env` and set `POSTGRES_PASSWORD`.
2. Run `docker compose up -d`.
3. Open http://localhost:5678 and create or sign in to the n8n owner account.
4. Import `workflows/xml-ingestion-duplicate-alerts.json`.
5. In both Telegram nodes, select your bot credential and replace `YOUR_TELEGRAM_CHAT_ID`.

Postgres is available at `localhost:5466` (user and database: `driverpay`). Stop everything with `docker compose down`. Adding `-v` also deletes the data.
