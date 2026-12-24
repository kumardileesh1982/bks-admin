"""Which role may do what. Roles are fixed here; the admin gives each user one role."""
PERMS: dict[str, set[str]] = {
    "admin": {"*"},
    "treasurer": {"members.view", "members.export", "members.edit", "payments.receive", "payments.reverse", "waiver.request", "waiver.approve", "reports.view",
                  "access.view", "billing.view", "billing.manage", "vouchers.create", "desks.receive", "desks.settle", "offers.view", "events.view", "tally.export", "ledgers.manage", "messages.send", "problems.answer", "review.show"},
    "general_secretary": {"members.view", "members.export", "waiver.approve", "reports.view", "access.view", "billing.view", "offers.view", "events.view", "review.show"},
    "president": {"members.view", "members.export", "waiver.approve", "waiver.approve_large", "reports.view", "access.view", "billing.view", "offers.view", "events.view", "review.show"},
    "accounts": {"members.view", "members.export", "members.edit", "payments.receive", "payments.reverse", "waiver.request", "reports.view", "billing.view", "billing.manage", "vouchers.create", "desks.receive", "desks.settle", "events.view", "tally.export", "ledgers.manage", "messages.send", "problems.answer"},
    "membership": {"members.view", "members.export", "members.edit", "waiver.request", "access.view", "messages.send", "problems.answer", "review.show"},
    "office_secretary": {"members.view", "members.export", "members.edit", "payments.receive", "library.use", "library.guest_create", "events.manage", "passes.issue",
                         "access.manage", "access.view", "access.check", "billing.view", "billing.manage", "desks.receive", "desks.settle", "offers.view", "offers.manage", "messages.send", "problems.answer", "review.show", "displays.manage", "padasala.view", "members.number"},
    "office_staff": {"members.view", "payments.receive", "waiver.request", "library.use", "events.manage", "access.view", "access.check", "billing.view", "desks.receive", "offers.view"},
    "library": {"library.use"},
    "badminton": {"badminton.view"},
    "security": {"access.check"},
    "desk": {"desks.receive"},
}
ROLES = set(PERMS)

# Plain words for the staff page.
WORDS = {
    "members.view": "See members", "members.edit": "Add and edit members", "members.export": "Export member lists", "payments.receive": "Receive payments",
    "payments.reverse": "Reverse payments", "waiver.request": "Request waive off", "waiver.approve": "Approve waive off",
    "waiver.approve_large": "Second approval for large waive offs", "reports.view": "Reports", "library.use": "Library desk",
    "library.guest_create": "Guest library members", "events.manage": "Events and registrations", "passes.issue": "Issue event passes",
    "access.view": "See access control", "access.manage": "Manage access, allow manually, open gates", "access.check": "Check cards at the gate",
    "badminton.view": "Badminton players and dues",
    "billing.view": "See invoices and recurring charges", "billing.manage": "Create invoices, recurring charges and payers",
    "vouchers.create": "Payment vouchers (money paid out)", "desks.receive": "Receive at desks", "desks.settle": "Settle desk collections",
    "offers.view": "See privilege offers", "offers.manage": "Set up privilege offers", "events.view": "See events",
    "tally.export": "Export to Tally", "ledgers.manage": "Ledgers and bank accounts", "members.number": "Change every member detail, also the member number", "messages.send": "Send due reminders", "problems.answer": "Answer problems reported by members",
    "review.show": "ExCom review screen", "displays.manage": "Notices and hall screens", "padasala.view": "Padasala link",
}


def allowed(role: str, perm: str) -> bool:
    p = PERMS.get(role, set())
    return "*" in p or perm in p
