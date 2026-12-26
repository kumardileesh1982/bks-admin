# BKS Members Management

One FastAPI app with a PostgreSQL database: the staff website, the member page and the link to the gates.

## What is built
- **People**: members with full details and required fields chosen by the admin; spouse and children as associate members with their own profile and subscriptions (never Membership); search by category with export; photos; Excel import and update
- **Subscriptions**: monthly periods, payment, receipts, reversal, dues by date, waive off with approval, stopping a subscription
- **Other money**: payers, invoices, recurring charges, payment receipts made from an invoice or directly into a ledger, split payments, payment vouchers, desks with their own payment windows, plain receipts and a tracking list (desk money is never sent to the accounts or Tally). A receipt can change its ledger and payment mode; anything else is returned and made new
- **Ledgers and banks**: the names used in Tally, bank accounts with their purpose
- **Events**: hall booking with start and end date and time, a registration form for each event with a public link, Jotform Excel, QR passes, who may enter, brochure and calendar for members
- **Privilege offers**: discounts, privileges and free offers with limits, privilege card with a number that changes every minute, private check page for providers
- **Access control**: an entry mode for each door (members, registered guests and members, registered guests, registered members), gates and cameras, manual allow or block, entry log, gateway PC for Hikvision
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
| `app/pay.py` | Payment methods and split payments |
| `app/api_ledgers.py`, `app/static/ledgers.js` | Ledgers and bank accounts |
| `app/api_import.py`, `app/static/import.js` | Import with matching of the columns |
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

## Uploads from Excel
Import > **Download the Excel format** gives one file with a sheet for each upload and a guide (`app/upload_format.py`). The rules of each upload are in `app/api_import.py`. Old payments are for information only. Account receipts are real receipts and are counted.

## People, wishes and WhatsApp
- **Staff logins**: the admin ticks what each person can see and do (`app/permissions.py`). The ready lists only fill the ticks. A waive off is sent to a named approver.
- **Wishes**: new members, birthdays and wedding days on a hall screen (`app/wishes.py`), off until the admin switches them on. Members marked "No wishes" are never shown.
- **WhatsApp**: automatic messages go only through Meta's Cloud API (`app/whatsapp.py`). In Render add `WHATSAPP_TOKEN` and `WHATSAPP_PHONE_ID`. The template names are set in Messages.
- **Export**: Import and export > all data in one Excel file, and all photos in a zip (`app/api_export.py`).

With the BKS upload format, Import reads every filled sheet together and saves all of them or none. An import runs beside the website (`app/jobs.py`): the page asks every second if it is ready. After a restart of the server the page says that nothing was saved.

## Before the real start
Import > **Start fresh, keep the members** clears test payments, settings, events and gates in the parts that are ticked. Members, family, photos, cards, subscriptions, paid-up-to dates, monthly fees, staff logins and books stay. It is switched off for ever by **Go live**.

## Update 12
- **Categories** (VIP, Sponsor, ExCom, Contributor, and any the admin adds in Lists and forms): `member_groups`, `members.groups`; VIP stays in `members.vip`. A category can be left out of automatic and bulk emails and WhatsApp (`groups.quiet`). Login codes and single messages sent by hand still go.
- Entry mode **Only chosen categories** for each gate and for the gate check page, for example a vehicle gate only for VIP.
- **Staff and guests** (`access_people`): people who are not members, with dates, vehicles, photo and an own card number that starts with 4. In every entry mode unless `always` is off.
- **Approvals** (`approvals`, page `#/approvals`): a payment voucher, and a new member not added by a full admin, need another person. Before the approval a voucher is not counted and not sent to Tally; a member has the status `pending`, no subscription and no invoice. Both can be switched off in Settings. Records made before this update need no approval.
- **Membership cards** (`#/cards`): CR80 cards at 300 dpi for a Zebra or any card printer; print, PDF or picture, front and back.
- Card QR codes are now always normal QR codes. Before, the short number became a Micro QR, which phones and most readers cannot read. The number inside is the same.
- Colourful dashboard (`board.js`).

## Update 13
- Answers for a page that was left are dropped (`api` in `app.js`), so a slow page can no longer draw or show its error over the next one.
- **Desks for each login** (`users.desks`, ticked in Staff logins): whole desks, or only some items. Checked on the server for the payment, the lists, the receipts and the settling. Logins without a choice keep every desk.
- Photos: the member's photo is at the top of the member page. The separate associate photo is gone; spouse and children have their own. File names for bulk photos: `10245.jpg`, `10245_spouse.jpg`, `10245_ChildName.jpg`, `10245_family.jpg`.
- **Chip numbers** (`chip` on member cards, family members and access people): for contactless cards. The gateway gives the doors the QR number and the chip number. Download the gateway program again if an older one is already in use.

## Update 14
- **Family numbers** (`app/numbers.py`): a main member's number ends with 0, the spouse has 1, the children 2 to 9, the oldest first. Only the digit is saved (`family_members.digit`), so the numbers follow the main number. Missing ones are given at every start, after an import and when someone is added. A number that was given stays, because it is on the printed card. The Family sheet of the upload format has a column for own numbers.
- **BKS Elite**: the Card page has the membership card and the privilege card. The main member swipes through the family. A spouse or child signs in with the own email (`family_logins`) and sees only the own cards, subscriptions, notices and events; never dues, receipts or the rest of the family.
- An email shared with the main member opens the main member's app. An email shared by two family members opens nothing.

## Update 15
- **Member Wi-Fi** (`app/wifi/`, design in `docs/WIFI.md`): off until the hardware is chosen in Member Wi-Fi > Rules and hardware. For UniFi add `UNIFI_URL` and `UNIFI_API_KEY` in Render.

## Update 16
- **Phone menu** (`shell` in `app.js`): on a phone the office pages have a bar at the bottom with the four most used pages, and Menu opens all pages in groups. Nothing changed on a computer.
- **Colours** (`app/static/theme.js`): six colours for the office pages and for BKS Elite. Each person chooses, saved on that phone or computer.
- **Library in BKS Elite** (`/member-app/books`): members and family look for a book by name, number or author and see if it is available. Never who has it.
- **BenefitPay in BKS Elite** (`app/api_online_pay.py`, table `payment_claims`): off until the IBAN is written in Settings. The member pays in BenefitPay and uploads the screenshot; it waits in Approvals (`payments.approve`). The receipt is made only when it is approved. BenefitPay has no public way to fill in its form from another app, so the amount, IBAN, name and note have Copy buttons. Automatic amounts need a BenefitPay merchant contract through a bank.

## Update 17
- **My details in BKS Elite** (`app/api_my_details.py`, `app/static/me-details.js`): members change their own details and those of the family. It is the same record as in the office, and every change is in the Activity log with `member-app`. A spouse or child changes only the own details.
- **Requests** (table `member_requests`, page Approvals, permission `members.requests`): a new child or spouse and a new photo need approval. The membership number and the card are made only then.
- The name, CPR and membership number cannot be changed in the app. In the office a saved CPR is locked too; only the full admin can correct a typing mistake.
