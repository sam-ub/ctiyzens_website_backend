"""
Permission matrix. app.core.deps.require_role() and every module router
should reference Role, not raw strings.

Role itself now lives in app.models.user (it's a real column on User), not
here — this module just defines what each role is allowed to do.

TODO: flesh out PERMISSIONS once the per-module actions are defined
(e.g. "runs:create", "hubs:manage_members", "users:assign_role").
"""

from app.models.user import Role

PROJECT_CREATOR_ROLES: tuple[Role, ...] = (
    Role.HUB_COORDINATOR,
    # The product term "hub leader" currently maps to RUN_LEADER.
    Role.RUN_LEADER,
    Role.HUB_SUPERVISOR,
    Role.ADMIN,
    Role.COMMS,
)

# Coarse-grained example — refine per endpoint as modules are built out.
PERMISSIONS: dict[str, set[Role]] = {
    "admin:full_access": {Role.ADMIN},
    "hubs:manage": {Role.ADMIN, Role.HUB_SUPERVISOR, Role.HUB_COORDINATOR},
    "runs:manage": {Role.ADMIN, Role.HUB_SUPERVISOR, Role.RUN_LEADER},
    "runs:track": {Role.ADMIN, Role.RUN_LEADER, Role.RUN_TRACKER},
    "comms:manage": {Role.ADMIN, Role.COMMS},
    "projects:create": set(PROJECT_CREATOR_ROLES),
}
