import hashlib
import json
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path("data/hub4smell.db")

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs(
  id INTEGER PRIMARY KEY AUTOINCREMENT, started_at TEXT, finished_at TEXT,
  status TEXT, n_found INTEGER DEFAULT 0, n_new INTEGER DEFAULT 0, notes TEXT);

CREATE TABLE IF NOT EXISTS papers(
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  doi TEXT UNIQUE, pmid TEXT UNIQUE, pmcid TEXT UNIQUE, openalex_id TEXT,
  title TEXT, title_norm TEXT, abstract TEXT, journal TEXT, pub_date TEXT, authors TEXT,
  source_first_seen TEXT, discovered_run_id INTEGER,
  status TEXT DEFAULT 'discovered', error TEXT, created_at TEXT);

CREATE TABLE IF NOT EXISTS screenings(
  id INTEGER PRIMARY KEY AUTOINCREMENT, paper_id INTEGER, run_id INTEGER,
  is_relevant INTEGER, confidence REAL, reason TEXT, model_name TEXT, created_at TEXT);

CREATE TABLE IF NOT EXISTS extractions(
  id INTEGER PRIMARY KEY AUTOINCREMENT, paper_id INTEGER, run_id INTEGER,
  access_type TEXT, evidence_quote TEXT, evidence_section TEXT, quote_verified INTEGER,
  repository_name TEXT, repository_url TEXT, license TEXT, subject_count INTEGER,
  contact_email TEXT, how_to_get TEXT, confidence REAL, route TEXT, raw_json TEXT, created_at TEXT);

CREATE TABLE IF NOT EXISTS contacts(
  id INTEGER PRIMARY KEY AUTOINCREMENT, paper_id INTEGER, email TEXT, source TEXT, created_at TEXT);

CREATE TABLE IF NOT EXISTS emails(
  id INTEGER PRIMARY KEY AUTOINCREMENT, paper_id INTEGER, to_address TEXT,
  subject TEXT, body TEXT, status TEXT, created_at TEXT, approved_at TEXT, sent_at TEXT);

CREATE TABLE IF NOT EXISTS replies(
  id INTEGER PRIMARY KEY AUTOINCREMENT, email_id INTEGER, message_id TEXT UNIQUE,
  body TEXT, reply_type TEXT, links TEXT, summary TEXT, attachments TEXT, created_at TEXT);

CREATE TABLE IF NOT EXISTS staged_records(
  id INTEGER PRIMARY KEY AUTOINCREMENT, paper_id INTEGER, action TEXT,
  repository_url TEXT, local_path TEXT, status TEXT, notes TEXT, created_at TEXT);

CREATE TABLE IF NOT EXISTS audit_log(
  id INTEGER PRIMARY KEY AUTOINCREMENT, run_id INTEGER, paper_id INTEGER, step TEXT,
  model_name TEXT, prompt_version TEXT, input_hash TEXT, output_json TEXT, timestamp TEXT);
"""


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_conn(path=None):
    p = Path(path or DB_PATH)
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(p)
    conn.row_factory = sqlite3.Row
    return conn


def init_db(conn):
    conn.executescript(SCHEMA)
    conn.commit()


def normalize_doi(doi):
    if not doi:
        return None
    d = doi.strip().lower()
    d = re.sub(r"^https?://(dx\.)?doi\.org/", "", d)
    d = re.sub(r"^doi:\s*", "", d)
    return d or None


def norm_title(t):
    return re.sub(r"[^a-z0-9]", "", (t or "").lower())


def log_audit(conn, run_id, paper_id, step, model_name, prompt_version, input_text, output):
    h = hashlib.sha256((input_text or "").encode("utf-8")).hexdigest()[:16]
    conn.execute(
        "INSERT INTO audit_log(run_id,paper_id,step,model_name,prompt_version,input_hash,output_json,timestamp)"
        " VALUES(?,?,?,?,?,?,?,?)",
        (run_id, paper_id, step, model_name, prompt_version, h, json.dumps(output, default=str), now()))
    conn.commit()


# ---- Step 4: duplicate check lives here, at the moment of insert ----
def find_existing(conn, rec):
    for col in ("doi", "pmid", "pmcid"):
        if rec.get(col):
            row = conn.execute(f"SELECT * FROM papers WHERE {col}=?", (rec[col],)).fetchone()
            if row:
                return row
    tn = norm_title(rec.get("title"))
    if tn:
        return conn.execute("SELECT * FROM papers WHERE title_norm=?", (tn,)).fetchone()
    return None


def insert_paper(conn, rec, run_id, source, existing_repo_dois=frozenset()):
    """Returns True if this is a brand-new paper, False if we already had it."""
    rec = dict(rec)
    rec["doi"] = normalize_doi(rec.get("doi"))
    if not (rec.get("doi") or rec.get("pmid") or rec.get("pmcid") or rec.get("title")):
        return False
    existing = find_existing(conn, rec)
    if existing:
        for col in ("doi", "pmid", "pmcid", "openalex_id", "abstract"):
            if rec.get(col) and not existing[col]:
                try:
                    conn.execute(f"UPDATE papers SET {col}=? WHERE id=?", (rec[col], existing["id"]))
                except sqlite3.IntegrityError:
                    pass
        conn.commit()
        return False
    status = "already_in_repo" if rec["doi"] in existing_repo_dois else "discovered"
    conn.execute(
        "INSERT INTO papers(doi,pmid,pmcid,openalex_id,title,title_norm,abstract,journal,pub_date,authors,"
        "source_first_seen,discovered_run_id,status,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (rec["doi"], rec.get("pmid"), rec.get("pmcid"), rec.get("openalex_id"), rec.get("title"),
         norm_title(rec.get("title")), rec.get("abstract"), rec.get("journal"), rec.get("pub_date"),
         rec.get("authors"), source, run_id, status, now()))
    conn.commit()
    return True


if __name__ == "__main__":
    c = get_conn()
    init_db(c)
    print("Database ready at", DB_PATH)
