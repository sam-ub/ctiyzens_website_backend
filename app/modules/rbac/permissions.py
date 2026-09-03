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

RUN_CREATOR_ROLES: tuple[Role, ...] = (
    Role.RUN_LEADER,
    Role.HUB_COORDINATOR,
    Role.HUB_SUPERVISOR,
    Role.ADMIN,
)
RUN_APPROVER_ROLES: tuple[Role, ...] = (
    Role.HUB_COORDINATOR,
    Role.HUB_SUPERVISOR,
    Role.ADMIN,
)
RUN_STAFF_ROLES = RUN_APPROVER_ROLES
BRIEF_GENERATOR_ROLES: tuple[Role, ...] = (
    Role.RUN_LEADER,
    Role.HUB_COORDINATOR,
    Role.HUB_SUPERVISOR,
    Role.COMMS,
    Role.ADMIN,
)

PERMISSIONS: dict[str, set[Role]] = {
    "admin:full_access": {Role.ADMIN},
    "hubs:manage": {Role.ADMIN, Role.HUB_SUPERVISOR, Role.HUB_COORDINATOR},
    "runs:create": set(RUN_CREATOR_ROLES),
    "runs:edit": set(RUN_CREATOR_ROLES),
    "runs:approve": set(RUN_APPROVER_ROLES),
    "runs:manage_participants": set(RUN_STAFF_ROLES),
    "runs:join": set(Role),
    "runs:track": {Role.ADMIN, Role.RUN_LEADER, Role.RUN_TRACKER},
    "comms:manage": {Role.ADMIN, Role.COMMS},
    "users:search": {Role.ADMIN, Role.HUB_SUPERVISOR, Role.HUB_COORDINATOR},
    "projects:create": set(PROJECT_CREATOR_ROLES),
    "runs:generate_brief": set(BRIEF_GENERATOR_ROLES),
}
