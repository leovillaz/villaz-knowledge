"""Validacao estrutural para migracao, backup e restore."""

from villaz_knowledge import schema_versions as sv
from villaz_knowledge.workspace_scope import validate_scope


class SchemaIntegrityError(RuntimeError):
    """Banco inconsistente ou estruturalmente incompatível."""


CHECKS = {

    "missing_active_administrator": """
        SELECT 1
        WHERE NOT EXISTS (
            SELECT 1
            FROM principals p
            JOIN users u ON u.principal_id=p.id
            JOIN credentials c ON c.principal_id=p.id
            WHERE p.global_role='administrator'
              AND p.status='active'
              AND p.kind='human'
        )
    """,

    "principal_without_identity": """
        SELECT 1
        FROM principals p
        LEFT JOIN users u ON u.principal_id=p.id
        LEFT JOIN credentials c ON c.principal_id=p.id
        WHERE u.principal_id IS NULL
           OR c.principal_id IS NULL
    """,

    "invalid_workspace_membership": """
        SELECT 1
        FROM workspace_memberships m
        JOIN workspaces w ON w.id=m.workspace_id
        WHERE m.principal_id=w.owner_id
           OR m.role NOT IN ('editor', 'viewer')
    """,

    "document_without_generation": """
        SELECT 1
        FROM documents d
        LEFT JOIN document_generations g
          ON g.document_id=d.id
        WHERE g.document_id IS NULL
           OR typeof(g.generation)<>'integer'
           OR g.generation<1
    """,

    "invalid_revision_sequence": """
        SELECT 1
        FROM documents d
        LEFT JOIN document_revisions r
          ON r.document_id=d.id
        GROUP BY d.id, d.revision
        HAVING count(r.revision)<>d.revision
           OR count(r.revision)=0
           OR min(r.revision)<>1
           OR max(r.revision)<>d.revision
    """,

    "current_revision_mismatch": """
        SELECT 1
        FROM documents d
        LEFT JOIN document_revisions r
          ON r.document_id=d.id
         AND r.revision=d.revision
        WHERE r.document_id IS NULL
           OR r.title IS NOT d.title
           OR r.content IS NOT d.content
           OR r.project_id IS NOT d.project_id
    """,

    "cross_workspace_parent": """
        SELECT 1
        FROM pages p
        JOIN pages parent
          ON parent.document_id=p.parent_id
        WHERE p.workspace_id IS NOT parent.workspace_id
    """,

    "cross_workspace_tag": """
        SELECT 1
        FROM page_tags pt
        JOIN pages p ON p.document_id=pt.page_id
        JOIN tags t ON t.id=pt.tag_id
        WHERE p.workspace_id IS NOT t.workspace_id
    """,

    "cross_workspace_reference": """
        SELECT 1
        FROM page_references r
        JOIN pages source ON source.document_id=r.source_id
        JOIN pages target ON target.document_id=r.target_id
        WHERE source.workspace_id IS NOT target.workspace_id
           OR r.workspace_id IS NOT source.workspace_id
    """,

    "invalid_discarded_page_batch": """
        SELECT 1
        FROM discarded_page_batches b
        JOIN documents d ON d.id=b.page_id
        WHERE d.status<>'trashed'
           OR length(trim(b.batch_id))=0
    """,

    "discarded_batch_crosses_workspaces": """
        SELECT 1
        FROM discarded_page_batches b
        JOIN pages p ON p.document_id=b.page_id
        GROUP BY b.batch_id
        HAVING count(DISTINCT p.workspace_id)>1
    """,
}


def validate_final_constraints(db):
    """Confirma que o v6 contém as FKs compostas, além das guardas."""
    for table, left, parent, key in (
        ("page_conversations", "page_id", "pages", "document_id"),
        ("conversation_projects", "project_id", "projects", "id"),
    ):
        cols = {r[1]: r[3] for r in db.execute(f"PRAGMA table_info({table})")}
        if cols.get("workspace_id") != 1:
            raise SchemaIntegrityError("missing_final_scope_column:" + table)
        groups = {}
        for row in db.execute(f"PRAGMA foreign_key_list({table})"):
            groups.setdefault(row[0], set()).add((row[2], row[3], row[4]))
        expected = (
            {(parent, "workspace_id", "workspace_id"), (parent, left, key)},
            {("conversations", "workspace_id", "workspace_id"),
             ("conversations", "conversation_id", "id")},
        )
        if any(group not in groups.values() for group in expected):
            raise SchemaIntegrityError("missing_final_composite_fk:" + table)


def validate_relations(db):
    """Verifica invariantes sem incluir dados privados no erro."""

    if sv.read_identity(db).version == sv.FINAL_VERSION:
        validate_final_constraints(db)

    for name, query in CHECKS.items():
        if db.execute(query).fetchone() is not None:
            raise SchemaIntegrityError(name)


def validate_integrity(db, *, final_only=False):
    """Valida um snapshot consistente e nao modifica registros."""

    identity = sv.read_identity(db)

    if final_only:
        sv.require_final(db)

    if not sv.supports_lifecycle(identity):
        raise SchemaIntegrityError(
            "Schema sem suporte ao ciclo de vida."
        )

    if not db.execute(
        "PRAGMA foreign_keys"
    ).fetchone()[0]:
        raise SchemaIntegrityError(
            "foreign_keys_disabled"
        )

    result = db.execute(
        "PRAGMA integrity_check"
    ).fetchall()

    if [tuple(row) for row in result] != [("ok",)]:
        raise SchemaIntegrityError(
            "sqlite_integrity_check_failed"
        )

    if db.execute(
        "PRAGMA foreign_key_check"
    ).fetchone() is not None:
        raise SchemaIntegrityError(
            "foreign_key_check_failed"
        )

    validate_scope(db)
    validate_relations(db)

    return identity
