# BKS Members Management

One FastAPI app with a PostgreSQL database: the staff website, the member page and the link to the gates.

## What is built
- **Members**: detailed search with filters, select and export to Excel, full details, add, edit, status (active, on hold with an end date, left), family, photos, Excel import and update
- **Money**: monthly periods, receive payment, receipts with QR, reversal, daily collection, dues list by date with Excel, waive off and restart with approval
- **Access control**: rules, gates and cameras, manual allow or block, card QR, event passes, gate check page, entry log with Excel, gateway PC for Hikvision
- **Library**: issue and return with receipts (print, PDF, email, second screen), search, select and export, A4 barcode labels, transactions, reports, guests with deposit
- **Office**: dashboard by role, staff logins and roles, settings, activity log
- **Member page** `/static/me.html`: login by email code, dues, receipts, family cards

## Not built yet
Desks and kiosk, receivables and sponsorships, venue booking calendar, messages and reminders, sponsor offers, Tally export, second screen and slideshow, Padasala link, the BKS Elite phone app.

## Where things are
| File | What it does |
|---|---|
| `app/services.py`, `app/billing.py` | Dues, payments, waive offs. The only place with money rules |
| `app/access_rules.py` | Who may enter and until when. The only place with this rule |
| `app/api_access.py` | Access control pages, gates, log, events, gateway |
| `app/gateway/` | The program for the BKS PC. Staff download it from the Access control page |
| `app/api_office.py`, `app/reports.py` | Dashboard, dues list, waive off, settings |
| `app/api_lending.py`, `app/static/library.js` | The library desk |
| `app/api_search.py`, `app/static/members.js` | Member search and export |
| `app/permissions.py` | What each role may do |
| `app/static/` | The screens |
| `migrations/` | Database changes. The app applies them on every start |

## Tests
    pip install -r requirements-dev.txt
    pytest
Set `TEST_DATABASE_URL` to an EMPTY, throw-away PostgreSQL database to test on PostgreSQL. The tests delete everything in it.

## First login on Render
1. In the Environment tab add `INITIAL_ADMIN_PASSWORD` (a long password). The first start creates the user `admin`.
2. Log in, choose a new password, then delete `INITIAL_ADMIN_PASSWORD`.
3. For member login codes and library email receipts add `SMTP_USER` and `SMTP_PASSWORD`.
