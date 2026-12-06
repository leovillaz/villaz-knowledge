"""Conexão SQLite protegida para operações do Knowledge Core."""

import sqlite3
from contextlib import contextmanager
from pathlib import Path

from villaz_knowledge.database import SCHEMA_VERSION


class _DomainCursor(sqlite3.Cursor):
    def executescript(self, sql):
        raise ValueError('Scripts SQL não são permitidos na conexão de domínio.')

    def execute(self, sql, parameters=()):
        db = self.connection
        release = sql.lstrip().upper().startswith('RELEASE ')
        db._fts_internal = release and db._fts_pending
        try:
            return super().execute(sql, parameters)
        finally:
            db._fts_internal = False
            if release and not db.in_transaction:
                db._fts_pending = False

    def executemany(self, sql, parameters):
        db = self.connection
        db._fts_internal = False
        try:
            return super().executemany(sql, parameters)
        finally:
            db._fts_internal = False


class _DomainConnection(sqlite3.Connection):
    _fts_internal = False
    _fts_pending = False
    _fts_maintenance = False

    @contextmanager
    def _rebuild_fts(self):
        self._fts_maintenance = True
        try:
            yield
        finally:
            self._fts_maintenance = False

    def cursor(self, factory=_DomainCursor):
        if factory is not _DomainCursor:
            raise ValueError('Cursor personalizado não permitido.')
        return super().cursor(factory)

    def execute(self, sql, parameters=()):
        return self.cursor().execute(sql, parameters)

    def executemany(self, sql, parameters):
        return self.cursor().executemany(sql, parameters)

    def executescript(self, sql):
        raise ValueError('Scripts SQL não são permitidos na conexão de domínio.')

    def commit(self):
        self._fts_internal = self._fts_pending
        try:
            return super().commit()
        finally:
            self._fts_internal = False
            if not self.in_transaction:
                self._fts_pending = False


def open_domain_database(path):
    """Abre somente banco existente compatível e limita tabelas graváveis."""
    target = Path(path).expanduser().resolve(strict=True)
    if not target.is_file():
        raise ValueError("Banco inválido")
    db = sqlite3.connect(target.as_uri() + "?mode=rw", uri=True,
                         factory=_DomainConnection, cached_statements=0)
    try:
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if version != SCHEMA_VERSION:
            raise ValueError("Versão incompatível")
        db.execute("PRAGMA foreign_keys=ON")
        allowed = {"projects", "documents", "document_revisions", "conversation_projects", "pages",
                   "workspaces", "tags", "page_tags", "page_references", "page_conversations"}
        fts_tables = {"pages_search_content", "pages_search_docsize", "pages_search_data", "pages_search_idx"}
        fts_triggers = {"pages_search_page_insert", "pages_search_page_delete",
                        "pages_search_page_update", "pages_search_document_update"}
        schema_changes = {
            sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH, sqlite3.SQLITE_ALTER_TABLE,
            sqlite3.SQLITE_CREATE_INDEX, sqlite3.SQLITE_CREATE_TABLE, sqlite3.SQLITE_CREATE_TRIGGER,
            sqlite3.SQLITE_CREATE_VIEW, sqlite3.SQLITE_CREATE_VTABLE,
            sqlite3.SQLITE_CREATE_TEMP_INDEX, sqlite3.SQLITE_CREATE_TEMP_TABLE,
            sqlite3.SQLITE_CREATE_TEMP_TRIGGER, sqlite3.SQLITE_CREATE_TEMP_VIEW,
            sqlite3.SQLITE_DROP_INDEX, sqlite3.SQLITE_DROP_TABLE, sqlite3.SQLITE_DROP_TRIGGER,
            sqlite3.SQLITE_DROP_VIEW, sqlite3.SQLITE_DROP_VTABLE,
            sqlite3.SQLITE_DROP_TEMP_INDEX, sqlite3.SQLITE_DROP_TEMP_TABLE,
            sqlite3.SQLITE_DROP_TEMP_TRIGGER, sqlite3.SQLITE_DROP_TEMP_VIEW,
            sqlite3.SQLITE_ANALYZE, sqlite3.SQLITE_REINDEX,
        }

        def authorizer(action, arg1, arg2, database, trigger):
            if action == sqlite3.SQLITE_PRAGMA:
                ok = arg2 is None and arg1.lower() in {"foreign_keys", "data_version", "user_version"}
                # O SQLite continua exigindo todas as chaves no commit e reinicia
                # este pragma ao encerrar a transação. Desativá-lo segue proibido.
                defer_until_commit = arg1.lower() == "defer_foreign_keys" and arg2 == "ON" and db.in_transaction
                return sqlite3.SQLITE_OK if ok or defer_until_commit else sqlite3.SQLITE_DENY
            if action in (sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE):
                if arg1 == "document_generations":
                    authorized = (
                        action == sqlite3.SQLITE_INSERT
                        and trigger == "document_generation_insert"
                    ) or (
                        action == sqlite3.SQLITE_UPDATE
                        and trigger == "document_generation_update"
                        and arg2 == "generation"
                    )
                    return sqlite3.SQLITE_OK if authorized else sqlite3.SQLITE_DENY

                if (
                    version >= 5
                    and arg1 == "document_revisions"
                    and action == sqlite3.SQLITE_DELETE
                ):
                    return (
                        sqlite3.SQLITE_OK
                        if trigger == "document_revision_truncate"
                        else sqlite3.SQLITE_DENY
                    )

                if arg1 == 'pages_search' and (trigger in fts_triggers or db._fts_maintenance):
                    db._fts_internal = db._fts_pending = True
                    return sqlite3.SQLITE_OK
                if arg1 in fts_tables:
                    return sqlite3.SQLITE_OK if db._fts_internal or db._fts_maintenance else sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK if arg1 in allowed else sqlite3.SQLITE_DENY
            if action in schema_changes:
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        db.set_authorizer(authorizer)
        return db
    except Exception:
        db.close()
        raise
