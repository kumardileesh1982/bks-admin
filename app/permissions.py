"""Which role may do what. Roles are fixed here; the admin gives each user one role."""
PERMS: dict[str, set[str]] = {
    "admin": {"*"},
    "treasurer": {"members.view", "members.export", "members.edit", "payments.receive", "payments.reverse", "waiver.request", "waiver.approve", "reports.view",
                  "access.view"},
    "general_secretary": {"members.view", "members.export", "waiver.approve", "reports.view", "access.view"},
    "president": {"members.view", "members.export", "waiver.approve", "waiver.approve_large", "reports.view", "access.view"},
    "accounts": {"members.view", "members.export", "members.edit", "payments.receive", "payments.reverse", "waiver.request", "reports.view"},
    "membership": {"members.view", "members.export", "members.edit", "waiver.request", "access.view"},
    "office_secretary": {"members.view", "members.export", "members.edit", "payments.receive", "library.use", "library.guest_create", "events.manage", "passes.issue",
                         "access.manage", "access.view", "access.check"},
    "office_staff": {"members.view", "payments.receive", "waiver.request", "library.use", "events.manage", "access.view", "access.check"},
    "library": {"library.use"},
    "badminton": {"badminton.view"},
    "security": {"access.check"},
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
}


def allowed(role: str, perm: str) -> bool:
    p = PERMS.get(role, set())
    return "*" in p or perm in p
