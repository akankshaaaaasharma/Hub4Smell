"""Step 6: get paper text from Europe PMC (open-access full text, JATS XML)."""
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path

from .discovery import http_get

TEXT_DIR = Path("data/text")


def _text(el):
    return re.sub(r"\s+", " ", " ".join("".join(p.itertext()).strip() for p in el.iter("p"))).strip()


def parse_jats(xml_text):
    root = ET.fromstring(xml_text)
    sections = []
    for sec in root.findall(".//front//author-notes"):
        sections.append({"title": "Author notes", "text": re.sub(r"\s+", " ", "".join(sec.itertext())).strip()})
    for sec in root.findall(".//body/sec"):
        sections.append({"title": (sec.findtext("title") or "Untitled").strip(), "text": _text(sec)})
    back = root.find(".//back")
    if back is not None:
        for child in back:
            if child.tag in ("sec", "ack", "notes", "fn-group"):
                title = child.findtext("title") or child.get("sec-type") or child.tag
                txt = re.sub(r"\s+", " ", "".join(child.itertext())).strip()
                sections.append({"title": f"(back matter) {title.strip()}", "text": txt})
    emails = sorted({(e.text or "").strip() for e in root.iter("email") if e.text})
    return {"sections": [s for s in sections if s["text"]], "emails": emails}


def fetch_fulltext(paper):
    """Returns {'sections': [...], 'emails': [...]} or None if full text isn't available."""
    if not paper["pmcid"]:
        return None
    url = f"https://www.ebi.ac.uk/europepmc/webservices/rest/{paper['pmcid']}/fullTextXML"
    try:
        r = http_get(url)
    except Exception:
        return None
    ft = parse_jats(r.text)
    return ft if ft["sections"] else None


def save_cached(paper_id, ft):
    TEXT_DIR.mkdir(parents=True, exist_ok=True)
    (TEXT_DIR / f"{paper_id}.json").write_text(json.dumps(ft), encoding="utf-8")


def load_cached(paper_id):
    return json.loads((TEXT_DIR / f"{paper_id}.json").read_text(encoding="utf-8"))


def build_doc(sections, cap=120000):
    return "\n\n".join(f"## SECTION: {s['title']}\n{s['text']}" for s in sections)[:cap]


def _norm(s):
    return re.sub(r"\s+", " ", (s or "").lower()).strip()


def quote_in_text(quote, doc):
    """Evidence check: does the quote the AI returned really appear in the paper?"""
    q = _norm(quote)
    return bool(q) and q in _norm(doc)
