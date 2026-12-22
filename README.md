# BKS Members Management: backend

Phase 1 so far: the billing rules, the database, the business rules on top of it, and the Odoo member import.

## What is here
- `app/billing.py`: monthly periods with start and end dates, VAT, payment allocation, outstanding dues. Pure functions.
- `app/models.py`: database tables (members, subscription types, charges and rates, periods, payments, allocations, waivers with approvals, status history, audit log). Nothing is deleted.
- `app/services.py`: receiving a payment (several months, several subscriptions, duplicate check), reversals, waive offs with approval rules, member status (active, on hold, left), premises access, and the audit log.
- `app/importer.py` and `scripts/import_members.py`: import members from the Odoo export. Doubtful rows go to a review list.
- `app/main.py`: FastAPI app with `/health` and `/billing/preview`.
- `app/auth.py`, `app/security.py`, `app/permissions.py`: staff login (password and token), roles, lock after 5 wrong attempts, and user management by the admin.
- `migrations/`: Alembic migrations. The app applies them on every start, so tables are created or updated safely.
- `app/api_members.py`, `app/api_admin.py`, `app/static/`: member endpoints and the staff screens.
- `tests/`: 39 tests, including the real Odoo invoices, roles and migrations.

## Run the tests
    pip install -r requirements-dev.txt
    pytest

## Import members
    python scripts/import_members.py members.xlsx
Set `DATABASE_URL` to import into PostgreSQL. Without it a local `bks.db` file is used.

## Deploy on Render (from GitHub)
1. Push this folder to a GitHub repository.
2. In Render choose New, then Blueprint, and select the repository. `render.yaml` creates the web service and the PostgreSQL database.
3. Check the plan names and region in the Render dashboard. Use a paid database with backups for real member data.
The Docker image also runs on Amazon later.

## Staff web screens
Open the service address in a browser. Screens so far: login, forced password change, member search, member profile with dues, receive payment, and (admin only) import members from the Odoo Excel export. The pages are plain HTML and JavaScript in `app/static`, served by the same app, so there is nothing extra to deploy.

## Not built yet
Login and roles, the staff screens, the library, Tally export, receivables, events, the BKS Elite app, messages, access control, and the Padasala system.

## First login (Render)
1. In the service's Environment tab add `INITIAL_ADMIN_PASSWORD` (a long password).
2. On the first start the app creates the user `admin` with that password.
3. Log in at `POST /auth/login`, then change the password at `POST /auth/change-password`.
4. Delete `INITIAL_ADMIN_PASSWORD` from the Environment tab.
`/docs` is switched off when `ENVIRONMENT=production`.
