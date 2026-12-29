"""What each role may do. This table is the authority; the web app only mirrors it."""

from enum import StrEnum


class Role(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    MANAGER = "manager"
    MEMBER = "member"
    VIEWER = "viewer"


class Permission(StrEnum):
    WORKSPACE_UPDATE = "workspace.update"
    MEMBERS_READ = "members.read"
    MEMBERS_MANAGE = "members.manage"
    OWNERS_MANAGE = "owners.manage"
    AUDIT_READ = "audit.read"


_ADMIN = {
    Permission.WORKSPACE_UPDATE,
    Permission.MEMBERS_READ,
    Permission.MEMBERS_MANAGE,
    Permission.AUDIT_READ,
}

ROLE_PERMISSIONS: dict[Role, frozenset[Permission]] = {
    Role.OWNER: frozenset(Permission),
    Role.ADMIN: frozenset(_ADMIN),
    Role.MANAGER: frozenset({Permission.MEMBERS_READ}),
    Role.MEMBER: frozenset({Permission.MEMBERS_READ}),
    Role.VIEWER: frozenset({Permission.MEMBERS_READ}),
}
