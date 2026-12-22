"""Which role may do what. Roles are fixed here; the admin gives each user one role."""
PERMS: dict[str, set[str]] = {
    "admin": {"*"},
    "treasurer": {"members.view", "members.edit", "payments.receive", "payments.reverse", "waiver.request", "waiver.approve", "reports.view"},
    "general_secretary": {"members.view", "waiver.approve", "reports.view"},
    "president": {"members.view", "waiver.approve", "waiver.approve_large", "reports.view"},
    "accounts": {"members.view", "members.edit", "payments.receive", "payments.reverse", "waiver.request", "reports.view"},
    "membership": {"members.view", "members.edit", "waiver.request"},
    "office_secretary": {"members.view", "members.edit", "payments.receive", "library.use", "library.guest_create", "events.manage", "passes.issue", "access.manage"},
    "office_staff": {"members.view", "payments.receive", "waiver.request", "library.use", "events.manage"},
    "library": {"library.use"},
    "badminton": {"badminton.view"},
}
ROLES = set(PERMS)


def allowed(role: str, perm: str) -> bool:
    p = PERMS.get(role, set())
    return "*" in p or perm in p
