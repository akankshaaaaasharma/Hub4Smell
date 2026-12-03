from src.config import load_config
from src.db import get_conn, init_db, insert_paper, normalize_doi
from src.discovery import families, parse_pubmed_xml, render, FORMATS, _uninvert
from src.fulltext import parse_jats, quote_in_text
from src.steps import decide_route
from src.ai import parse_json


def test_config_loads():
    assert load_config()["sending_mode"] in ("dry_run", "approve_then_send", "full_auto")


def test_schema_and_dedupe(tmp_path):
    conn = get_conn(tmp_path / "t.db")
    init_db(conn)
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"papers", "runs", "audit_log", "emails", "replies", "staged_records"} <= tables
    a = {"doi": "https://doi.org/10.1/ABC", "title": "Smell study"}
    b = {"doi": "10.1/abc", "pmid": "123", "title": "Smell Study!"}
    assert insert_paper(conn, a, 1, "europepmc") is True
    assert insert_paper(conn, b, 1, "pubmed") is False          # same paper from a second source
    assert conn.execute("SELECT COUNT(*) FROM papers").fetchone()[0] == 1
    assert conn.execute("SELECT pmid FROM papers").fetchone()[0] == "123"  # gaps get filled


def test_repo_dedupe(tmp_path):
    conn = get_conn(tmp_path / "t.db")
    init_db(conn)
    insert_paper(conn, {"doi": "10.9/x", "title": "T"}, 1, "s", {"10.9/x"})
    assert conn.execute("SELECT status FROM papers").fetchone()[0] == "already_in_repo"


def test_doi():
    assert normalize_doi("DOI: 10.1/ABC ") == "10.1/abc"


def test_queries():
    cfg = load_config()
    for src, fmt in FORMATS.items():
        for fam, groups in families(cfg).items():
            q = render(groups, fmt)
            assert " AND " in q and "olfact" in q.lower() or fam.startswith("test_names")


def test_pubmed_parse():
    xml = """<PubmedArticleSet><PubmedArticle><MedlineCitation><PMID>99</PMID><Article>
    <Journal><Title>J Smell</Title><JournalIssue><PubDate><Year>2025</Year></PubDate></JournalIssue></Journal>
    <ArticleTitle>UPSIT in <i>humans</i></ArticleTitle><Abstract><AbstractText>We tested smell.</AbstractText></Abstract>
    <AuthorList><Author><LastName>Doe</LastName><Initials>J</Initials></Author></AuthorList></Article></MedlineCitation>
    <PubmedData><ArticleIdList><ArticleId IdType="doi">10.1/Z</ArticleId><ArticleId IdType="pmc">PMC5</ArticleId></ArticleIdList></PubmedData>
    </PubmedArticle></PubmedArticleSet>"""
    r = parse_pubmed_xml(xml)[0]
    assert r["pmid"] == "99" and r["doi"] == "10.1/Z" and r["pmcid"] == "PMC5" and "humans" in r["title"]


def test_jats_and_quote():
    xml = """<article><front><article-meta><author-notes><corresp>Correspondence: <email>a@b.edu</email></corresp>
    </author-notes></article-meta></front><body><sec><title>Methods</title><p>We tested 50 people.</p></sec></body>
    <back><sec sec-type="data-availability"><title>Data availability</title><p>Data are available upon reasonable request.</p></sec></back></article>"""
    ft = parse_jats(xml)
    assert ft["emails"] == ["a@b.edu"]
    doc = " ".join(s["text"] for s in ft["sections"])
    assert quote_in_text("data are AVAILABLE upon   reasonable request", doc)
    assert not quote_in_text("data are freely public", doc)


def test_routing():
    assert decide_route("public_repository", 1, 0.9, 0.6) == "collect"
    assert decide_route("on_request", 1, 0.9, 0.6) == "contact"
    assert decide_route("on_request", 0, 0.9, 0.6) == "manual_review"   # quote not in paper
    assert decide_route("restricted", 1, 0.9, 0.6) == "manual_review"
    assert decide_route("not_stated", 1, 0.9, 0.6) == "manual_review"


def test_json_and_uninvert():
    assert parse_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert _uninvert({"smell": [1], "the": [0]}) == "the smell"
