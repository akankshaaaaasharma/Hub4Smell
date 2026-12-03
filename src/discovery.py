"""Step 3: discovery. One shared query definition, one small translator per source."""
import argparse
import os
import re
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta

import requests

from .config import load_config
from .db import get_conn, init_db, insert_paper, normalize_doi, now

HEADERS = {"User-Agent": "Hub4SmellPrototype/0.1 (student project)"}


def http_get(url, params=None, retries=4):
    """GET with exponential backoff on rate limits and server errors."""
    for i in range(retries):
        try:
            r = requests.get(url, params=params, headers=HEADERS, timeout=60)
            if r.status_code == 429 or r.status_code >= 500:
                raise requests.HTTPError(f"HTTP {r.status_code}")
            r.raise_for_status()
            return r
        except requests.RequestException:
            if i == retries - 1:
                raise
            time.sleep(2 ** i)


def clean(text):
    text = re.sub(r"<[^>]+>", " ", text or "")
    return re.sub(r"\s+", " ", text).strip()


# ---------- query building ----------
def families(cfg):
    k = cfg["keywords"]
    fam = {}
    names = k.get("test_names") or []
    size = 20
    for i in range(0, len(names), size):
            fam[f"test_names_{i // size + 1}"] = [names[i:i + size]]
    fam["general_olfaction"] = [k["olfaction_terms"], k["population_terms"]]
    fam["access_terms"] = [k["olfaction_terms"], k["access_terms"]]
    return fam


def render(groups, fmt):
    return " AND ".join("(" + " OR ".join(fmt.format(t=t) for t in g) + ")" for g in groups)


FORMATS = {
    "pubmed": '"{t}"[tiab]',
    "europepmc": 'TITLE_ABS:"{t}"',
    "openalex": '"{t}"',
}


def date_window(conn, cfg):
    row = conn.execute("SELECT finished_at FROM runs WHERE status='success' ORDER BY id DESC LIMIT 1").fetchone()
    if row and row["finished_at"]:
        start = datetime.fromisoformat(row["finished_at"]).date() - timedelta(days=cfg["date_window"]["overlap_days"])
    else:
        start = datetime.strptime(cfg["date_window"]["start_if_first_run"], "%Y-%m-%d").date()
    return start.isoformat(), datetime.now().date().isoformat()


# ---------- sources ----------
def search_europepmc(query, start, end, cap):
    url = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
    q = f"({query}) AND (FIRST_PDATE:[{start} TO {end}])"
    cursor, out = "*", []
    while len(out) < cap:
        data = http_get(url, {"query": q, "format": "json", "resultType": "core",
                              "pageSize": 100, "cursorMark": cursor}).json()
        results = data.get("resultList", {}).get("result", [])
        for x in results:
            out.append({"doi": x.get("doi"), "pmid": x.get("pmid"), "pmcid": x.get("pmcid"),
                        "title": clean(x.get("title")), "abstract": clean(x.get("abstractText")),
                        "journal": x.get("journalTitle"), "pub_date": x.get("firstPublicationDate"),
                        "authors": x.get("authorString")})
        nxt = data.get("nextCursorMark")
        if not results or not nxt or nxt == cursor:
            break
        cursor = nxt
        time.sleep(0.3)
    return out[:cap]


def search_pubmed(query, start, end, cap):
    base = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/"
    key = os.getenv("NCBI_API_KEY")
    common = {"api_key": key} if key else {}
    pause = 0.12 if key else 0.4
    ids, retstart = [], 0
    while len(ids) < cap:
        p = {"db": "pubmed", "term": query, "retmode": "json", "retmax": 200, "retstart": retstart,
             "datetype": "edat", "mindate": start.replace("-", "/"), "maxdate": end.replace("-", "/"), **common}
        res = http_get(base + "esearch.fcgi", p).json()["esearchresult"]
        batch = res.get("idlist", [])
        ids += batch
        retstart += len(batch)
        if not batch or retstart >= int(res.get("count", 0)):
            break
        time.sleep(pause)
    ids = ids[:cap]
    out = []
    for i in range(0, len(ids), 100):
        r = http_get(base + "efetch.fcgi", {"db": "pubmed", "id": ",".join(ids[i:i + 100]),
                                            "retmode": "xml", **common})
        out += parse_pubmed_xml(r.text)
        time.sleep(pause)
    return out


def parse_pubmed_xml(xml_text):
    root = ET.fromstring(xml_text)
    out = []
    for art in root.findall(".//PubmedArticle"):
        t = art.find(".//ArticleTitle")
        title = clean("".join(t.itertext())) if t is not None else ""
        abstract = " ".join(clean("".join(a.itertext())) for a in art.findall(".//Abstract/AbstractText"))
        ids = {i.get("IdType"): (i.text or "").strip() for i in art.findall(".//PubmedData/ArticleIdList/ArticleId")}
        year = art.findtext(".//JournalIssue/PubDate/Year") or (art.findtext(".//JournalIssue/PubDate/MedlineDate") or "")[:4]
        authors = ", ".join(f"{a.findtext('LastName') or ''} {a.findtext('Initials') or ''}".strip()
                            for a in art.findall(".//AuthorList/Author") if a.findtext("LastName"))
        out.append({"doi": ids.get("doi"), "pmid": art.findtext(".//MedlineCitation/PMID"),
                    "pmcid": ids.get("pmc"), "title": title, "abstract": abstract,
                    "journal": art.findtext(".//Journal/Title"), "pub_date": year, "authors": authors})
    return out


def _uninvert(inv):
    if not inv:
        return ""
    words = {}
    for w, positions in inv.items():
        for p in positions:
            words[p] = w
    return " ".join(words[i] for i in sorted(words))


def search_openalex(query, start, end, cap, mailto):
    url = "https://api.openalex.org/works"
    cursor, out = "*", []
    while len(out) < cap:
        params = {"filter": f"title_and_abstract.search:{query},from_publication_date:{start},type:article",
                  "per-page": 100, "cursor": cursor, "mailto": mailto}
        if os.getenv("OPENALEX_API_KEY"):
            params["api_key"] = os.getenv("OPENALEX_API_KEY")
        data = http_get(url, params).json()
        results = data.get("results", [])
        for w in results:
            ids = w.get("ids") or {}
            pmcid = (ids.get("pmcid") or "").rstrip("/").split("/")[-1].upper() or None
            out.append({"doi": w.get("doi"), "pmid": (ids.get("pmid") or "").rstrip("/").split("/")[-1] or None,
                        "pmcid": pmcid, "openalex_id": w.get("id"), "title": clean(w.get("title")),
                        "abstract": clean(_uninvert(w.get("abstract_inverted_index"))),
                        "journal": ((w.get("primary_location") or {}).get("source") or {}).get("display_name"),
                        "pub_date": w.get("publication_date"),
                        "authors": ", ".join(a["author"]["display_name"] for a in w.get("authorships", []))})
        cursor = (data.get("meta") or {}).get("next_cursor")
        if not results or not cursor:
            break
        time.sleep(0.2)
    return out[:cap]


# ---------- orchestration ----------
def load_repo_dois(cfg):
    path = cfg.get("existing_repo_dois_file")
    if path and os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            return {normalize_doi(line) for line in f if line.strip()}
    return set()


def run_discovery(conn, cfg, run_id, dry_run=False):
    start, end = date_window(conn, cfg)
    cap = cfg["thresholds"]["max_results_per_source_per_run"]
    repo_dois = load_repo_dois(cfg)
    n_found = n_new = 0
    failures = []
    for source, enabled in cfg["sources"].items():
        if not enabled:
            continue
        for fam_name, groups in families(cfg).items():
            q = render(groups, FORMATS[source])
            print(f"[{source}/{fam_name}] {start}..{end}\n   {q}")
            if dry_run:
                continue
            try:
                if source == "europepmc":
                    recs = search_europepmc(q, start, end, cap)
                elif source == "pubmed":
                    recs = search_pubmed(q, start, end, cap)
                else:
                    recs = search_openalex(q, start, end, cap, cfg.get("openalex_mailto", ""))
            except Exception as e:  # record the failure, never skip silently
                failures.append(f"{source}/{fam_name}: {e}")
                print("   FAILED:", e)
                continue
            for rec in recs:
                n_found += 1
                if insert_paper(conn, rec, run_id, source, repo_dois):
                    n_new += 1
            print(f"   found {len(recs)}")
    return n_found, n_new, failures


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true", help="print queries only")
    args = ap.parse_args()
    cfg = load_config()
    conn = get_conn()
    init_db(conn)
    rid = conn.execute("INSERT INTO runs(started_at,status) VALUES(?,?)", (now(), "discovery_only")).lastrowid
    found, new, fails = run_discovery(conn, cfg, rid, dry_run=args.dry_run)
    print(f"found={found} new={new} failures={len(fails)}")
