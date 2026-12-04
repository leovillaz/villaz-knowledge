"""Isolamento estrutural do Knowledge Core.

Candidato CP03-B. Ainda não exposto pela API.
"""

from collections import defaultdict
from uuid import uuid4

from villaz_knowledge import auth_sessions as auth
from villaz_knowledge import authorization as acl
from villaz_knowledge import core, knowledge
from villaz_knowledge.identity_candidate import (
    CANDIDATE_APPLICATION_ID,
    LIFECYCLE_VERSION,
)


SCOPE_CANDIDATE_VERSION = 6004
COMPATIBLE_SCOPE_VERSIONS = (SCOPE_CANDIDATE_VERSION, LIFECYCLE_VERSION)


class ScopeConflict(ValueError):
    """Relacionamento incompatível com o isolamento."""


def _mapping(db, fallback_workspace_id):
    """Mapeia componentes conectados do acervo legado."""

    graph = defaultdict(set)
    seeds = defaultdict(set)

    def connect(left, right):
        graph[left].add(right)
        graph[right].add(left)

    for table in ("projects", "conversations"):
        for identifier, in db.execute(
            f"SELECT id FROM {table}"
        ):
            graph[(table, identifier)]

    for project, workspace in db.execute("""
        SELECT d.project_id, p.workspace_id
        FROM documents d
        JOIN pages p ON p.document_id=d.id
        WHERE d.project_id IS NOT NULL

        UNION

        SELECT r.project_id, p.workspace_id
        FROM document_revisions r
        JOIN pages p ON p.document_id=r.document_id
        WHERE r.project_id IS NOT NULL
    """):
        seeds[("projects", project)].add(workspace)

    for conversation, workspace in db.execute("""
        SELECT pc.conversation_id, p.workspace_id
        FROM page_conversations pc
        JOIN pages p ON p.document_id=pc.page_id
    """):
        seeds[("conversations", conversation)].add(
            workspace
        )

    for project, conversation in db.execute("""
        SELECT project_id, conversation_id
        FROM conversation_projects
    """):
        connect(
            ("projects", project),
            ("conversations", conversation),
        )

    result = {
        "projects": {},
        "conversations": {},
    }

    visited = set()

    for initial in graph:
        if initial in visited:
            continue

        component = set()
        workspaces = set()
        pending = [initial]

        while pending:
            node = pending.pop()

            if node in component:
                continue

            component.add(node)
            workspaces.update(seeds[node])
            pending.extend(graph[node] - component)

        if len(workspaces) > 1:
            identifiers = sorted(
                f"{table}:{identifier}"
                for table, identifier in component
            )

            raise ScopeConflict(
                "Componente vinculado a múltiplos "
                "workspaces: " + ", ".join(identifiers)
            )

        destination = (
            next(iter(workspaces))
            if workspaces
            else fallback_workspace_id
        )

        for table, identifier in component:
            result[table][identifier] = destination

        visited.update(component)

    return result


def _rebuild_workspaces(db):
    """Substitui unicidade global por unicidade por Owner.

    Exclusivo da migração offline do candidato.
    """

    triggers = db.execute("""
        SELECT name, sql
        FROM sqlite_master
        WHERE type='trigger'
          AND lower(sql) LIKE '%workspaces%'
    """).fetchall()

    for name, _ in triggers:
        quoted = '"' + name.replace('"', '""') + '"'
        db.execute(f"DROP TRIGGER {quoted}")

    db.execute("""
        CREATE TABLE workspaces_rebuild (
            id TEXT PRIMARY KEY NOT NULL,

            name TEXT NOT NULL
                CHECK(length(trim(name)) > 0),

            name_key TEXT NOT NULL
                CHECK(length(name_key) > 0),

            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,

            owner_id TEXT NOT NULL
                REFERENCES users(principal_id)
                ON DELETE RESTRICT,

            acl_version INTEGER NOT NULL DEFAULT 1
                CHECK(
                    typeof(acl_version)='integer'
                    AND acl_version>=1
                ),

            UNIQUE(owner_id, name_key)
        )
    """)

    db.execute("""
        INSERT INTO workspaces_rebuild (
            id, name, name_key,
            created_at, updated_at,
            owner_id, acl_version
        )
        SELECT id, name, name_key,
               created_at, updated_at,
               owner_id, acl_version
        FROM workspaces
    """)

    db.execute("DROP TABLE workspaces")

    db.execute("""
        ALTER TABLE workspaces_rebuild
        RENAME TO workspaces
    """)

    db.execute("""
        CREATE INDEX workspaces_by_owner
        ON workspaces(owner_id)
    """)

    for _, statement in triggers:
        db.execute(statement)


def _install_scope_guards(db):
    """Instala invariantes de escopo nos relacionamentos."""

    for table in ("projects", "conversations"):
        db.execute(f"""
            CREATE TRIGGER scope_{table}_insert
            BEFORE INSERT ON {table}
            WHEN NOT EXISTS (
                SELECT 1 FROM workspaces
                WHERE id=NEW.workspace_id
            )
            BEGIN
                SELECT RAISE(
                    ABORT, 'WORKSPACE_REQUIRED'
                );
            END
        """)

        db.execute(f"""
            CREATE TRIGGER scope_{table}_immutable
            BEFORE UPDATE OF workspace_id, id
            ON {table}
            WHEN NEW.workspace_id IS NOT OLD.workspace_id
              OR NEW.id IS NOT OLD.id
            BEGIN
                SELECT RAISE(
                    ABORT, 'RESOURCE_SCOPE_IMMUTABLE'
                );
            END
        """)

    db.execute("""
        CREATE TRIGGER conversation_source_required
        BEFORE INSERT ON conversations
        WHEN NEW.source IS NULL
          OR length(trim(NEW.source))=0
          OR NEW.external_id IS NULL
          OR length(trim(NEW.external_id))=0
        BEGIN
            SELECT RAISE(
                ABORT, 'CONVERSATION_SOURCE_REQUIRED'
            );
        END
    """)

    db.execute("""
        CREATE TRIGGER conversation_source_immutable
        BEFORE UPDATE OF source, external_id
        ON conversations
        WHEN NEW.source IS NOT OLD.source
          OR NEW.external_id IS NOT OLD.external_id
        BEGIN
            SELECT RAISE(
                ABORT, 'CONVERSATION_SOURCE_IMMUTABLE'
            );
        END
    """)

    # Valida tanto inclusão quanto alteração de vínculos.
    relations = {
        "page_conversations": """
            SELECT 1
            FROM pages p
            JOIN conversations c
              ON c.workspace_id=p.workspace_id
            WHERE p.document_id=NEW.page_id
              AND c.id=NEW.conversation_id
        """,
        "conversation_projects": """
            SELECT 1
            FROM projects p
            JOIN conversations c
              ON c.workspace_id=p.workspace_id
            WHERE p.id=NEW.project_id
              AND c.id=NEW.conversation_id
        """,
    }

    for table, query in relations.items():
        for operation in ("INSERT", "UPDATE"):
            db.execute(f"""
                CREATE TRIGGER
                    scope_{table}_{operation.lower()}
                BEFORE {operation} ON {table}
                WHEN NOT EXISTS ({query})
                BEGIN
                    SELECT RAISE(
                        ABORT, 'CROSS_WORKSPACE_LINK'
                    );
                END
            """)

    # Documento já associado a uma página:
    # seu projeto precisa pertencer ao mesmo workspace.
    db.execute("""
        CREATE TRIGGER scope_document_project
        BEFORE UPDATE OF project_id ON documents
        WHEN NEW.project_id IS NOT NULL
          AND EXISTS (
              SELECT 1 FROM pages
              WHERE document_id=NEW.id
          )
          AND NOT EXISTS (
              SELECT 1
              FROM pages p
              JOIN projects pr
                ON pr.workspace_id=p.workspace_id
              WHERE p.document_id=NEW.id
                AND pr.id=NEW.project_id
          )
        BEGIN
            SELECT RAISE(
                ABORT, 'CROSS_WORKSPACE_PROJECT'
            );
        END
    """)

    db.execute("""
        CREATE TRIGGER scope_revision_project
        BEFORE INSERT ON document_revisions
        WHEN NEW.project_id IS NOT NULL
          AND EXISTS (
              SELECT 1 FROM pages
              WHERE document_id=NEW.document_id
          )
          AND NOT EXISTS (
              SELECT 1
              FROM pages p
              JOIN projects pr
                ON pr.workspace_id=p.workspace_id
              WHERE p.document_id=NEW.document_id
                AND pr.id=NEW.project_id
          )
        BEGIN
            SELECT RAISE(
                ABORT, 'CROSS_WORKSPACE_REVISION'
            );
        END
    """)

    # Valida vínculos atuais e históricos quando a página
    # é criada ou transferida para outro workspace.
    for operation in (
        "INSERT",
        "UPDATE OF workspace_id",
    ):
        suffix = (
            "insert"
            if operation == "INSERT"
            else "update"
        )

        db.execute(f"""
            CREATE TRIGGER scope_page_{suffix}
            BEFORE {operation} ON pages
            WHEN EXISTS (
                SELECT 1
                FROM documents d
                JOIN projects pr ON pr.id=d.project_id
                WHERE d.id=NEW.document_id
                  AND pr.workspace_id
                      IS NOT NEW.workspace_id
            )
            OR EXISTS (
                SELECT 1
                FROM document_revisions r
                JOIN projects pr ON pr.id=r.project_id
                WHERE r.document_id=NEW.document_id
                  AND pr.workspace_id
                      IS NOT NEW.workspace_id
            )
            OR EXISTS (
                SELECT 1
                FROM page_conversations pc
                JOIN conversations c
                  ON c.id=pc.conversation_id
                WHERE pc.page_id=NEW.document_id
                  AND c.workspace_id
                      IS NOT NEW.workspace_id
            )
            BEGIN
                SELECT RAISE(
                    ABORT, 'CROSS_WORKSPACE_PAGE'
                );
            END
        """)


def validate_scope(db):
    """Verifica invariantes, inclusive registros órfãos."""

    checks = {
        "workspace_without_owner": """
            SELECT 1
            FROM workspaces w
            LEFT JOIN principals p ON p.id=w.owner_id
            WHERE p.id IS NULL
               OR p.status<>'active'
               OR p.kind<>'human'
        """,
        "project_without_workspace": """
            SELECT 1
            FROM projects p
            LEFT JOIN workspaces w ON w.id=p.workspace_id
            WHERE w.id IS NULL
        """,
        "conversation_without_workspace": """
            SELECT 1
            FROM conversations c
            LEFT JOIN workspaces w ON w.id=c.workspace_id
            WHERE w.id IS NULL
               OR c.source IS NULL
               OR length(trim(c.source))=0
               OR c.external_id IS NULL
               OR length(trim(c.external_id))=0
        """,
        "document_without_page": """
            SELECT 1
            FROM documents d
            LEFT JOIN pages p ON p.document_id=d.id
            WHERE p.document_id IS NULL
        """,
        "cross_workspace_document_project": """
            SELECT 1
            FROM documents d
            JOIN pages p ON p.document_id=d.id
            JOIN projects pr ON pr.id=d.project_id
            WHERE p.workspace_id IS NOT pr.workspace_id
        """,
        "cross_workspace_revision_project": """
            SELECT 1
            FROM document_revisions r
            JOIN pages p ON p.document_id=r.document_id
            JOIN projects pr ON pr.id=r.project_id
            WHERE p.workspace_id IS NOT pr.workspace_id
        """,
        "cross_workspace_page_conversation": """
            SELECT 1
            FROM page_conversations pc
            JOIN pages p ON p.document_id=pc.page_id
            JOIN conversations c ON c.id=pc.conversation_id
            WHERE p.workspace_id IS NOT c.workspace_id
        """,
        "cross_workspace_conversation_project": """
            SELECT 1
            FROM conversation_projects cp
            JOIN projects p ON p.id=cp.project_id
            JOIN conversations c ON c.id=cp.conversation_id
            WHERE p.workspace_id IS NOT c.workspace_id
        """,
    }

    for name, query in checks.items():
        if db.execute(query).fetchone():
            raise ScopeConflict(name)

    if db.execute(
        "PRAGMA foreign_key_check"
    ).fetchone():
        raise ScopeConflict(
            "Violação de integridade referencial."
        )


def install_workspace_scope(
    db, *, legacy_owner_id,
    fallback_workspace_id,
):
    """Migra exclusivamente um candidato offline 6003.

    Não deve receber bancos de produção.
    """

    if db.in_transaction:
        raise RuntimeError(
            "Encerre a transação antes da migração."
        )

    if db.execute(
        "PRAGMA user_version"
    ).fetchone()[0] != acl.ACL_CANDIDATE_VERSION:
        raise RuntimeError(
            "Versão incompatível com CP03-B."
        )

    if db.execute(
        "PRAGMA application_id"
    ).fetchone()[0] != CANDIDATE_APPLICATION_ID:
        raise RuntimeError(
            "Banco candidato obrigatório."
        )

    if not db.execute(
        "PRAGMA foreign_keys"
    ).fetchone()[0]:
        raise RuntimeError(
            "Foreign keys devem estar habilitadas."
        )

    # SQLite exige essa configuração fora da transação
    # para a reconstrução da tabela workspaces.
    db.execute("PRAGMA foreign_keys=OFF")

    try:
        db.execute("BEGIN IMMEDIATE")

        if db.execute(
            "PRAGMA foreign_key_check"
        ).fetchone():
            raise ScopeConflict(
                "Origem contém vínculos inválidos."
            )

        if not acl._active_human(db, legacy_owner_id):
            raise ScopeConflict(
                "Proprietário inválido."
            )

        if db.execute("""
            SELECT 1 FROM workspaces
            WHERE owner_id IS NOT ?
        """, (legacy_owner_id,)).fetchone():
            raise ScopeConflict(
                "Mapeamento legado exige um único Owner."
            )

        if db.execute("""
            SELECT 1 FROM workspace_memberships LIMIT 1
        """).fetchone():
            raise ScopeConflict(
                "Candidato legado não pode estar compartilhado."
            )

        if not db.execute("""
            SELECT 1 FROM workspaces
            WHERE id=? AND owner_id=?
        """, (
            fallback_workspace_id,
            legacy_owner_id,
        )).fetchone():
            raise ScopeConflict(
                "Workspace de destino inválido."
            )

        mapping = _mapping(
            db, fallback_workspace_id
        )

        _rebuild_workspaces(db)

        for table in (
            "projects",
            "conversations",
        ):
            db.execute(f"""
                ALTER TABLE {table}
                ADD COLUMN workspace_id TEXT
                REFERENCES workspaces(id)
                ON DELETE RESTRICT
            """)

            db.executemany(f"""
                UPDATE {table}
                SET workspace_id=?
                WHERE id=?
            """, (
                (workspace, identifier)
                for identifier, workspace
                in mapping[table].items()
            ))

            db.execute(f"""
                CREATE INDEX {table}_by_workspace
                ON {table}(workspace_id, id)
            """)

        db.execute("""
            ALTER TABLE conversations
            ADD COLUMN source TEXT
        """)

        db.execute("""
            ALTER TABLE conversations
            ADD COLUMN external_id TEXT
        """)

        db.execute("""
            UPDATE conversations
            SET source='chatgpt', external_id=id
        """)

        db.execute("""
            CREATE UNIQUE INDEX conversations_external_scope
            ON conversations(
                workspace_id, source, external_id
            )
        """)

        _install_scope_guards(db)

        db.execute('''
            CREATE TRIGGER scope_page_location_generation
            AFTER UPDATE OF workspace_id, parent_id, position
            ON pages
            WHEN NEW.workspace_id IS NOT OLD.workspace_id
              OR NEW.parent_id IS NOT OLD.parent_id
              OR NEW.position IS NOT OLD.position
            BEGIN
                UPDATE document_generations
                SET generation=generation+1
                WHERE document_id=NEW.document_id;
            END
        ''')

        validate_scope(db)

        if db.execute(
            "PRAGMA integrity_check"
        ).fetchall() != [("ok",)]:
            raise ScopeConflict(
                "Falha no integrity_check."
            )

        db.execute(
            f"PRAGMA user_version={SCOPE_CANDIDATE_VERSION}"
        )

        db.commit()

        return {
            table: len(resources)
            for table, resources in mapping.items()
        }

    except BaseException:
        db.rollback()
        raise

    finally:
        db.execute("PRAGMA foreign_keys=ON")

        if not db.execute(
            "PRAGMA foreign_keys"
        ).fetchone()[0]:
            raise RuntimeError(
                "Falha ao restaurar foreign keys."
            )


def _require_scope_schema(db):
    if (
        db.execute(
            "PRAGMA user_version"
        ).fetchone()[0] not in COMPATIBLE_SCOPE_VERSIONS
        or db.execute(
            "PRAGMA application_id"
        ).fetchone()[0] != CANDIDATE_APPLICATION_ID
    ):
        raise RuntimeError(
            "Schema de isolamento incompatível."
        )


def create_workspace(db, token, name):
    """Cria workspace privado para a identidade autenticada."""

    _require_scope_schema(db)
    name = core._workspace_name(name)

    with auth._transaction(db):
        context = auth.require_session(
            db, token, renew=True
        )

        identifier = str(uuid4())
        now = knowledge._now()

        db.execute("""
            INSERT INTO workspaces (
                id, name, name_key,
                created_at, updated_at,
                owner_id, acl_version
            )
            VALUES (?, ?, ?, ?, ?, ?, 1)
        """, (
            identifier,
            name,
            name.casefold(),
            now,
            now,
            context.principal_id,
        ))

        access = acl.require_access(
            db, token, identifier, acl.Action.READ
        )

        acl._audit(
            db, access,
            "WORKSPACE_CREATED",
            identifier,
        )

        return identifier


def create_project(
    db, token, workspace_id,
    name, description=None,
):
    _require_scope_schema(db)
    knowledge._required(name, "Nome")

    if (
        description is not None
        and not isinstance(description, str)
    ):
        raise ValueError("Descrição inválida.")

    with auth._transaction(db):
        auth.require_session(
            db, token, renew=True
        )

        access = acl.require_access(
            db, token, workspace_id,
            acl.Action.MANAGE_PROJECTS,
        )

        identifier = str(uuid4())
        now = knowledge._now()

        db.execute("""
            INSERT INTO projects (
                id, name, description,
                created_at, updated_at,
                status, workspace_id
            )
            VALUES (?, ?, ?, ?, ?, 'active', ?)
        """, (
            identifier, name, description,
            now, now, workspace_id,
        ))

        acl._audit(
            db, access, "PROJECT_CREATED", identifier
        )

        return knowledge.get_project(db, identifier)


def create_page(
    db, token, workspace_id,
    title, content="",
    *, parent=None, project_id=None,
):
    """Cria diretamente no workspace autorizado."""

    _require_scope_schema(db)
    knowledge._required(title, "Título")

    if not isinstance(content, str):
        raise ValueError("Conteúdo inválido.")

    with auth._transaction(db):
        auth.require_session(
            db, token, renew=True
        )

        access = acl.require_access(
            db, token, workspace_id,
            acl.Action.CREATE_PAGE,
        )

        if parent is not None:
            if not db.execute("""
                SELECT 1 FROM pages p
                JOIN documents d ON d.id=p.document_id
                WHERE p.document_id=?
                  AND p.workspace_id=?
                  AND d.status='active'
            """, (parent, workspace_id)).fetchone():
                raise acl.ResourceNotFound(
                    "Página pai não encontrada."
                )

        if project_id is not None:
            project = db.execute("""
                SELECT status
                FROM projects
                WHERE id=? AND workspace_id=?
            """, (
                project_id, workspace_id,
            )).fetchone()

            if project is None:
                raise acl.ResourceNotFound(
                    "Projeto não encontrado."
                )

            if project[0] != "active":
                raise ValueError("Projeto arquivado.")

        identifier = str(uuid4())
        now = knowledge._now()

        db.execute("""
            INSERT INTO documents (
                id, title, content, project_id,
                created_at, updated_at,
                status, revision
            )
            VALUES (?, ?, ?, ?, ?, ?, 'active', 1)
        """, (
            identifier, title, content,
            project_id, now, now,
        ))

        db.execute("""
            INSERT INTO document_revisions
            VALUES (?, 1, ?, ?, ?, 'active', ?)
        """, (
            identifier, title, content,
            project_id, now,
        ))

        position = db.execute("""
            SELECT COALESCE(MAX(position)+1, 0)
            FROM pages
            WHERE workspace_id=?
              AND parent_id IS ?
        """, (workspace_id, parent)).fetchone()[0]

        db.execute("""
            INSERT INTO pages (
                document_id, workspace_id,
                parent_id, position,
                created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?)
        """, (
            identifier, workspace_id,
            parent, position, now, now,
        ))

        acl._audit(
            db, access, "PAGE_CREATED", identifier
        )

        return core.get_page(db, identifier)
