"""Steps 5-10: screening, full text, section scan, routing, contact finding, email drafting."""
import json

from . import staging
from .ai import ask_json
from .db import now
from .fulltext import build_doc, fetch_fulltext, load_cached, quote_in_text, save_cached
from .prompts import ACCESS_TYPES, EMAIL_SYSTEM, EXTRACT_SYSTEM, SCREEN_SYSTEM


def _papers(conn, status, limit):
    q = "SELECT * FROM papers WHERE status=? ORDER BY id"
    if limit:
        q += f" LIMIT {int(limit)}"
    return conn.execute(q, (status,)).fetchall()


def _fail(conn, paper_id, err):
    print(f"   paper {paper_id} error: {err}")
    conn.execute("UPDATE papers SET status='error', error=? WHERE id=?", (str(err)[:500], paper_id))
    conn.commit()


def _set(conn, paper_id, status):
    conn.execute("UPDATE papers SET status=? WHERE id=?", (status, paper_id))
    conn.commit()


# ---- Step 5: screening (Model 1) ----
def screen_papers(conn, cfg, run_id, limit=None):
    model, pv = cfg["models"]["screening"], cfg["prompt_version"]
    thr = cfg["thresholds"]["screening_min_confidence"]
    n = 0
    for p in _papers(conn, "discovered", limit):
        try:
            user = f"Title: {p['title']}\n\nAbstract: {p['abstract'] or '(no abstract available)'}"
            out = ask_json(conn, model, SCREEN_SYSTEM, user, "screening", pv, run_id, p["id"], 300)
            rel, conf = bool(out.get("is_relevant")), float(out.get("confidence", 0))
            keep = rel or conf < thr  # favor recall: uncertain papers are kept
            conn.execute("INSERT INTO screenings(paper_id,run_id,is_relevant,confidence,reason,model_name,created_at)"
                         " VALUES(?,?,?,?,?,?,?)", (p["id"], run_id, int(rel), conf, out.get("reason"), model, now()))
            _set(conn, p["id"], "screened_in" if keep else "screened_out")
            n += 1
        except Exception as e:
            _fail(conn, p["id"], e)
    return n


# ---- Step 6: full text ----
def fetch_fulltexts(conn, cfg, run_id, limit=None):
    n = 0
    for p in _papers(conn, "screened_in", limit):
        try:
            ft = fetch_fulltext(p)
            if ft is None:
                staging.stage(conn, p["id"], "manual_review", "needs_manual",
                              "Full text not available through Europe PMC. Check the publisher site.")
                _set(conn, p["id"], "fulltext_missing")
            else:
                save_cached(p["id"], ft)
                _set(conn, p["id"], "fulltext_fetched")
                n += 1
        except Exception as e:
            _fail(conn, p["id"], e)
    return n


# ---- Step 7: section scan (Model 2) ----
def decide_route(access_type, quote_verified, confidence, min_conf):
    """Step 8: routing rules. Anything shaky goes to a human."""
    if access_type == "not_stated":
        return "manual_review"
    if not quote_verified or confidence < min_conf:
        return "manual_review"
    return {"public_repository": "collect", "in_paper": "collect",
            "on_request": "contact", "restricted": "manual_review"}[access_type]


def extract_papers(conn, cfg, run_id, limit=None):
    model, pv = cfg["models"]["reading"], cfg["prompt_version"]
    min_conf = cfg["thresholds"]["extraction_min_confidence"]
    n = 0
    for p in _papers(conn, "fulltext_fetched", limit):
        try:
            ft = load_cached(p["id"])
            doc = build_doc(ft["sections"])
            user = f"Paper title: {p['title']}\n\n{doc}"
            out = ask_json(conn, model, EXTRACT_SYSTEM, user, "extraction", pv, run_id, p["id"], 1500)
            at = out.get("access_type")
            if at not in ACCESS_TYPES:
                at = "not_stated"
            quote = out.get("evidence_quote") or ""
            verified = int(quote_in_text(quote, doc))
            conf = float(out.get("confidence") or 0)
            route = decide_route(at, verified, conf, min_conf)
            sc = out.get("subject_count")
            conn.execute(
                "INSERT INTO extractions(paper_id,run_id,access_type,evidence_quote,evidence_section,quote_verified,"
                "repository_name,repository_url,license,subject_count,contact_email,how_to_get,confidence,route,"
                "raw_json,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (p["id"], run_id, at, quote, out.get("evidence_section"), verified, out.get("repository_name"),
                 out.get("repository_url"), out.get("license"), sc if isinstance(sc, int) else None,
                 out.get("contact_email"), out.get("how_to_get"), conf, route, json.dumps(out), now()))
            _set(conn, p["id"], "extracted")
            n += 1
        except Exception as e:
            _fail(conn, p["id"], e)
    return n


def _extraction(conn, paper_id):
    return conn.execute("SELECT * FROM extractions WHERE paper_id=? ORDER BY id DESC LIMIT 1", (paper_id,)).fetchone()


# ---- Step 8: routing ----
def route_papers(conn, cfg, run_id, limit=None):
    n = 0
    for p in _papers(conn, "extracted", limit):
        e = _extraction(conn, p["id"])
        if e["route"] == "collect":
            if e["access_type"] == "public_repository":
                path = staging.try_download(e["repository_url"], p["id"])
                staging.stage(conn, p["id"], "download_from_repository",
                              "staged" if path else "needs_manual",
                              e["how_to_get"] or "", e["repository_url"], path)
            else:
                staging.stage(conn, p["id"], "extract_from_paper", "needs_manual",
                              e["how_to_get"] or "Data are in the paper or supplement.")
            _set(conn, p["id"], "done")
        elif e["route"] == "contact":
            _set(conn, p["id"], "to_contact")
        else:
            reason = "evidence quote not verified or low confidence" if e["access_type"] != "not_stated" else "no data statement found"
            staging.stage(conn, p["id"], "manual_review", "needs_manual",
                          f"access_type={e['access_type']}; {reason}. {e['how_to_get'] or ''}", e["repository_url"])
            _set(conn, p["id"], "done")
        n += 1
    return n


# ---- Step 9: contact finding ----
def find_contacts(conn, cfg, run_id, limit=None):
    n = 0
    for p in _papers(conn, "to_contact", limit):
        e = _extraction(conn, p["id"])
        emails = load_cached(p["id"]).get("emails", [])
        lower = {x.lower(): x for x in emails}
        pick, source = None, None
        if e["contact_email"] and e["contact_email"].lower() in lower:
            pick, source = lower[e["contact_email"].lower()], "ai_confirmed_in_paper"
        elif emails:
            pick, source = emails[0], "first_email_in_paper"
        if pick:
            conn.execute("INSERT INTO contacts(paper_id,email,source,created_at) VALUES(?,?,?,?)",
                         (p["id"], pick, source, now()))
            _set(conn, p["id"], "contact_found")
            n += 1
        else:
            staging.stage(conn, p["id"], "manual_review", "needs_manual",
                          "Data available on request but no author email found in the paper.")
            _set(conn, p["id"], "done")
    return n


# ---- Step 10: email drafting (Model 2) ----
def draft_emails(conn, cfg, run_id, limit=None):
    model, pv = cfg["models"]["reading"], cfg["prompt_version"]
    s = cfg["sender"]
    n = 0
    for p in _papers(conn, "contact_found", limit):
        try:
            e = _extraction(conn, p["id"])
            c = conn.execute("SELECT * FROM contacts WHERE paper_id=? ORDER BY id DESC LIMIT 1", (p["id"],)).fetchone()
            user = json.dumps({
                "paper_title": p["title"], "authors": p["authors"], "journal": p["journal"],
                "what_the_paper_says_about_data": e["evidence_quote"],
                "sender_name": s["name"], "sender_affiliation": s["affiliation"],
                "project_description": s["project_blurb"]})
            out = ask_json(conn, model, EMAIL_SYSTEM, user, "email_draft", pv, run_id, p["id"], 800)
            status = "draft_only" if cfg["sending_mode"] == "dry_run" else "pending_approval"
            body = out["body"].rstrip() + f"\n\nBest regards,\n{s['name']}\n{s['affiliation']}\n{s['email']}"
            conn.execute("INSERT INTO emails(paper_id,to_address,subject,body,status,created_at) VALUES(?,?,?,?,?,?)",
                         (p["id"], c["email"], out["subject"], body, status, now()))
            conn.commit()
            _set(conn, p["id"], "email_drafted")
            n += 1
        except Exception as ex:
            _fail(conn, p["id"], ex)
    return n
