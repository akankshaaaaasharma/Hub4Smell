import csv
from .db import get_conn

conn = get_conn()
rows = conn.execute("SELECT id, doi, pmid, pmcid, title, journal, pub_date, source_first_seen, status FROM papers").fetchall()
with open("data/discovered_papers.csv", "w", newline="", encoding="utf-8") as f:
    w = csv.writer(f)
    w.writerow(["id", "doi", "pmid", "pmcid", "title", "journal", "pub_date", "source", "status"])
    w.writerows([tuple(r) for r in rows])
print(f"Wrote {len(rows)} papers to data/discovered_papers.csv")
