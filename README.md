# BKS Members Management: backend

Phase 1 so far: the billing rules, the database, the business rules on top of it, and the Odoo member import.

## What is here
- `app/billing.py`: monthly periods with start and end dates, VAT, payment allocation, outstanding dues. Pure functions.
- `app/models.py`: database tables (members, subscription types, charges and rates, periods, payments, allocations, waivers with approvals, status history, audit log). Nothing is deleted.
- `app/services.py`: receiving a payment (several months, several subscriptions, duplicate check), reversals, waive offs with approval rules, member status (active, on hold, left), premises access, and the audit log.
- `app/importer.py` and `scripts/import_members.py`: import members from the Odoo export. Doubtful rows go to a review list.
- `app/main.py`: FastAPI app with `/health` and `/billing/preview`.
- `tests/`: 22 tests, including the real Odoo invoices 41896 and 42927.

## Run the tests
    pip install -r requirements.txt
    pytest

## Import members
    python scripts/import_members.py members.xlsx
Set `DATABASE_URL` to import into PostgreSQL. Without it a local `bks.db` file is used.

## Deploy on Render (from GitHub)
1. Push this folder to a GitHub repository.
2. In Render choose New, then Blueprint, and select the repository. `render.yaml` creates the web service and the PostgreSQL database.
3. Check the plan names and region in the Render dashboard. Use a paid database with backups for real member data.
The Docker image also runs on Amazon later.

## Not built yet
Login and roles, the staff screens, the library, Tally export, receivables, events, the BKS Elite app, messages, access control, and the Padasala system.
