"""Step 15: compare pipeline output to the hand-labeled gold set.
Usage: python -m src.evaluate [--split dev|test]"""
import argparse
import csv
from collections import Counter

from .db import get_conn, normalize_doi


def truthy(v):
    return str(v).strip().lower() in ("1", "true", "yes", "y")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gold", default="gold/gold.csv")
    ap.add_argument("--split", default=None)
    args = ap.parse_args()
    conn = get_conn()
    with open(args.gold, encoding="utf-8") as f:
        gold = [r for r in csv.DictReader(f) if not args.split or r.get("split") == args.split]
    print(f"Gold papers: {len(gold)} (split={args.split or 'all'})")

    tp = fp = fn = tn = 0
    found = rel_total = rel_found = 0
    acc_ok = acc_n = q_ok = q_n = 0
    confusion = Counter()
    for g in gold:
        doi = normalize_doi(g["doi"])
        p = conn.execute("SELECT * FROM papers WHERE doi=?", (doi,)).fetchone()
        is_rel = truthy(g["is_relevant"])
        rel_total += is_rel
        if p is None:
            continue
        found += 1
        rel_found += is_rel
        s = conn.execute("SELECT * FROM screenings WHERE paper_id=? ORDER BY id DESC LIMIT 1", (p["id"],)).fetchone()
        if s:
            kept = p["status"] != "screened_out"
            tp += kept and is_rel; fp += kept and not is_rel
            fn += (not kept) and is_rel; tn += (not kept) and not is_rel
        e = conn.execute("SELECT * FROM extractions WHERE paper_id=? ORDER BY id DESC LIMIT 1", (p["id"],)).fetchone()
        if e and is_rel:
            acc_n += 1
            acc_ok += e["access_type"] == g["access_type"]
            confusion[(g["access_type"], e["access_type"])] += 1
            if e["access_type"] != "not_stated":
                q_n += 1
                q_ok += bool(e["quote_verified"])
    print(f"Discovery recall: {rel_found}/{rel_total} relevant gold papers found in the database "
          f"({found}/{len(gold)} of all gold papers)")
    if tp + fn + fp:
        print(f"Screening  precision={tp/max(tp+fp,1):.2f}  recall={tp/max(tp+fn,1):.2f}  (TP={tp} FP={fp} FN={fn} TN={tn})")
    if acc_n:
        print(f"Access-type accuracy: {acc_ok}/{acc_n} = {acc_ok/acc_n:.2f}")
        print("Confusion (gold -> predicted):")
        for (a, b), c in sorted(confusion.items()):
            print(f"  {a:<18} -> {b:<18} {c}")
    if q_n:
        print(f"Evidence quotes found verbatim in paper: {q_ok}/{q_n} = {q_ok/q_n:.2f}")


if __name__ == "__main__":
    main()
