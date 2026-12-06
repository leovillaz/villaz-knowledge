"""Pesquisa e importação isoladas por workspace."""

import json

from uuid import uuid4

from villaz_knowledge import (
    authorization as acl,
    chatgpt_importer as importer,
    queries,
)


MAX_IMPORT_RECORDS = 100
MAX_IMPORT_NODES = 10_000


def _records(cursor):
    names = [
        column[0] for column in cursor.description
    ]

    return [
        dict(zip(names, row))
        for row in cursor.fetchall()
    ]


def _pagination(limit, offset):
    if (
        type(limit) is not int
        or not 1 <= limit <= 100
        or type(offset) is not int
        or not 0 <= offset <= 2**63 - 1
    ):
        raise ValueError("Paginação inválida.")


def _query(query):
    if not isinstance(query, str):
        raise ValueError("Consulta inválida.")

    query = query.strip()

    if not 1 <= len(query) <= 500:
        raise ValueError("Consulta inválida.")

    return query


def search_pages(
    db, token, workspace_id,
    query, *, limit=50, offset=0,
):
    """Pesquisa apenas páginas ativas do workspace."""

    acl.require_access(
        db, token, workspace_id,
        acl.Action.SEARCH,
    )

    _pagination(limit, offset)
    query = _query(query)

    source = """
        FROM pages_search
        JOIN documents d
          ON d.id=pages_search.document_id
        JOIN pages p
          ON p.document_id=d.id
        WHERE pages_search MATCH ?
          AND p.workspace_id=?
          AND pages_search.workspace_id=p.workspace_id
          AND d.status='active'
    """

    values = (query, workspace_id)

    total = queries._message_matches(
        db, "SELECT count(*) " + source,
        values,
    ).fetchone()[0]

    items = _records(
        queries._message_matches(
            db,
            """
            SELECT d.id, d.title,
                   snippet(
                       pages_search,
                       3, '', '', '…', 24
                   ) AS excerpt
            """
            + source
            + """
                ORDER BY d.id
                LIMIT ? OFFSET ?
            """,
            (*values, limit, offset),
        )
    )

    return {
        "total": total,
        "items": items,
    }


def search_messages(
    db, token, workspace_id,
    query, *, limit=50, offset=0,
):
    """Pesquisa mensagens de conversas autorizadas."""

    acl.require_access(
        db, token, workspace_id,
        acl.Action.SEARCH,
    )

    _pagination(limit, offset)
    query = _query(query)

    source = """
        FROM message_search s
        JOIN conversations c
          ON c.id=s.conversation_id
        JOIN message_nodes n
          ON n.conversation_id=s.conversation_id
         AND n.node_id=s.node_id
        WHERE message_search MATCH ?
          AND c.workspace_id=?
          AND n.role IN ('user', 'assistant')
          AND n.content_type IN (
              'text', 'multimodal_text'
          )
    """

    values = (query, workspace_id)

    total = queries._message_matches(
        db, "SELECT count(*) " + source,
        values,
    ).fetchone()[0]

    items = _records(
        queries._message_matches(
            db,
            """
            SELECT c.id, c.title, s.node_id,
                   snippet(
                       message_search,
                       2, '', '', '…', 24
                   ) AS excerpt
            """
            + source
            + """
                ORDER BY c.id, s.node_id
                LIMIT ? OFFSET ?
            """,
            (*values, limit, offset),
        )
    )

    return {
        "total": total,
        "items": items,
    }


def conversation_catalog(
    db, token, workspace_id,
    *,
    query="",
    mode="title",
    offset=0,
    limit=50,
    exclude_page=None,
    exclude_project=None,
):
    acl.require_access(
        db, token, workspace_id,
        acl.Action.READ,
    )

    _pagination(limit, offset)

    if (
        not isinstance(query, str)
        or len(query) > 500
        or mode not in ("title", "content")
    ):
        raise ValueError("Consulta inválida.")

    query = query.strip()

    clauses = ["c.workspace_id=?"]
    parameters = [workspace_id]

    if query and mode == "title":
        db.create_function(
            "title_key", 1,
            queries._title_key,
            deterministic=True,
        )

        clauses.append(
            "instr(title_key(c.title), ?) > 0"
        )

        parameters.append(
            queries._title_key(query)
        )

    elif query:
        clauses.append("""
            EXISTS (
                SELECT 1
                FROM message_search
                WHERE conversation_id=c.id
                  AND message_search MATCH ?
            )
        """)

        parameters.append(query)

    if exclude_page is not None:
        exists = db.execute("""
            SELECT 1
            FROM pages p
            JOIN documents d
              ON d.id=p.document_id
            WHERE p.document_id=?
              AND p.workspace_id=?
              AND d.status='active'
        """, (
            exclude_page, workspace_id,
        )).fetchone()

        if not exists:
            raise acl.ResourceNotFound(
                "Página não encontrada."
            )

        clauses.append("""
            NOT EXISTS (
                SELECT 1
                FROM page_conversations pc
                WHERE pc.page_id=?
                  AND pc.conversation_id=c.id
            )
        """)

        parameters.append(exclude_page)

    if exclude_project is not None:
        exists = db.execute("""
            SELECT 1 FROM projects
            WHERE id=? AND workspace_id=?
        """, (
            exclude_project, workspace_id,
        )).fetchone()

        if not exists:
            raise acl.ResourceNotFound(
                "Projeto não encontrado."
            )

        clauses.append("""
            NOT EXISTS (
                SELECT 1
                FROM conversation_projects cp
                WHERE cp.project_id=?
                  AND cp.conversation_id=c.id
            )
        """)

        parameters.append(exclude_project)

    source = (
        " FROM conversations c WHERE "
        + " AND ".join(clauses)
    )

    total = queries._message_matches(
        db,
        "SELECT count(*)" + source,
        parameters,
    ).fetchone()[0]

    items = _records(
        queries._message_matches(
            db,
            """
            SELECT c.id, c.title,
                   c.created_at, c.updated_at
            """
            + source
            + """
                ORDER BY c.updated_at DESC, c.id
                LIMIT ? OFFSET ?
            """,
            (*parameters, limit, offset),
        )
    )

    return {
        "total": total,
        "items": items,
    }


def parse_import_payload(payload):
    """JSON estrito, sem aceitar chaves duplicadas."""

    try:
        records = json.loads(
            payload.decode("utf-8"),
            parse_constant=importer._invalid_constant,
            parse_float=importer._finite_float,
            object_pairs_hook=importer._unique_object,
        )

    except (
        ValueError,
        UnicodeError,
        RecursionError,
    ) as exc:
        raise ValueError(
            "Arquivo JSON inválido."
        ) from exc

    if (
        not isinstance(records, list)
        or not 1 <= len(records) <= MAX_IMPORT_RECORDS
    ):
        raise ValueError(
            "Quantidade de conversas inválida."
        )

    return records


def _canonical(value):
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        allow_nan=False,
        separators=(",", ":"),
    )


def import_chatgpt(
    db, token, workspace_id, records,
):
    """Importação atômica, sem sobrescrever conversas.

    A transação de escrita pertence ao chamador.
    """

    access = acl.require_access(
        db, token, workspace_id,
        acl.Action.IMPORT_CONVERSATIONS,
    )

    if (
        not isinstance(records, list)
        or not 1 <= len(records) <= MAX_IMPORT_RECORDS
    ):
        raise ValueError("Lote inválido.")

    prepared = []
    total_nodes = 0

    # Validar todo o lote antes de gravar.
    for raw in records:
        conversation, nodes = importer._project(raw)

        external_id = conversation["id"]

        if (
            not external_id.strip()
            or len(external_id) > 512
        ):
            raise ValueError(
                "Identificador externo inválido."
            )

        total_nodes += len(nodes)

        if total_nodes > MAX_IMPORT_NODES:
            raise ValueError(
                "Limite de nós excedido."
            )

        prepared.append((
            conversation,
            nodes,
            _canonical(raw),
        ))

    report = {
        "imported": 0,
        "skipped": 0,
        "conflicts": 0,
    }

    for conversation, nodes, canonical in prepared:

        existing = db.execute("""
            SELECT raw_json
            FROM conversations
            WHERE workspace_id=?
              AND source='chatgpt'
              AND external_id=?
        """, (
            workspace_id,
            conversation["id"],
        )).fetchone()

        if existing is not None:
            try:
                same = (
                    _canonical(
                        json.loads(existing[0])
                    ) == canonical
                )
            except (
                ValueError,
                TypeError,
                RecursionError,
            ):
                same = False

            key = (
                "skipped"
                if same
                else "conflicts"
            )

            report[key] += 1
            continue

        identifier = str(uuid4())

        db.execute("""
            INSERT INTO conversations (
                id,
                title,
                created_at,
                updated_at,
                current_node_id,
                raw_json,
                workspace_id,
                source,
                external_id
            )
            VALUES (
                ?, ?, ?, ?, ?, ?,
                ?, 'chatgpt', ?
            )
        """, (
            identifier,
            conversation["title"],
            conversation["created_at"],
            conversation["updated_at"],
            conversation["current_node_id"],
            canonical,
            workspace_id,
            conversation["id"],
        ))

        db.executemany("""
            INSERT INTO message_nodes (
                conversation_id,
                node_id,
                parent_node_id,
                child_order,
                role,
                content_type,
                text_content
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
        """, (
            (
                identifier,
                node["node_id"],
                node["parent_node_id"],
                node["child_order"],
                node["role"],
                node["content_type"],
                node["text_content"],
            )
            for node in nodes
        ))

        report["imported"] += 1

        acl._audit(
            db, access,
            "CONVERSATION_IMPORTED",
            identifier,
        )

    return report
