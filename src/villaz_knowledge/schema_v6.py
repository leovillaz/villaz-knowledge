"""Promocao offline do candidato 6005 para schema v6.

Nao realiza abertura, migracao ou publicacao automatica.
"""

from villaz_knowledge import schema_versions as sv
from villaz_knowledge.schema_integrity import (
    validate_integrity,
    validate_relations,
)
from villaz_knowledge.workspace_scope import validate_scope


DDL = {
    "projects": """
        CREATE TABLE projects_v6_new (
            id TEXT PRIMARY KEY NOT NULL,
            name TEXT NOT NULL
                CHECK(length(trim(name)) > 0),
            description TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            status TEXT NOT NULL
                CHECK(status IN ('active', 'archived')),
            workspace_id TEXT NOT NULL
                REFERENCES workspaces(id)
                ON DELETE RESTRICT,
            UNIQUE(workspace_id, id)
        )
    """,

    "conversations": """
        CREATE TABLE conversations_v6_new (
            id TEXT PRIMARY KEY NOT NULL,
            title TEXT NOT NULL DEFAULT '',
            created_at REAL,
            updated_at REAL,
            current_node_id TEXT,
            raw_json TEXT,
            workspace_id TEXT NOT NULL
                REFERENCES workspaces(id)
                ON DELETE RESTRICT,
            source TEXT NOT NULL
                CHECK(length(trim(source)) > 0),
            external_id TEXT NOT NULL
                CHECK(length(trim(external_id)) > 0),
            UNIQUE(workspace_id, id)
        )
    """,
    "page_conversations": """
        CREATE TABLE page_conversations_v6_new (
            page_id TEXT NOT NULL,
            conversation_id TEXT NOT NULL,
            created_at TEXT NOT NULL,
            workspace_id TEXT NOT NULL,
            PRIMARY KEY(page_id, conversation_id),
            FOREIGN KEY(workspace_id, page_id)
                REFERENCES pages(workspace_id, document_id) ON DELETE RESTRICT,
            FOREIGN KEY(workspace_id, conversation_id)
                REFERENCES conversations(workspace_id, id) ON DELETE RESTRICT
        )
    """,
    "conversation_projects": """
        CREATE TABLE conversation_projects_v6_new (
            project_id TEXT NOT NULL,
            conversation_id TEXT NOT NULL,
            created_at TEXT NOT NULL,
            workspace_id TEXT NOT NULL,
            PRIMARY KEY(project_id, conversation_id),
            FOREIGN KEY(workspace_id, project_id)
                REFERENCES projects(workspace_id, id) ON DELETE CASCADE,
            FOREIGN KEY(workspace_id, conversation_id)
                REFERENCES conversations(workspace_id, id) ON DELETE CASCADE
        )
    """,
}


COLUMNS = {
    "projects": (
        "id", "name", "description",
        "created_at", "updated_at", "status",
        "workspace_id",
    ),

    "conversations": (
        "id", "title", "created_at", "updated_at",
        "current_node_id", "raw_json",
        "workspace_id", "source", "external_id",
    ),
    "page_conversations": ("page_id", "conversation_id", "created_at"),
    "conversation_projects": ("project_id", "conversation_id", "created_at"),
}


def quote(identifier):
    return '"' + identifier.replace('"', '""') + '"'


def _rebuild(db, table):

    columns = COLUMNS[table]

    actual = tuple(
        row[1] for row in db.execute(
            f"PRAGMA table_info({quote(table)})"
        )
    )

    if actual != columns:
        raise RuntimeError(
            f"Estrutura inesperada: {table}"
        )

    indexes = db.execute("""
        SELECT sql
        FROM sqlite_master
        WHERE type='index'
          AND tbl_name=?
          AND sql IS NOT NULL
        ORDER BY name
    """, (table,)).fetchall()

    new_table = table + "_v6_new"

    db.execute(DDL[table])

    fields = ", ".join(
        quote(column) for column in columns
    )

    if table in {"page_conversations", "conversation_projects"}:
        db.execute(
            f"INSERT INTO {quote(new_table)} ({fields}, workspace_id) "
            f"SELECT {fields}, (SELECT workspace_id FROM conversations "
            f"WHERE id={quote(table)}.conversation_id) FROM {quote(table)}"
        )
    else:
        db.execute(
            f"INSERT INTO {quote(new_table)} ({fields}) "
            f"SELECT {fields} FROM {quote(table)}"
        )

    old_count = db.execute(
        f"SELECT count(*) FROM {quote(table)}"
    ).fetchone()[0]

    new_count = db.execute(
        f"SELECT count(*) FROM {quote(new_table)}"
    ).fetchone()[0]

    if old_count != new_count:
        raise RuntimeError(
            f"Contagem divergente: {table}"
        )

    for source, destination in (
        (table, new_table),
        (new_table, table),
    ):
        mismatch = db.execute(
            f"SELECT {fields} FROM {quote(source)} "
            f"EXCEPT "
            f"SELECT {fields} FROM {quote(destination)} "
            f"LIMIT 1"
        ).fetchone()

        if mismatch is not None:
            raise RuntimeError(
                f"Dados divergentes: {table}"
            )

    db.execute(
        f"DROP TABLE {quote(table)}"
    )

    db.execute(
        f"ALTER TABLE {quote(new_table)} "
        f"RENAME TO {quote(table)}"
    )

    for statement, in indexes:
        db.execute(statement)


def promote_candidate(db):
    """Promove uma copia offline, com rollback transacional.

    O chamador deve fornecer exclusivamente uma copia
    isolada e descartavel, nunca um banco operacional.
    """

    if db.in_transaction:
        raise RuntimeError(
            "Transacao externa nao permitida."
        )

    identity = sv.read_identity(db)

    expected = sv.SchemaIdentity(
        sv.LIFECYCLE_CANDIDATE_VERSION,
        sv.CANDIDATE_APPLICATION_ID,
    )

    if identity != expected:
        raise RuntimeError(
            "Candidato 6005 obrigatorio."
        )

    validate_integrity(db)

    # A reconstrucao SQLite exige FKs desligadas
    # antes da abertura da transacao.
    db.execute("PRAGMA foreign_keys=OFF")

    try:
        db.execute("BEGIN IMMEDIATE")

        triggers = db.execute("""
            SELECT name, sql
            FROM sqlite_master
            WHERE type='trigger'
              AND sql IS NOT NULL
            ORDER BY name
        """).fetchall()

        # Evita referencias temporariamente invalidas
        # durante a substituicao das duas tabelas.
        for name, _ in triggers:
            db.execute(
                f"DROP TRIGGER {quote(name)}"
            )

        for table in DDL:
            _rebuild(db, table)

        for _, statement in triggers:
            db.execute(statement)

        current_triggers = db.execute("""
            SELECT name, sql
            FROM sqlite_master
            WHERE type='trigger'
              AND sql IS NOT NULL
            ORDER BY name
        """).fetchall()

        if current_triggers != triggers:
            raise RuntimeError(
                "Triggers divergentes."
            )

        if db.execute(
            "PRAGMA foreign_key_check"
        ).fetchone():
            raise RuntimeError(
                "Integridade referencial invalida."
            )

        if db.execute(
            "PRAGMA integrity_check"
        ).fetchall() != [("ok",)]:
            raise RuntimeError(
                "Integridade SQLite invalida."
            )

        db.execute(
            f"PRAGMA application_id="
            f"{sv.FINAL_APPLICATION_ID}"
        )

        db.execute(
            f"PRAGMA user_version="
            f"{sv.FINAL_VERSION}"
        )

        sv.require_final(db)

        # Verifica as invariantes antes do commit.
        validate_scope(db)
        validate_relations(db)

        db.commit()

    except BaseException:
        db.rollback()
        raise

    finally:
        db.execute("PRAGMA foreign_keys=ON")

    # Valida novamente com FKs habilitadas.
    return validate_integrity(
        db, final_only=True
    )
