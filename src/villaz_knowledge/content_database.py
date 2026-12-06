"""Conexão de conhecimento protegida — CP03-D2.

Defesa em profundidade por capacidades SQL.
Não substitui autorização de recursos pelo RBAC.
"""

import sqlite3

from contextlib import contextmanager

from villaz_knowledge.domain_database import (
    _DomainConnection,
    _DomainCursor,
)

from villaz_knowledge.identity_candidate import (
    candidate_database,
)

from villaz_knowledge.workspace_scope import (
    COMPATIBLE_SCOPE_VERSIONS,
)


class ContentCursor(_DomainCursor):
    """Finaliza atualizações legítimas do FTS5."""

    def execute(self, sql, parameters=()):
        try:
            result = super().execute(
                sql, parameters
            )
        except BaseException:
            self.connection._fts_flush_required = False
            raise

        self.connection._flush_fts()

        return result

    def executemany(self, sql, parameters):
        try:
            result = super().executemany(
                sql, parameters
            )
        except BaseException:
            self.connection._fts_flush_required = False
            raise

        self.connection._flush_fts()

        return result


class ContentConnection(_DomainConnection):

    _session_lookup_enabled = False
    _fts_flush_required = False
    _purge_target = None

    def purge_trashed_page(self, workspace_id, page_id):
        if not self.in_transaction or self._purge_target is not None:
            raise RuntimeError("Expurgo requer uma transação de conteúdo.")
        if not self.execute("""
            SELECT 1 FROM pages p JOIN documents d ON d.id=p.document_id
            WHERE p.workspace_id=? AND p.document_id=? AND d.status='trashed'
        """, (workspace_id, page_id)).fetchone():
            raise LookupError("Página descartada não encontrada.")

        self._purge_target = page_id
        try:
            self.execute("DELETE FROM discarded_page_batches WHERE page_id=?", (page_id,))
            self.execute("DELETE FROM page_tags WHERE page_id=?", (page_id,))
            self.execute("DELETE FROM page_conversations WHERE page_id=?", (page_id,))
            self.execute("""
                DELETE FROM page_references
                WHERE workspace_id=? AND (source_id=? OR target_id=?)
            """, (workspace_id, page_id, page_id))
            self.execute("DELETE FROM pages WHERE document_id=?", (page_id,))
            self.execute("DELETE FROM document_revisions WHERE document_id=?", (page_id,))
            self.execute("DELETE FROM document_generations WHERE document_id=?", (page_id,))
            self.execute("DELETE FROM documents WHERE id=?", (page_id,))
        finally:
            self._purge_target = None

    def cursor(self, factory=ContentCursor):
        if factory is not ContentCursor:
            raise ValueError(
                "Cursor personalizado não permitido."
            )

        return sqlite3.Connection.cursor(
            self, factory
        )

    def _flush_fts(self):
        """Sincroniza o índice em um limite controlado.

        A capacidade interna não é concedida ao SQL
        recebido pelo cursor. Ela permanece ativa
        somente durante o savepoint fixo abaixo.
        """

        if not self._fts_flush_required:
            return

        self._fts_flush_required = False

        if not self.in_transaction:
            return

        previous = self._fts_internal

        cursor = sqlite3.Connection.cursor(
            self, sqlite3.Cursor
        )

        try:
            self._fts_internal = True

            cursor.execute(
                "SAVEPOINT villaz_fts_flush"
            )

            cursor.execute(
                "RELEASE SAVEPOINT villaz_fts_flush"
            )

        finally:
            self._fts_internal = previous
            cursor.close()

    @contextmanager
    def _session_lookup(self):
        previous = self._session_lookup_enabled
        self._session_lookup_enabled = True

        try:
            yield
        finally:
            self._session_lookup_enabled = previous


CONTENT_TABLES = frozenset({
    "workspaces",
    "projects",
    "documents",
    "document_revisions",
    "document_generations",
    "pages",
    "tags",
    "page_tags",
    "page_references",
    "page_conversations",
    "conversations",
    "conversation_projects",
    "message_nodes",
    "workspace_memberships",
    "discarded_workspaces",
    "discarded_page_batches",
})


IDENTITY_COLUMNS = {
    "principals": {
        "id",
        "kind",
        "status",
        "global_role",
    },
    "users": {
        "principal_id",
    },
    "credentials": {
        "principal_id",
        "credential_version",
        "must_change_password",
    },
    "sessions": {
        "id",
        "principal_id",
        "credential_version",
        "absolute_expires",
        "idle_expires",
        "last_authenticated_at",
        "revoked_at",
    },
}


INSERT_TABLES = CONTENT_TABLES - {
    "document_generations",
    "workspace_memberships",
}


UPDATE_COLUMNS = {
    "workspaces": {
        "name",
        "name_key",
        "updated_at",
    },
    "projects": {
        "name",
        "description",
        "status",
        "updated_at",
    },
    "documents": {
        "title",
        "content",
        "project_id",
        "status",
        "updated_at",
        "revision",
    },
    "pages": {
        "workspace_id",
        "parent_id",
        "position",
        "updated_at",
    },
    "page_references": {
        "workspace_id",
    },
    "sessions": {
        "idle_expires",
    },
}


DELETE_TABLES = {
    "workspaces",
    "page_tags",
    "page_references",
    "page_conversations",
    "conversation_projects",
    "discarded_workspaces",
    "discarded_page_batches",
}


FTS_TABLES = {
    "pages_search",
    "message_search",
}

FTS_SHADOWS = {
    f"{table}_{suffix}"
    for table in FTS_TABLES
    for suffix in (
        "content",
        "docsize",
        "data",
        "idx",
        "config",
    )
}

FTS_TRIGGERS = {
    "pages_search_page_insert",
    "pages_search_page_delete",
    "pages_search_page_update",
    "pages_search_document_update",
    "message_nodes_ai",
    "message_nodes_au",
    "message_nodes_ad",
}

GENERATION_TRIGGERS = {
    "document_generation_update",
    "scope_page_location_generation",
}

BLOCKED_FUNCTIONS = {
    "load_extension",
    "readfile",
    "writefile",
    "eval",
    "fts3_tokenizer",
}


def _authorizer(db, *, writable):
    allow = sqlite3.SQLITE_OK
    deny = sqlite3.SQLITE_DENY

    def authorize(
        action,
        arg1,
        arg2,
        database,
        trigger,
    ):
        if database not in (None, "main"):
            return deny

        if action == sqlite3.SQLITE_READ:
            if arg1 == "sessions" and arg2 == "token_hash":
                return (
                    allow
                    if db._session_lookup_enabled
                    else deny
                )

            if arg1 in IDENTITY_COLUMNS:
                return (
                    allow
                    if arg2 in IDENTITY_COLUMNS[arg1]
                    else deny
                )

            if (
                arg1 in CONTENT_TABLES
                or arg1 in FTS_TABLES
                or arg1 in FTS_SHADOWS
                or arg1 in {
                    "sqlite_master",
                    "sqlite_schema",
                }
            ):
                return allow

            return deny

        if action == sqlite3.SQLITE_PRAGMA:
            read_only = (
                arg2 is None
                and arg1.lower() in {
                    "user_version",
                    "application_id",
                    "foreign_keys",
                    "data_version",
                }
            )

            deferred = (
                writable
                and arg1.lower() == "defer_foreign_keys"
                and arg2 == "ON"
                and db.in_transaction
            )

            return (
                allow if read_only or deferred else deny
            )

        if action == sqlite3.SQLITE_FUNCTION:
            return (
                deny
                if (arg2 or "").lower()
                in BLOCKED_FUNCTIONS
                else allow
            )

        if action in {
            sqlite3.SQLITE_SELECT,
            sqlite3.SQLITE_TRANSACTION,
            sqlite3.SQLITE_SAVEPOINT,
            sqlite3.SQLITE_RECURSIVE,
        }:
            return allow

        if action not in {
            sqlite3.SQLITE_INSERT,
            sqlite3.SQLITE_UPDATE,
            sqlite3.SQLITE_DELETE,
        }:
            # DDL, ATTACH, DETACH e demais operações
            # não previstas são negadas por padrão.
            return deny

        if not writable:
            return deny

        if arg1 in FTS_TABLES:
            if trigger in FTS_TRIGGERS:
                db._fts_internal = True
                db._fts_pending = True
                db._fts_flush_required = True
                return allow

            return deny

        if arg1 in FTS_SHADOWS:
            return (
                allow
                if db._fts_internal
                else deny
            )

        if arg1 == "document_generations":
            if action == sqlite3.SQLITE_DELETE and db._purge_target is not None:
                return allow
            valid_insert = (
                action == sqlite3.SQLITE_INSERT
                and trigger == "document_generation_insert"
            )

            valid_update = (
                action == sqlite3.SQLITE_UPDATE
                and arg2 == "generation"
                and trigger in GENERATION_TRIGGERS
            )

            return (
                allow
                if valid_insert or valid_update
                else deny
            )

        if arg1 == "document_revisions":
            if action == sqlite3.SQLITE_DELETE:
                return (
                    allow
                    if trigger == "document_revision_truncate" or db._purge_target is not None
                    else deny
                )

            return (
                allow
                if action == sqlite3.SQLITE_INSERT
                else deny
            )

        if arg1 == "audit_events":
            return (
                allow
                if action == sqlite3.SQLITE_INSERT
                else deny
            )

        if action == sqlite3.SQLITE_INSERT:
            return (
                allow if arg1 in INSERT_TABLES else deny
            )

        if action == sqlite3.SQLITE_UPDATE:
            if arg1 == "workspaces" and arg2 == "acl_version":
                return allow if trigger in {
                    "discarded_workspace_insert_acl", "discarded_workspace_delete_acl",
                } else deny
            if arg1 == "sessions":
                return (
                    allow
                    if (
                        arg2 == "idle_expires"
                        and db._session_lookup_enabled
                    )
                    else deny
                )

            return (
                allow
                if arg2 in UPDATE_COLUMNS.get(arg1, ())
                else deny
            )

        if action == sqlite3.SQLITE_DELETE:
            if arg1 in {"pages", "documents"}:
                return allow if db._purge_target is not None else deny
            return (
                allow if arg1 in DELETE_TABLES else deny
            )

        return deny

    return authorize


@contextmanager
def content_database(path, *, writable=False):
    """Abre o candidato com uma capacidade de conhecimento."""

    with candidate_database(
        path,
        version=COMPATIBLE_SCOPE_VERSIONS,
        factory=ContentConnection,
    ) as db:

        # Inicializa os módulos FTS conhecidos antes de
        # instalar o autorizador de execução.
        for table in FTS_TABLES:
            db.execute(
                f"SELECT rowid FROM {table} LIMIT 0"
            ).fetchall()

        if not writable:
            db.execute("PRAGMA query_only=ON")

        db.set_authorizer(
            _authorizer(db, writable=writable)
        )

        yield db
