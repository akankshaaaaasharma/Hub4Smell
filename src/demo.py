"""Client demo: runs the data steps one at a time and prints the counts.
Run in this order:
  python -m src.demo fresh
  python -m src.demo discover
  python -m src.demo gold
  python -m src.demo rerun
  python -m src.demo report
Everything printed is also saved to data/demo_report.txt
"""
import argparse
import csv
import os
import shutil
from datetime import datetime
from pathlib import Path

from .config import load_config
from .db import DB_PATH, find_existing, get_conn, init_db, insert_paper, normalize_doi, now
from .discovery import (FORMATS, clean, date_window, families, http_get, load_repo_dois, render,
                        search_europepmc, search_openalex, search_pubmed)

REPORT = Path("data/demo_report.txt")
GOLD = Path("gold/gold.csv")


def say(text=""):
    print(text)
    REPORT.parent.mkdir(parents=True, exist_ok=True)
    with open(REPORT, "a", encoding="utf-8") as f:
        f.write(text + "\n")


def table(headers, rows):
    rows = [[str(x) for x in r] for r in rows]
    widths = [max(len(c) for c in col) for col in zip(headers, *rows)] if rows else [len(h) for h in headers]
    fmt = lambda r: "  ".join(str(x).ljust(w) for x, w in zip(r, widths))
    say(fmt(headers))
    say(fmt(["-" * w for w in widths]))
    for r in rows:
        say(fmt(r))


def truthy(v):
    return str(v).strip().lower() in ("1", "true", "yes", "y")


# ---------------- STEP 1 ----------------
def cmd_fresh(args):
    stamp = f"{datetime.now():%Y%m%d_%H%M%S}"
    old = "No old database found"
    if DB_PATH.exists():
        backup = DB_PATH.with_name(f"backup_{stamp}.db")
        shutil.move(str(DB_PATH), str(backup))
        old = f"Old database saved as {backup}"
    for folder in ("text", "staged"):  # cached files are keyed by paper id, so they must go too
        p = Path("data") / folder
        if p.exists():
            shutil.move(str(p), str(Path("data") / f"backup_{stamp}_{folder}"))
    REPORT.unlink(missing_ok=True)
    cfg = load_config()
    conn = get_conn()
    init_db(conn)
    k = cfg["keywords"]
    tables = [r[0] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    say("STEP 1: FRESH START")
    say(old)
    say(f"Empty database created with {len(tables)} tables: {', '.join(tables)}")
    say(f"Client test names loaded:        {len(k['test_names'])}")
    say(f"Olfaction / population / access terms: {len(k['olfaction_terms'])} / {len(k['population_terms'])} / {len(k['access_terms'])}")
    say(f"Sources enabled:                 {', '.join(s for s, on in cfg['sources'].items() if on)}")
    say(f"Search window starts:            {cfg['date_window']['start_if_first_run']}")
    say(f"Sending mode:                    {cfg['sending_mode']}  (nothing is emailed without approval)")
    say(f"Test-recipient safety override:  {'ON' if cfg['sending'].get('test_recipient') else 'off'}")
    say("Next: python -m src.demo discover")


# ---------------- STEPS 2-3 and 4 ----------------
def fetch(source, query, start, end, cap, cfg):
    if source == "europepmc":
        return search_europepmc(query, start, end, cap)
    if source == "pubmed":
        return search_pubmed(query, start, end, cap)
    return search_openalex(query, start, end, cap, cfg.get("openalex_mailto", ""))


def run_counted(conn, cfg, title):
    start, end = date_window(conn, cfg)
    cap = cfg["thresholds"]["max_results_per_source_per_run"]
    repo = load_repo_dois(cfg)
    run_id = conn.execute("INSERT INTO runs(started_at,status) VALUES(?,?)", (now(), "running")).lastrowid
    conn.commit()
    say(title)
    prev = conn.execute("SELECT 1 FROM runs WHERE status='success' LIMIT 1").fetchone()
    note = (f"last successful run minus {cfg['date_window']['overlap_days']} days overlap, so only recent papers are searched"
            if prev else "first run: starts at the date set in config.yaml")
    say(f"Search window: {start} to {end}  ({note})")
    rows, failures = [], []
    tot = {"found": 0, "new": 0, "dup_run": 0, "dup_old": 0}
    for source, enabled in cfg["sources"].items():
        if not enabled:
            continue
        for fam, groups in families(cfg).items():
            query = render(groups, FORMATS[source])
            try:
                recs = fetch(source, query, start, end, cap, cfg)
            except Exception as e:
                failures.append(f"{source}/{fam}: {str(e)[:80]}")
                rows.append([f"{source}: {fam}", "FAILED", "-", "-", "-"])
                continue
            new = dup_run = dup_old = 0
            for rec in recs:
                rec = dict(rec)
                rec["doi"] = normalize_doi(rec.get("doi"))
                existing = find_existing(conn, rec)
                if existing is not None:
                    if existing["discovered_run_id"] == run_id:
                        dup_run += 1
                    else:
                        dup_old += 1
                    insert_paper(conn, rec, run_id, source, repo)  # fills in missing ids, adds no row
                elif insert_paper(conn, rec, run_id, source, repo):
                    new += 1
            rows.append([f"{source}: {fam}", len(recs), new, dup_run, dup_old])
            tot["found"] += len(recs)
            tot["new"] += new
            tot["dup_run"] += dup_run
            tot["dup_old"] += dup_old
    table(["search", "results found", "NEW papers", "dup: found by another search", "dup: already stored earlier"], rows)
    total = conn.execute("SELECT COUNT(*) FROM papers").fetchone()[0]
    in_repo = conn.execute("SELECT COUNT(*) FROM papers WHERE status='already_in_repo'").fetchone()[0]
    say("")
    say(f"Results returned by all searches:            {tot['found']}")
    say(f"  New unique papers added:                   {tot['new']}")
    say(f"  Duplicates (same paper found by another search): {tot['dup_run']}")
    say(f"  Duplicates (paper already stored earlier): {tot['dup_old']}")
    say(f"Papers skipped as already in Hub4Smell:      {in_repo}")
    say(f"TOTAL unique papers in database now:         {total}")
    if failures:
        say(f"Searches that failed (recorded, not skipped silently): {len(failures)}")
        for f in failures:
            say("   " + f)
    status = "success" if not failures else "partial"
    conn.execute("UPDATE runs SET finished_at=?, status=?, n_found=?, n_new=?, notes=? WHERE id=?",
                 (now(), status, tot["found"], tot["new"], "; ".join(failures), run_id))
    conn.commit()
    say(f"Run {run_id} recorded as: {status}")
    return tot


def cmd_discover(args):
    cfg = load_config()
    conn = get_conn()
    init_db(conn)
    say("")
    run_counted(conn, cfg, "STEPS 2-4: DISCOVERY AND DUPLICATE CHECK (run 1)")
    say("Next: python -m src.demo gold")


# ---------------- gold set ----------------
def read_gold():
    if not GOLD.exists():
        raise SystemExit("gold/gold.csv not found")
    with open(GOLD, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def fetch_by_doi(doi):
    data = http_get("https://www.ebi.ac.uk/europepmc/webservices/rest/search",
                    {"query": f'DOI:"{doi}"', "format": "json", "resultType": "core", "pageSize": 1}).json()
    res = data.get("resultList", {}).get("result", [])
    if not res:
        return None
    x = res[0]
    return {"doi": x.get("doi") or doi, "pmid": x.get("pmid"), "pmcid": x.get("pmcid"),
            "title": clean(x.get("title")), "abstract": clean(x.get("abstractText")),
            "journal": x.get("journalTitle"), "pub_date": x.get("firstPublicationDate"),
            "authors": x.get("authorString")}


def cmd_gold(args):
    cfg = load_config()
    conn = get_conn()
    init_db(conn)
    gold = read_gold()
    start_year = int(cfg["date_window"]["start_if_first_run"][:4])
    # "found" means found by the automatic searches, not papers we added from the gold file ourselves
    found_dois = {normalize_doi(r[0]) for r in conn.execute(
        "SELECT doi FROM papers WHERE doi IS NOT NULL AND source_first_seen NOT IN ('gold_set','gold20')")}
    in_db = {normalize_doi(r[0]): r[1] for r in conn.execute("SELECT doi, pub_date FROM papers WHERE doi IS NOT NULL")}
    status = {}
    added = 0
    for g in gold:
        d = normalize_doi(g.get("doi"))
        if not d:
            continue
        if d in found_dois:
            status[d] = "found"
            continue
        pub = in_db.get(d)
        if d not in in_db:
            try:
                rec = fetch_by_doi(d)
            except Exception:
                rec = None
            if rec is None or not insert_paper(conn, rec, 0, "gold_set"):
                status[d] = "unfetched"
                continue
            pub = rec.get("pub_date")
            added += 1
        year = int(pub[:4]) if pub and pub[:4].isdigit() else None
        status[d] = "unknown" if year is None else ("before" if year < start_year else "inside")

    def summarize(label, dois):
        count = lambda *keys: sum(status.get(d) in keys for d in dois)
        f, gaps, before = count("found"), count("inside"), count("before")
        unk = count("unknown", "unfetched")
        say(f"{label}: {len(dois)} papers")
        say(f"   found by the automatic searches:                    {f}")
        say(f"   published before {start_year}, outside the search window:  {before}")
        say(f"   missed even though inside the search window:        {gaps}")
        if unk:
            say(f"   could not be classified (no date or lookup failed): {unk}")
        if f + gaps:
            say(f"   Recall for papers inside the search window:         {f} of {f + gaps} = {f / (f + gaps):.0%}")

    say("")
    say("STEP 5: HAND-LABELED GOLD SET AND DISCOVERY RECALL")
    all_dois = [normalize_doi(g["doi"]) for g in gold if normalize_doi(g.get("doi"))]
    summarize("All gold papers", all_dois)
    labeled = [normalize_doi(g["doi"]) for g in gold if truthy(g.get("is_relevant")) and normalize_doi(g.get("doi"))]
    if labeled:
        say("")
        summarize("Gold papers labeled relevant", labeled)
    else:
        say("Papers labeled relevant: none yet (fill in is_relevant in gold/gold.csv)")
    titles = {normalize_doi(g["doi"]): g.get("title", "") for g in gold if g.get("doi")}
    gaps = [d for d in all_dois if status.get(d) == "inside"]
    if gaps:
        say("")
        say("Papers the searches should have found but did not (check why):")
        for d in gaps[:15]:
            say(f"   {d}  {titles.get(d, '')[:70]}")
    say("")
    say(f"Missed papers added to the database from the gold set this time: {added}")
    say(f"TOTAL unique papers in database now: {conn.execute('SELECT COUNT(*) FROM papers').fetchone()[0]}")
    say("Next: python -m src.demo rerun")


def cmd_rerun(args):
    cfg = load_config()
    conn = get_conn()
    init_db(conn)
    say("")
    tot = run_counted(conn, cfg, "STEP 6: SECOND MONTHLY RUN (proves nothing is processed twice)")
    say(f"Result: {tot['new']} new paper(s). Everything else was recognised as already stored.")
    say("Next: python -m src.demo report")


# ---------------- summary ----------------
def cmd_report(args):
    conn = get_conn()
    init_db(conn)
    cfg = load_config()
    say("")
    say("STEP 7: SUMMARY FOR THE CLIENT")
    runs = conn.execute("SELECT id, status, n_found, n_new FROM runs ORDER BY id").fetchall()
    table(["run", "status", "results found", "new papers"], [[r["id"], r["status"], r["n_found"], r["n_new"]] for r in runs])
    say("")
    say("Papers by where they were first seen:")
    table(["source", "papers"], [[r[0], r[1]] for r in conn.execute(
        "SELECT source_first_seen, COUNT(*) FROM papers GROUP BY 1 ORDER BY 2 DESC")])
    say("")
    say("Papers by pipeline status (this is how 'never twice' is enforced):")
    table(["status", "papers"], [[r[0], r[1]] for r in conn.execute(
        "SELECT status, COUNT(*) FROM papers GROUP BY 1 ORDER BY 2 DESC")])
    rows = conn.execute("SELECT id, doi, pmid, pmcid, title, journal, pub_date, source_first_seen, status FROM papers").fetchall()
    with open("data/discovered_papers.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["id", "doi", "pmid", "pmcid", "title", "journal", "pub_date", "source", "status"])
        w.writerows([tuple(r) for r in rows])
    say("")
    say(f"Exported {len(rows)} papers to data/discovered_papers.csv")
    if GOLD.exists():
        gold = read_gold()
        labeled = [g for g in gold if g.get("access_type")]
        say(f"Gold set: {len(gold)} papers, {len(labeled)} labeled with an access type, "
            f"{sum(g.get('split') == 'dev' for g in gold)} dev / {sum(g.get('split') == 'test' for g in gold)} test")
        if labeled:
            from collections import Counter
            table(["access_type", "papers"], [[k, v] for k, v in Counter(g["access_type"] for g in labeled).most_common()])
    say("")
    say("Audit log entries so far: " + str(conn.execute("SELECT COUNT(*) FROM audit_log").fetchone()[0]))
    if os.getenv("ANTHROPIC_API_KEY"):
        say("AI key found. Next: python -m src.pipeline run --limit 5   (screening, reading, drafting)")
    else:
        say("AI steps (screening, reading, email drafting) wait for an API key. Everything above ran without one.")
    say(f"Sending mode is {cfg['sending_mode']}: no email leaves without a human approving it.")
    say("This whole report is saved in data/demo_report.txt")


def main():
    ap = argparse.ArgumentParser(prog="python -m src.demo")
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name, fn in [("fresh", cmd_fresh), ("discover", cmd_discover), ("gold", cmd_gold),
                     ("rerun", cmd_rerun), ("report", cmd_report)]:
        sub.add_parser(name).set_defaults(fn=fn)
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
