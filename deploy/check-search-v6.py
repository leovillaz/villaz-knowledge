#!/usr/bin/env python3
"""Read-only SQLite snapshot and redacted aggregate FTS report (v5 or v6)."""
import argparse
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path
from villaz_knowledge.search_integrity import projection_report

parser = argparse.ArgumentParser()
parser.add_argument("database", type=Path)
parser.add_argument("--confirm-isolated", action="store_true", required=True)
args = parser.parse_args()
path = args.database.resolve(strict=True)
protected = [Path("/mnt/DADOS/villaz-knowledge/web-prd-v5"),
             Path("/mnt/DADOS/villaz-knowledge/web-prd-v6")]
for key in ("VILLAZ_DATABASE", "VILLAZ_PRD_DATABASE", "VILLAZ_AUTH_DATABASE"):
    if os.environ.get(key):
        protected.append(Path(os.environ[key]).expanduser().resolve())
if (args.database.is_symlink() or not path.is_file() or path.stat().st_nlink != 1
        or any(path == p or path.is_relative_to(p) for p in protected)):
    raise SystemExit("Invalid source.")
with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=5)) as source:
    source.execute("PRAGMA query_only=ON")
    with closing(sqlite3.connect(":memory:")) as copy:
        source.backup(copy, pages=256)
        version = copy.execute("PRAGMA user_version").fetchone()[0]
        if version not in (5, 6):
            raise SystemExit("Expected v5 or v6.")
        report = projection_report(copy)
        counts = dict(copy.execute("SELECT d.status,count(*) FROM pages p JOIN documents d ON d.id=p.document_id GROUP BY d.status"))
        print(json.dumps({"schema": version, "pages_by_status": counts, "indexes": report},
                         ensure_ascii=False, sort_keys=True))
        if not all(item["complete"] for item in report.values()):
            raise SystemExit(3)
