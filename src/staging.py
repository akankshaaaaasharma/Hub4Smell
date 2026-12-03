"""Step 13: staging. We never write to the live Hub4Smell repo; we only stage records for human review."""
import csv
import re
from pathlib import Path

import requests

from .db import now

STAGED_DIR = Path("data/staged")
FILE_EXT = (".csv", ".xlsx", ".xls", ".zip", ".txt", ".tsv", ".json")
MAX_BYTES = 50 * 1024 * 1024


def try_download(url, paper_id):
    """Only downloads direct links to data files. Landing pages (OSF, Zenodo...) go to manual review."""
    if not url or not url.lower().split("?")[0].endswith(FILE_EXT):
        return None
    try:
        STAGED_DIR.mkdir(parents=True, exist_ok=True)
        name = re.sub(r"[^A-Za-z0-9._-]", "_", url.split("/")[-1].split("?")[0])
        path = STAGED_DIR / f"{paper_id}_{name}"
        size = 0
        with requests.get(url, stream=True, timeout=60) as r:
            r.raise_for_status()
            with open(path, "wb") as f:
                for chunk in r.iter_content(65536):
                    size += len(chunk)
                    if size > MAX_BYTES:
                        f.close()
                        path.unlink(missing_ok=True)
                        return None
                    f.write(chunk)
        return str(path)
    except Exception:
        return None


def stage(conn, paper_id, action, status, notes="", repository_url=None, local_path=None):
    conn.execute("INSERT INTO staged_records(paper_id,action,repository_url,local_path,status,notes,created_at)"
                 " VALUES(?,?,?,?,?,?,?)",
                 (paper_id, action, repository_url, local_path, status, notes, now()))
    conn.commit()


def export_csv(conn, path="data/staged_records.csv"):
    rows = conn.execute(
        "SELECT s.id, p.doi, p.title, s.action, s.status, s.repository_url, s.local_path, s.notes, s.created_at "
        "FROM staged_records s JOIN papers p ON p.id=s.paper_id ORDER BY s.id").fetchall()
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["id", "doi", "title", "action", "status", "repository_url", "local_path", "notes", "created_at"])
        w.writerows([tuple(r) for r in rows])
    return path, len(rows)
