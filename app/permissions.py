"""What each person may see and do. The roles are ready-made choices to start from; the admin ticks the final list for each person."""
PERMS: dict[str, set[str]] = {
    "admin": {"*"},
    "treasurer": {"members.view", "members.export", "members.edit", "payments.receive", "payments.approve", "payments.reverse", "waiver.request", "waiver.approve", "reports.view",
                  "access.view", "billing.view", "billing.manage", "vouchers.create", "vouchers.approve", "desks.receive", "desks.settle", "offers.view", "events.view", "tally.export", "ledgers.manage", "messages.send", "problems.answer", "review.show"},
    "general_secretary": {"vouchers.approve", "members.approve", "members.view", "members.export", "waiver.approve", "reports.view", "access.view", "billing.view", "offers.view", "events.view", "review.show"},
    "president": {"vouchers.approve", "members.approve", "members.view", "members.export", "waiver.approve", "waiver.approve_large", "reports.view", "access.view", "billing.view", "offers.view", "events.view", "review.show"},
    "accounts": {"members.view", "members.export", "members.edit", "payments.receive", "payments.reverse", "waiver.request", "reports.view", "billing.view", "billing.manage", "vouchers.create", "desks.receive", "desks.settle", "events.view", "tally.export", "ledgers.manage", "messages.send", "problems.answer"},
    "membership": {"members.requests", "members.view", "members.export", "members.edit", "waiver.request", "access.view", "messages.send", "problems.answer", "review.show", "cards.print"},
    "office_secretary": {"members.requests", "cards.print", "wifi.view", "members.view", "members.export", "members.edit", "payments.receive", "payments.approve", "library.use", "library.guest_create", "events.manage", "passes.issue",
                         "access.manage", "access.view", "access.check", "billing.view", "billing.manage", "desks.receive", "desks.settle", "offers.view", "offers.manage", "messages.send", "problems.answer", "review.show", "displays.manage", "padasala.view", "members.number"},
    "office_staff": {"members.view", "payments.receive", "waiver.request", "library.use", "events.manage", "access.view", "access.check", "billing.view", "desks.receive", "offers.view"},
    "library": {"library.use"},
    "badminton": {"badminton.view"},
    "security": {"access.check"},
    "desk": {"desks.receive"},
    "custom": set(),  # only what the admin ticks
}
ROLES = set(PERMS)

# Plain words for the staff page.
WORDS = {
    "members.view": "See members", "members.edit": "Add and edit members", "members.export": "Export member lists", "payments.receive": "Receive payments",
    "payments.approve": "Approve BenefitPay payments sent from the app", "payments.reverse": "Reverse payments", "waiver.request": "Request waive off", "waiver.approve": "Approve waive offs",
    "waiver.approve_large": "Give the second approval for large waive offs", "reports.view": "Reports", "library.use": "Library desk",
    "library.guest_create": "Guest library members", "events.manage": "Events and registrations", "passes.issue": "Issue event passes",
    "access.view": "See access control", "access.manage": "Manage access, allow manually, open gates", "access.check": "Check cards at the gate",
    "badminton.view": "Badminton players and dues",
    "billing.view": "See invoices and recurring charges", "billing.manage": "Create invoices, recurring charges and payers",
    "vouchers.create": "Payment vouchers (money paid out)", "vouchers.approve": "Approve payment vouchers of other people",
    "members.requests": "Approve requests from the app: new child or spouse, new photo", "members.approve": "Approve new members", "cards.print": "Print membership cards", "desks.receive": "Receive at desks", "desks.settle": "Settle desk collections",
    "offers.view": "See privilege offers", "offers.manage": "Set up privilege offers", "events.view": "See events",
    "tally.export": "Export to Tally", "ledgers.manage": "Ledgers and bank accounts", "members.number": "Change every member detail, also the member number", "messages.send": "Send due reminders", "problems.answer": "Answer problems reported by members",
    "wifi.view": "See member Wi-Fi, history and reports", "wifi.manage": "Manage member Wi-Fi: rules, block and disconnect",
    "review.show": "ExCom review screen", "displays.manage": "Notices and hall screens", "padasala.view": "Padasala link",
}


def perms_of(who) -> set[str]:
    """`who` is a user, or the name of a role."""
    own = getattr(who, "perms", None)
    return set(own) if own is not None else PERMS.get(getattr(who, "role", who), set())


def allowed(who, perm: str) -> bool:
    p = perms_of(who)
    return "*" in p or perm in p


CUSTOM = "*"  # in the list of items: the desk may also write its own item


def desk_items(user, desk_id: int) -> set[str] | None | bool:
    """What a login may collect at a desk: True for everything, a set of items, or None when the desk is not for this person."""
    own = getattr(user, "desks", None)
    if own is None or "*" in perms_of(user):
        return True
    if str(desk_id) not in own:
        return None
    items = own[str(desk_id)]
    return True if items is None else set(items)
