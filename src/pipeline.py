"""Step 14: one command runs everything. Safe to re-run: each step only touches papers at its own status."""
import argparse

from . import mailer, staging, steps
from .config import load_config
from .db import get_conn, init_db, now
from .discovery import run_discovery


def run(args):
    cfg = load_config()
    conn = get_conn()
    init_db(conn)
    run_id = conn.execute("INSERT INTO runs(started_at,status) VALUES(?,?)", (now(), "running")).lastrowid
    conn.commit()
    lim = args.limit
    try:
        failures, found, new = [], 0, 0
        if not args.skip_discovery:
            print("== Discovery + duplicate check ==")
            found, new, failures = run_discovery(conn, cfg, run_id)
            print(f"   found={found} new={new}")
        print("== Screening ==");        print("  ", steps.screen_papers(conn, cfg, run_id, lim), "done")
        print("== Full text ==");        print("  ", steps.fetch_fulltexts(conn, cfg, run_id, lim), "done")
        print("== Section scan ==");     print("  ", steps.extract_papers(conn, cfg, run_id, lim), "done")
        print("== Routing ==");          print("  ", steps.route_papers(conn, cfg, run_id, lim), "done")
        print("== Contacts ==");         print("  ", steps.find_contacts(conn, cfg, run_id, lim), "done")
        print("== Email drafts ==");     print("  ", steps.draft_emails(conn, cfg, run_id, lim), "done")
        print("== Sending ==");          print("  ", mailer.send_auto(conn, cfg), "sent (full_auto only)")
        print("== Replies ==");          print("  ", mailer.check_replies_imap(conn, cfg, run_id), "processed")
        path, n = staging.export_csv(conn)
        print(f"== Staged records exported: {n} rows -> {path}")
        status = "success" if not failures else "partial"
        conn.execute("UPDATE runs SET finished_at=?, status=?, n_found=?, n_new=?, notes=? WHERE id=?",
                     (now(), status, found, new, "; ".join(failures), run_id))
    except Exception as e:
        conn.execute("UPDATE runs SET finished_at=?, status='failed', notes=? WHERE id=?", (now(), str(e), run_id))
        conn.commit()
        raise
    conn.commit()
    print(f"Run {run_id} finished: {status}")
    if status == "success" and cfg["sending_mode"] == "approve_then_send":
        pending = conn.execute("SELECT COUNT(*) FROM emails WHERE status='pending_approval'").fetchone()[0]
        if pending:
            print(f"{pending} email(s) waiting. Review them with: python -m src.pipeline approve")


def status(args):
    conn = get_conn()
    init_db(conn)
    print("Papers by status:")
    for r in conn.execute("SELECT status, COUNT(*) c FROM papers GROUP BY status ORDER BY c DESC"):
        print(f"  {r['status']:<18} {r['c']}")
    print("Emails by status:")
    for r in conn.execute("SELECT status, COUNT(*) c FROM emails GROUP BY status"):
        print(f"  {r['status']:<18} {r['c']}")


def paste_reply(args):
    cfg = load_config()
    conn = get_conn()
    init_db(conn)
    print("Paste the author's reply text. Finish with a line containing only END")
    lines = []
    while (line := input()) != "END":
        lines.append(line)
    mailer.handle_reply(conn, cfg, args.email_id, "\n".join(lines))
    staging.export_csv(conn)


def main():
    ap = argparse.ArgumentParser(prog="python -m src.pipeline")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run the whole monthly pipeline")
    r.add_argument("--limit", type=int, default=None, help="max papers per step (use 5 while testing)")
    r.add_argument("--skip-discovery", action="store_true")
    r.set_defaults(fn=run)
    sub.add_parser("approve", help="review and send pending emails").set_defaults(
        fn=lambda a: mailer.approve_interactive(get_conn(), load_config()))
    sub.add_parser("status", help="show counts").set_defaults(fn=status)
    pr = sub.add_parser("paste-reply", help="paste an author reply by hand")
    pr.add_argument("email_id", type=int)
    pr.set_defaults(fn=paste_reply)
    sub.add_parser("export", help="write data/staged_records.csv").set_defaults(
        fn=lambda a: print(staging.export_csv(get_conn())))
    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
