"""Lixeira reversível e expurgo de páginas no candidato DEV 6005."""

from collections import defaultdict, deque
import hashlib
import json
from uuid import uuid4

from villaz_knowledge import authorization as acl, core, knowledge
from villaz_knowledge.identity_candidate import LIFECYCLE_VERSION, candidate_database


def install_schema(db):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version == LIFECYCLE_VERSION:
        return
    if version != 6004 or not db.in_transaction:
        raise ValueError("A migração requer uma transação sobre o candidato 6004.")
    db.execute("""
        CREATE TABLE discarded_workspaces (
            workspace_id TEXT PRIMARY KEY NOT NULL REFERENCES workspaces(id),
            discarded_at TEXT NOT NULL
        )
    """)
    db.execute("""
        CREATE TABLE discarded_page_batches (
            page_id TEXT PRIMARY KEY NOT NULL REFERENCES pages(document_id),
            batch_id TEXT NOT NULL
        )
    """)
    for operation, reference in (("insert", "NEW"), ("delete", "OLD")):
        db.execute(f"""
            CREATE TRIGGER discarded_workspace_{operation}_acl
            AFTER {operation} ON discarded_workspaces
            BEGIN
                UPDATE workspaces SET acl_version=acl_version+1
                WHERE id={reference}.workspace_id;
            END
        """)
    db.execute("DROP TRIGGER document_revisions_no_delete")
    db.execute("""
        CREATE TRIGGER document_revisions_no_delete
        BEFORE DELETE ON document_revisions
        WHEN villaz_purge_target(OLD.document_id)=0 AND NOT EXISTS (
            SELECT 1 FROM documents
            WHERE id=OLD.document_id AND revision<OLD.revision
        )
        BEGIN
            SELECT RAISE(ABORT, 'Revisao protegida contra exclusao');
        END
    """)
    db.execute(f"PRAGMA user_version={LIFECYCLE_VERSION}")


def migrate_candidate(path):
    with candidate_database(path, version=(6004, LIFECYCLE_VERSION)) as db:
        db.execute("BEGIN IMMEDIATE")
        with db:
            install_schema(db)
            if db.execute("PRAGMA foreign_key_check").fetchone():
                raise ValueError("Inconsistência referencial no candidato DEV.")


def require_schema(db):
    if db.execute("PRAGMA user_version").fetchone()[0] != LIFECYCLE_VERSION:
        raise acl.ACLConflict("O ciclo de vida requer o candidato DEV 6005.")


def reject_legacy_mutation(db):
    if db.execute("PRAGMA user_version").fetchone()[0] == LIFECYCLE_VERSION:
        raise acl.ACLConflict("Use a operação de ciclo de vida com prévia.")


def discarded_workspaces(db, principal_id):
    return [
        {"id": row[0], "name": row[1], "discarded_at": row[2], "acl_version": row[3]}
        for row in db.execute("""
            SELECT w.id, w.name, x.discarded_at, w.acl_version
            FROM discarded_workspaces x JOIN workspaces w ON w.id=x.workspace_id
            WHERE w.owner_id=? ORDER BY x.discarded_at DESC, w.id
        """, (principal_id,))
    ]


def restore_access(db, principal_id, workspace_id):
    row = db.execute("""
        SELECT w.acl_version
        FROM workspaces w JOIN discarded_workspaces x ON x.workspace_id=w.id
        WHERE w.id=? AND w.owner_id=?
    """, (workspace_id, principal_id)).fetchone()
    if row is None:
        raise acl.ResourceNotFound("Workspace descartado não encontrado.")
    return acl.WorkspaceAccess(workspace_id, principal_id, acl.WorkspaceRole.OWNER, row[0])


def _workspace_counts(db, workspace_id):
    queries = {
        "active_pages": """pages p JOIN documents d ON d.id=p.document_id
                          WHERE p.workspace_id=? AND d.status='active'""",
        "trashed_pages": """pages p JOIN documents d ON d.id=p.document_id
                           WHERE p.workspace_id=? AND d.status='trashed'""",
        "revisions": """document_revisions r JOIN pages p ON p.document_id=r.document_id
                        WHERE p.workspace_id=?""",
        "projects": "projects WHERE workspace_id=?",
        "conversations": "conversations WHERE workspace_id=?",
        "tags": "tags WHERE workspace_id=?",
        "members": "workspace_memberships WHERE workspace_id=?",
        "references": "page_references WHERE workspace_id=?",
        "page_tags": "page_tags WHERE workspace_id=?",
        "page_conversations": """page_conversations c JOIN pages p ON p.document_id=c.page_id
                                  WHERE p.workspace_id=?""",
        "conversation_projects": """conversation_projects c JOIN projects p ON p.id=c.project_id
                                     WHERE p.workspace_id=?""",
    }
    return {
        name: db.execute(f"SELECT count(*) FROM {source}", (workspace_id,)).fetchone()[0]
        for name, source in queries.items()
    }


def _nodes(db, workspace_id):
    return {
        row[0]: row
        for row in db.execute("""
            SELECT p.document_id, p.parent_id, p.position, d.title, d.status,
                   d.revision, g.generation, b.batch_id
            FROM pages p JOIN documents d ON d.id=p.document_id
            JOIN document_generations g ON g.document_id=d.id
            LEFT JOIN discarded_page_batches b ON b.page_id=p.document_id
            WHERE p.workspace_id=? ORDER BY p.position, p.document_id
        """, (workspace_id,))
    }


def _branch(nodes, page_id):
    children = defaultdict(list)
    for row in nodes.values():
        children[row[1]].append(row[0])
    pending = deque(children[None] if page_id is None else [page_id])
    visited = set()
    while pending:
        item = pending.popleft()
        if item in visited:
            raise core.WorkspaceConflict("Hierarquia inválida.")
        visited.add(item)
        yield nodes[item]
        pending.extend(children[item])
    if page_id is None and len(visited) != len(nodes):
        raise core.WorkspaceConflict("Hierarquia incompleta.")


def _purge_dependencies(db, workspace_id, targets):
    queries = {
        "revisions": """SELECT r.document_id, r.revision FROM document_revisions r
                        JOIN pages p ON p.document_id=r.document_id WHERE p.workspace_id=?""",
        "references": "SELECT source_id, target_id FROM page_references WHERE workspace_id=?",
        "page_tags": "SELECT page_id, tag_id FROM page_tags WHERE workspace_id=?",
        "page_conversations": """SELECT c.page_id, c.conversation_id FROM page_conversations c
                                 JOIN pages p ON p.document_id=c.page_id WHERE p.workspace_id=?""",
    }
    found = {}
    for kind, sql in queries.items():
        found[kind] = sorted(
            row for row in db.execute(sql, (workspace_id,))
            if row[0] in targets or (kind == "references" and row[1] in targets)
        )
    return found


def plan(db, access, operation, page_id):
    workspace_id = access.workspace_id
    name, updated_at = db.execute(
        "SELECT name, updated_at FROM workspaces WHERE id=?", (workspace_id,)
    ).fetchone()
    rows, details, destination = [], {}, None
    if operation in ("workspace-trash", "workspace-restore"):
        counts = _workspace_counts(db, workspace_id)
    else:
        nodes = _nodes(db, workspace_id)
        if page_id is not None and page_id not in nodes:
            raise acl.ResourceNotFound("Página não encontrada no workspace.")
        branch = list(_branch(nodes, page_id))
        if operation == "page-trash":
            if nodes[page_id][4] != "active":
                raise acl.ResourceNotFound("Página ativa não encontrada.")
            rows = [row for row in branch if row[4] == "active"]
        elif operation == "page-restore":
            root = nodes[page_id]
            if root[4] != "trashed":
                raise acl.ResourceNotFound("Página descartada não encontrada.")
            # Somente acompanha filhos do mesmo lote sob pais que serão restaurados.
            rows, selected = [root], {page_id}
            for row in branch[1:]:
                if root[7] and row[7] == root[7] and row[4] == "trashed" and row[1] in selected:
                    rows.append(row)
                    selected.add(row[0])
            parent = nodes.get(root[1])
            destination = parent[0] if parent and parent[4] == "active" else None
            details = {"parent": parent}
        else:
            if page_id is not None and any(row[4] != "trashed" for row in branch):
                raise core.WorkspaceConflict("O expurgo exige uma subárvore descartada.")
            rows = [row for row in branch if row[4] == "trashed"]
            targets = {row[0] for row in rows}
            if any(row[1] in targets and row[0] not in targets for row in nodes.values()):
                raise core.WorkspaceConflict("Há páginas ativas abaixo da seleção.")
            details = _purge_dependencies(db, workspace_id, targets)
        counts = {"pages": len(rows)}
        if operation in ("page-purge", "trash-empty"):
            counts.update({key: len(value) for key, value in details.items()})

    fingerprint = hashlib.sha256(json.dumps(
        (operation, workspace_id, access.acl_version, name, updated_at,
         page_id, rows, counts, details),
        sort_keys=True, ensure_ascii=False, separators=(",", ":"),
    ).encode()).hexdigest()
    return {
        "workspace_name": name, "page_id": page_id, "acl_version": access.acl_version,
        "impact": counts, "fingerprint": fingerprint, "destination": destination,
    }, rows


def perform(db, access, operation, preview, rows):
    workspace_id = access.workspace_id
    page_id = preview["page_id"]
    if operation == "workspace-trash":
        db.execute("INSERT INTO discarded_workspaces VALUES (?, ?)", (workspace_id, knowledge._now()))
    elif operation == "workspace-restore":
        db.execute("DELETE FROM discarded_workspaces WHERE workspace_id=?", (workspace_id,))
    elif operation == "page-trash":
        batch_id = str(uuid4())
        for row in reversed(rows):
            knowledge.set_document_status(
                db, row[0], row[5], "trashed", expected_generation=row[6],
            )
            db.execute("INSERT INTO discarded_page_batches VALUES (?, ?)", (row[0], batch_id))
    elif operation == "page-restore":
        for row in rows:
            parent = preview["destination"] if row[0] == page_id else row[1]
            core.restore_page(
                db, row[0], row[5], parent=parent,
                expected_generation=row[6], within_transaction=True,
            )
            db.execute("DELETE FROM discarded_page_batches WHERE page_id=?", (row[0],))
    else:
        for row in reversed(rows):
            db.purge_trashed_page(workspace_id, row[0])
    acl._audit(db, access, operation.replace("-", "_").upper(), page_id or workspace_id)
