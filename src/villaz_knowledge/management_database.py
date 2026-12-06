"""Limited SQLite capabilities for administration and workspace sharing.

The service layer remains responsible for row-level authorization and RBAC.
Neither capability can read document/conversation content or write FTS data.
"""
import sqlite3
from contextlib import contextmanager

from villaz_knowledge.domain_database import _DomainConnection
from villaz_knowledge.identity_candidate import candidate_database
from villaz_knowledge.workspace_scope import COMPATIBLE_SCOPE_VERSIONS


class ManagementConnection(_DomainConnection):
    _session_lookup_enabled = False

    @contextmanager
    def _session_lookup(self):
        previous = self._session_lookup_enabled
        self._session_lookup_enabled = True
        try:
            yield
        finally:
            self._session_lookup_enabled = previous


IDENTITY = {
    "principals": {"id", "kind", "global_role", "status", "created_at", "updated_at"},
    "users": {"principal_id", "username", "display_name"},
    "credentials": {"principal_id", "credential_version", "must_change_password"},
    "sessions": {"id", "principal_id", "credential_version", "created_at", "absolute_expires",
                 "idle_expires", "last_authenticated_at", "revoked_at"},
    "audit_events": {"id", "occurred_at", "actor_id", "action", "target_id", "result",
                     "correlation_id", "workspace_id"},
}
ADMIN_READ = {**IDENTITY, "users": IDENTITY["users"] | {"email"},
              "workspaces": {"id", "owner_id"},
              "credentials": IDENTITY["credentials"] | {"changed_at"}}
SHARING_READ = {**IDENTITY,
                "workspaces": {"id", "name", "name_key", "owner_id", "acl_version", "created_at", "updated_at"},
                "workspace_memberships": {"workspace_id", "principal_id", "role", "created_at"},
                "discarded_workspaces": {"workspace_id", "discarded_at"}}
ADMIN_INSERT = {"principals", "users", "credentials", "audit_events"}
ADMIN_UPDATE = {
    "principals": {"global_role", "status", "updated_at"},
    "users": {"display_name", "email"},
    "credentials": {"password_hash", "credential_version", "must_change_password", "changed_at"},
    "sessions": {"idle_expires", "revoked_at"},
}
ACL_TRIGGERS = {"membership_acl_insert", "membership_acl_update", "membership_acl_delete", "ownership_acl_update"}
FUNCTIONS = {"count", "max", "min", "unixepoch", "typeof", "length", "trim", "coalesce", "lower", "like"}


def _authorizer(db, profile, writable):
    allow, deny = sqlite3.SQLITE_OK, sqlite3.SQLITE_DENY
    reads = ADMIN_READ if profile == "admin" else SHARING_READ

    def authorize(action, table, column, database, trigger):
        if database not in (None, "main"):
            return deny
        if action == sqlite3.SQLITE_READ:
            if table == "sessions" and column == "token_hash":
                return allow if db._session_lookup_enabled else deny
            if table == "credentials" and column == "password_hash":
                return allow if profile == "admin" and trigger == "protect_credential_version" else deny
            return allow if table in reads and (column in reads[table] or column == "") else deny
        if action == sqlite3.SQLITE_PRAGMA:
            return allow if column is None and table.lower() in {"foreign_keys", "user_version", "application_id"} else deny
        if action == sqlite3.SQLITE_FUNCTION:
            return allow if column.lower() in FUNCTIONS else deny
        if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_TRANSACTION, sqlite3.SQLITE_SAVEPOINT):
            return allow
        if not writable:
            return deny
        if profile == "admin":
            if action == sqlite3.SQLITE_INSERT:
                return allow if table in ADMIN_INSERT else deny
            if action == sqlite3.SQLITE_UPDATE:
                return allow if column in ADMIN_UPDATE.get(table, ()) else deny
            return deny
        if action == sqlite3.SQLITE_INSERT:
            return allow if table in {"workspace_memberships", "audit_events"} else deny
        if action == sqlite3.SQLITE_DELETE:
            return allow if table == "workspace_memberships" else deny
        if action == sqlite3.SQLITE_UPDATE:
            if table == "workspace_memberships" and column == "role":
                return allow
            if table == "workspaces" and (column == "owner_id" or (column == "acl_version" and trigger in ACL_TRIGGERS)):
                return allow
        return deny
    return authorize


@contextmanager
def management_database(path, *, profile, writable=True):
    if profile not in {"admin", "sharing"}:
        raise ValueError("Capacidade administrativa inválida.")
    with candidate_database(path, version=COMPATIBLE_SCOPE_VERSIONS, factory=ManagementConnection) as db:
        if not writable:
            db.execute("PRAGMA query_only=ON")
        db.set_authorizer(_authorizer(db, profile, writable))
        yield db


def admin_database(path):
    return management_database(path, profile="admin")


def sharing_database(path, *, writable=False):
    return management_database(path, profile="sharing", writable=writable)
