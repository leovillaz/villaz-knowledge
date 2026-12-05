"""Logical FTS projections; no content or identifiers in reports."""
class SearchProjectionError(RuntimeError):
    pass


PROJECTIONS = {
    "pages_search": (
        "document_id, workspace_id, title, content",
        """SELECT p.document_id, p.workspace_id, d.title, d.content
           FROM pages p JOIN documents d ON d.id=p.document_id
           WHERE d.status='active'""",
    ),
    "message_search": (
        "conversation_id, node_id, text_content",
        """SELECT conversation_id, node_id, text_content FROM message_nodes
           WHERE role IN ('user','assistant')
             AND content_type IN ('text','multimodal_text')
             AND text_content IS NOT NULL AND trim(text_content) <> ''""",
    ),
}


def projection_report(db):
    """Caller provides one consistent read transaction or offline snapshot."""
    report = {}
    for table, (columns, expected) in PROJECTIONS.items():
        actual = f"SELECT {columns} FROM {table}"
        count = lambda sql: db.execute(f"SELECT count(*) FROM ({sql})").fetchone()[0]
        wanted, found = count(expected), count(actual)
        missing = count(f"{expected} EXCEPT {actual}")
        extra = count(f"{actual} EXCEPT {expected}")
        duplicates = found - count(f"SELECT DISTINCT {columns} FROM {table}")
        report[table] = dict(expected=wanted, actual=found, missing=missing,
                             extra=extra, duplicates=duplicates,
                             complete=(wanted == found and not (missing or extra or duplicates)))
    return report


def validate_search_projection(db):
    report = projection_report(db)
    if not all(item["complete"] for item in report.values()):
        raise SearchProjectionError("Logical FTS projection mismatch.")
    return report
