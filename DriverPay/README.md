# DriverPay

DriverPay imports trucking payroll reports (XML), blocks loads that were already imported so drivers are not paid twice, and reports the result on Telegram.

## How it works

1. Every 15 minutes, or when run manually, the n8n workflow reads the `.xml` files in `inbox/`.
2. It sends each file to the reconciliation API (`POST /process-xml`).
3. The API saves new loads, blocks load numbers it has already seen, updates each driver's settlement, and writes an audit log.
4. The API moves the file to `inbox/processed/`, or to `inbox/failed/` if the report is not valid.
5. n8n sends a Telegram message: success, duplicates blocked, or import failed.

A file is imported completely or not at all. New loads for a settlement that is no longer `PENDING` are rejected.

| Table | Purpose |
| --- | --- |
| `drivers` | Driver details and pay type. New drivers are added from the report |
| `loads` | One row per load. `net_pay = gross_pay + fuel_surcharge - advances - deductions` |
| `settlements` | Per driver and period. `final_payable = total_gross - total_deductions + previous_balance`, where `total_gross` includes the fuel surcharge and `total_deductions` includes advances |
| `audit_log` | `LOAD_IMPORTED` and `DUPLICATE_BLOCKED` events |

`previous_balance` is not carried forward automatically. It stays 0 unless you set it.

## Run it

You need Docker Desktop.

1. In this folder, copy `.env.example` to `.env` and set `POSTGRES_PASSWORD`.
2. Run `docker compose up -d --build`.
3. Open http://localhost:5678 and create or sign in to the n8n owner account.
4. Import `workflows/xml-ingestion-duplicate-alerts.json`.
5. In the three Telegram nodes, select your bot credential and replace `YOUR_TELEGRAM_CHAT_ID`.
6. Copy `samples/week45_report.xml` into `inbox/` and run the workflow. Then do the same with `samples/week45_duplicate.xml` to see a duplicate blocked.
7. Activate (publish) the workflow to run it every 15 minutes.

The samples are saved as real rows, so skip step 6 on a database you use for payroll.

| Service | Address |
| --- | --- |
| n8n | http://localhost:5678 |
| API docs | http://localhost:8000/docs |
| Postgres | `localhost:5466` (user and database: `driverpay`) |

If a port is taken, set `N8N_HOST_PORT`, `API_HOST_PORT` or `POSTGRES_HOST_PORT` in `.env`. `docker compose down` stops everything. Adding `-v` also deletes the data.

## Report format

See [samples/week45_report.xml](samples/week45_report.xml). `PayrollPeriod`, `LoadNumber`, `DriverId`, `DriverName` and `GrossPay` are required. Missing amounts count as 0. To support another layout, change `api/report.py`.

## Tests

With the stack running, from this folder in PowerShell:

```powershell
docker build --target test -t driverpay-api-test api
docker run --rm --network driverpay_default --env-file .env -e PGHOST=postgres -e PGUSER=driverpay -e PGDATABASE=driverpay -v "${PWD}:/src" -w /src driverpay-api-test sh -c 'PGPASSWORD=$POSTGRES_PASSWORD python -m pytest -q -p no:cacheprovider api/tests'
```

Each test uses its own temporary schema and does not touch the real tables.
