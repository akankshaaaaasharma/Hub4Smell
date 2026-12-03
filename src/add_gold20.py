import csv
import difflib
import os
import re
import time

from .db import get_conn, init_db, insert_paper, normalize_doi
from .discovery import clean, http_get

HEADER = ["doi", "pmid", "title", "is_relevant", "access_type", "access_evidence_quote", "repository_name",
          "repository_url", "license", "subject_count", "contact_email", "contact_location_in_paper",
          "labeler", "second_labeler", "notes", "difficulty", "split"]

# (title, access_type, difficulty, note)
PAPERS = [
 ("Psychometric validity of the sum score of the Sniffin' Sticks-Extended Test", "public_repository", "easy", "Client list #1: OSF, CSV with scores"),
 ("Improving olfactory assessment: an item response theory analysis of the American English version of the Sniffin' sticks identification subtest", "public_repository", "easy", "Client list #2: OSF view-only link, item-level"),
 ("Development of a simplified smell test to identify Parkinson's disease using multiple cohorts, machine learning and item response theory", "public_repository", "easy", "Client list #3: Zenodo CC-BY"),
 ("Dataset on assessing olfactory function in residents of Central Russia using the UPSIT", "public_repository", "easy", "Client list #4: Mendeley Data, data paper"),
 ("Development and validation of the MultiScent-20 digital odour identification test", "public_repository", "easy", "Client list #5: Zenodo"),
 ("Sniffin' sticks smell identification test: exploring measurement properties in an adult Brazilian healthcare professionals sample", "public_repository", "easy", "Client list #6: Zenodo"),
 ("An olfactory self-test effectively screens for COVID-19", "in_paper", "medium", "Client list #7: Supplementary Data 1 and 2"),
 ("Covid-19 affects taste independent of taste-smell confusions", "public_repository", "easy", "Client list #8: GitHub CSV"),
 ("New chemosensory component in the U.S. National Health and Nutrition Examination Survey (NHANES)", "public_repository", "hard", "Client list #9: paper reports 2012 restricted data; public file is 2013-14. Team should decide the label."),
 ("Remote olfactory assessment using the NIH Toolbox Odor Identification Test and the Brain Health Registry", "in_paper", "medium", "Client list #10: S1 Data spreadsheet"),
 ("Chemosensory dysfunction in long-term COVID-19 assessed by self-reported and direct psychophysical methods", "public_repository", "easy", "Client list #11: OSF view-only link"),
 ("High prevalence of long-term olfactory disorders in healthcare workers after COVID-19", "public_repository", "easy", "Client list #12: OSF, score level"),
 ("Effects of diversity in olfactory environment on children's sense of smell", "public_repository", "easy", "Client list #13: OSF"),
 ("Consequences of undetected olfactory loss for human chemosensory communication and well-being", "public_repository", "easy", "Client list #14: figshare"),
 ("Updated percentiles for the University of Pennsylvania Smell Identification Test in adults 50 years of age and older", "restricted", "medium", "Client list #15: PPMI application and data use agreement"),
 ("Olfactory dysfunction predicts 5-year mortality in older adults", "restricted", "hard", "Client list #16: ICPSR free account for public-use file; team should decide if this counts as restricted"),
 ("Normative data for the 12-item Sniffin' Sticks Odor Identification Test in older adults", "restricted", "medium", "Client list #17: ARIC proposal to study group"),
 ("Impaired olfaction is associated with cognitive decline and neurodegeneration in the brain", "restricted", "medium", "Client list #18: Rush resource request"),
 ("SCENTinel 1.0: development of a rapid test to screen for smell loss", "public_repository", "hard", "Client list #19: paper's OSF link is private (dead link); real data in dbGaP"),
 ("The Adaptive Olfactory Measure of Threshold (ArOMa-T)", "on_request", "hard", "Client list #20: paper says on request, no link; data actually in dbGaP"),
 ("Evaluating methods for quantitative olfactory assessment: a comparative longitudinal analysis of Sniffin' Sticks and alternative tools", "restricted", "medium", "Client list backup: DANS, users may not request access"),
 ("Diagnostic accuracy of the screenings Sniffin' Sticks Test (SST-12) in COVID-19 induced olfactory disorders", "on_request", "medium", "Client list backup: DataverseNL, on request"),
]


def lookup(title):
    phrase = " ".join(re.sub(r"[^A-Za-z0-9 ]", " ", title).split()[:10])
    url = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
    for q in ('TITLE:"' + phrase + '"', phrase):
        data = http_get(url, {"query": q, "format": "json", "resultType": "core", "pageSize": 5}).json()
        for x in data.get("resultList", {}).get("result", []):
            if difflib.SequenceMatcher(None, clean(x.get("title", "")).lower(), title.lower()).ratio() > 0.6:
                return x
    return None


conn = get_conn()
init_db(conn)
path = "gold/gold.csv"
rows = []
if os.path.exists(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
by_doi = {normalize_doi(r.get("doi")): r for r in rows if r.get("doi")}
added = updated = 0
for title, access, diff, note in PAPERS:
    x = lookup(title)
    if not x or not x.get("doi"):
        print("NOT FOUND (add by hand):", title[:70])
        continue
    rec = {"doi": x.get("doi"), "pmid": x.get("pmid"), "pmcid": x.get("pmcid"), "title": clean(x.get("title")),
           "abstract": clean(x.get("abstractText")), "journal": x.get("journalTitle"),
           "pub_date": x.get("firstPublicationDate"), "authors": x.get("authorString")}
    insert_paper(conn, rec, 0, "gold20")
    doi = normalize_doi(x["doi"])
    if doi in by_doi:
        r = by_doi[doi]
        updated += 1
    else:
        r = {h: "" for h in HEADER}
        r["doi"], r["pmid"], r["title"] = doi, x.get("pmid") or "", rec["title"]
        r["split"] = "dev" if len(rows) % 3 == 0 else "test"
        rows.append(r)
        by_doi[doi] = r
        added += 1
    r["is_relevant"], r["access_type"], r["difficulty"] = "yes", access, diff
    r["notes"] = note
    time.sleep(0.3)

with open(path, "w", newline="", encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=HEADER, extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)
print(f"Gold set now has {len(rows)} papers ({added} added, {updated} updated).")
