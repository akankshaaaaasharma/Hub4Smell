"""Merges 43 extra candidate papers into gold/gold.csv without touching rows you already have.
Run:  python -m src.merge_gold44
"""
import csv
import os

from .db import normalize_doi

HEADER = ["doi", "pmid", "title", "is_relevant", "access_type", "access_evidence_quote", "repository_name",
          "repository_url", "license", "subject_count", "contact_email", "contact_location_in_paper",
          "labeler", "second_labeler", "notes", "difficulty", "split"]

# Skipped on purpose: Kamath is already in your file under its published DOI (10.1093/arclin/acae033)
SKIP = {"10.1093/arclin/acad080"}

NEW = [
    ('10.1038/s41598-026-60466-1', 'Canine "Sniffin\' Sticks" enable behavioural olfactometry to complement neurological examination in dogs.'),
    ('10.3390/ani16091324', 'From Control to Clue: Integrating Olfaction into the Object-Choice Task for Domestic Dogs (Canis familiaris).'),
    ('10.1016/j.conb.2026.103214', 'Advances in mosquito olfaction: Genetic, genomic, and behavioral approaches in Aedes aegypti.'),
    ('10.4193/rhin26.275', 'Platelet-rich plasma for COVID-19 olfactory dysfunction: a systematic review and meta-analysis.'),
    ('10.20944/preprints202607.2369.v1', "Olfactory Test Accuracy in Distinguishing Tremor-Dominant Parkinson's Disease from Essential Tremor: A Systematic Review and Meta-Analysis"),
    ('10.22541/au.170665375.57981940/v1', 'Systematic Review and Meta-Analysis of Sniffin Sticks Test performance in different countries.'),
    ('10.1111/1750-3841.17298', 'FlavorDB2: An updated database of flavor molecules.'),
    ('10.1109/jsen.2024.3479238', 'Enhanced Odor Detection Using a Biomimetic Olfactory Model in Electronic Nose'),
    ('10.5281/zenodo.21279313', 'Research Data Management Guides - De Moraes/Mescher Laboratory - ETHZ'),
    ('10.1136/bmjopen-2026-119127', 'COPANOS: use of gabapentin in the management of post-viral parosmia - a double-blind, randomised, placebo-controlled, multi-site trial - study protocol.'),
    ('10.1186/s12863-025-01360-z', 'Genome-wide association study meta-analysis uncovers novel genetic variants associated with olfactory dysfunction.'),
    ('10.3389/fpsyg.2026.1661164', "Improving olfactory assessment: an item response theory analysis of the American English version of the Sniffin' sticks identification subtest."),
    ('10.7717/peerj.19733', "Sniffin' sticks smell identification test: exploring measurement properties in an adult Brazilian healthcare professionals sample."),
    ('10.1371/journal.pone.0295911', "Diagnostic accuracy of the screenings Sniffin' Sticks Test (SST-12) in COVID-19 induced olfactory disorders."),
    ('10.1371/journal.pone.0318145', 'Nomogram for predicting olfactory disorder in obstructive sleep apnea: A retrospective study based on a multicenter database.'),
    ('10.1371/journal.pone.0325560', "Olfactory dysfunction and amyloid-positivity in Parkinson's disease-longitudinal analysis of cognitive decline and cerebrospinal fluid markers."),
    ('10.1093/arclin/acad080', "Normative Data for the 12-Item Sniffin' Sticks Odor Identification Test in Older Adults."),
    ('10.1093/chemse/bjaf029', 'A new method for automated olfactory threshold testing.'),
    ('10.1007/s12070-025-05486-5', 'Identification of the Most Common Odours Recognizable in the South Indian Community.'),
    ('10.15537/smj.2024.45.1.20230422', 'Cross-cultural modification of the University of Pennsylvania smell identification test for the Saudi Arabian population: Validation and normative values.'),
    ('10.1093/chemse/bjag012', "Evaluating methods for quantitative olfactory assessment: a comparative longitudinal analysis of Sniffin' Sticks and alternative tools."),
    ('10.1007/s00405-024-08646-5', 'Assessment of olfactory recovery after COVID-19: cross-sectional study.'),
    ('10.1038/s41598-024-62114-y', 'Assessment of smell disturbances 6 months after COVID-19 in Polish population.'),
    ('10.1038/s41598-025-16900-x', 'Effects of one year of extreme isolation in Antarctica on olfactory and gustatory functions.'),
    ('10.3390/biology13070503', 'Olfactory Function as a Potential Predictor of Cognitive Impairment in Men and Women.'),
    ('10.1159/000549019', 'Real-World Outcomes of 3-Month Olfactory Training on Post-COVID-19 Parosmia.'),
    ('10.1093/chemse/bjae011', 'Factors influencing olfactory function in an adult general population sample: the CHRIS study.'),
    ('10.1001/jamanetworkopen.2025.33815', 'Olfactory Dysfunction After SARS-CoV-2 Infection in the RECOVER Adult Cohort.'),
    ('10.1093/gerona/glaf199', 'Poor olfaction and risk of heart failure in the Atherosclerosis Risk in Communities Study.'),
    ('10.1002/alr.70130', 'Olfactory Bulb Volume Reflects Olfactory Dysfunction and Network Organization: Insights From the Population-Based Rhineland Study.'),
    ('10.1212/wnl.0000000000213706', 'Olfaction and Plasma Biomarkers of Alzheimer Disease and Neurodegeneration in the Atherosclerosis Risk in Communities Study.'),
    ('10.1007/s00405-024-08900-w', 'The olfactory test established by Henkin: is it reliable and does it correlate to established psychophysical tests?'),
    ('10.1007/s00405-024-08811-w', 'A novel olfactory sorting task.'),
    ('10.1016/j.prdoa.2024.100270', "Comparing smell identification ability among different motor subtypes of Parkinson's disease using the Vietnamese Smell Identification Test and the Brief Smell Identification Test."),
    ('10.1155/2024/3561881', "China's Modified Version of Sniffin' Sticks 12-Identification Test Used in Chinese Parkinson's Disease and Multiple System Patients: Comparison of Three Olfactory Testing Methods."),
    ('10.1038/s41597-026-08117-y', 'An LLM-driven Chinese Corpus of Human Olfactory Descriptions and Entity Annotations.'),
    ('10.1055/s-0045-1810003', 'Is it Possible to Reuse the University of Pennsylvania Smell Identification Test (UPSIT)? The "2 Zs" Protocol.'),
    ('10.64898/2026.03.28.26349316', 'SMELL-RS: A Self-administered, Digital Test for Olfactory Dysfunction that is Rapid, Reliable, and Accurate'),
    ('10.1038/s41531-025-00904-5', "Development of a simplified smell test to identify Parkinson's disease using multiple cohorts, machine learning and item response theory."),
    ('10.1101/2024.08.09.24311696', "Development of a Simplified Smell Test to Identify Patients with Typical Parkinson's as Informed by Multiple Cohorts, Machine Learning and External Validation"),
    ('10.1159/000551302', 'Vitamin A-Containing Intranasal Drops Improve Odour Detection Threshold.'),
    ('10.1159/000552191', "Combined Olfactory Testing and Substantia Nigra Hyperechogenicity for Diagnostic Differentiation of Parkinson's Disease."),
    ('10.1159/000553279', 'Cognitive Function and Olfactory Ability in the Elderly: An Association Analysis.'),
    ('10.1093/chemse/bjae032', "Psychometric validity of the sum score of the Sniffin' Sticks-Extended Test.")
]

path = "gold/gold.csv"
rows = []
if os.path.exists(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))
have = {normalize_doi(r.get("doi")) for r in rows if r.get("doi")}

added = skipped = 0
for doi, title in NEW:
    d = normalize_doi(doi)
    if d in have or d in SKIP:
        skipped += 1
        continue
    r = {h: "" for h in HEADER}
    r["doi"], r["title"] = d, title
    r["split"] = "dev" if added % 3 == 0 else "test"
    rows.append(r)
    have.add(d)
    added += 1

with open(path, "w", newline="", encoding="utf-8-sig") as f:
    w = csv.DictWriter(f, fieldnames=HEADER, extrasaction="ignore")
    w.writeheader()
    w.writerows(rows)

labeled = sum(1 for r in rows if r.get("access_type"))
print(f"Gold set now has {len(rows)} papers: {added} added, {skipped} skipped (already there).")
print(f"  {labeled} already labeled, {len(rows) - labeled} still need labels from your team.")
print(f"  dev: {sum(r.get('split') == 'dev' for r in rows)}   test: {sum(r.get('split') == 'test' for r in rows)}")
