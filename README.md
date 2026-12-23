# BKS Members Management

One FastAPI app with a PostgreSQL database: the staff website, the member page and the link to the gates.

## What is built
- **People**: members with full details and required fields chosen by the admin; spouse and children as associate members with their own profile and subscriptions (never Membership); search by category with export; photos; Excel import and update
- **Subscriptions**: monthly periods, payment, receipts, reversal, dues by date, waive off with approval, stopping a subscription
- **Other money**: payers (company, organisation, individual), invoices, recurring charges that show as due without an invoice, general receipts, payment vouchers, desks with settlement, daily collection
- **Events**: hall booking without overlaps, registrations (also from Jotform Excel), QR passes, gate, brochure and calendar for members
- **Sponsor offers**: discounts, privileges and free offers with limits, privilege card with a number that changes every minute, private check page for providers
- **Access control**: gates and cameras, manual allow or block, entry log, gateway PC for Hikvision
- **Library**: issue and return with receipts, labels, transactions, reports, guests with deposit
- **Office**: dashboard by role, staff logins and roles, lists and forms, settings, activity log
- **Pages for phones**: `/static/me.html` (member), `/static/check.html` (provider), `/static/pass.html` (guest)

- **Messages**: due reminders by email with a daily limit, manual or automatic; receipts by email, WhatsApp Web or SMS; editable texts; problems reported by members
- **Tally**: XML and Excel for any dates, with a ledger for each charge, service and payment method
- **Screens**: bill and receipt QR on a second screen, ExCom review, slideshow for halls, notices
- **Padasala**: a key-protected link for the separate Padasala system (parent lookup and collections)
- **BKS Elite app**: the member page at `/app`, which members put on the home screen of an iPhone or Android phone

## Not built yet
App Store and Play Store versions of BKS Elite. They need Apple and Google developer accounts.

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
| `app/api_billing.py`, `app/api_desks.py`, `app/static/finance.js` | Invoices, recurring charges, receipts, vouchers, desks |
| `app/api_offers.py`, `app/api_events.py` | Sponsor offers and events |
| `app/api_lists.py`, `app/static/people.js` | Lists, required fields, add member, associate profiles |
| `app/messaging.py`, `app/api_messages.py` | Reminders, email queue, texts, problems from members |
| `app/api_tally.py` | Tally export |
| `app/api_screens.py`, `app/static/screens.js` | Notices, hall screens, ExCom review, Padasala link |
| `app/static/me.js`, `app/static/sw.js` | The BKS Elite app |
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
3. For all email (login codes, receipts, reminders) add `SMTP_USER` and `SMTP_PASSWORD`. With Gmail, the password is an app password.
4. For SMS add `SMS_URL`, the provider's https address with `{to}` and `{text}` in it, and `SMS_KEY` if the address has `{key}`.
