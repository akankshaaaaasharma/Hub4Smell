"""Steps 11-12: sending with guardrails, and reading replies."""
import email as pyemail
import imaplib
import json
import os
import re
import smtplib
from email import policy
from email.message import EmailMessage
from pathlib import Path

from . import staging
from .ai import ask_json
from .db import now
from .prompts import REPLY_SYSTEM


def _guard(conn, cfg, row, sent_this_run):
    if sent_this_run >= cfg["sending"]["max_emails_per_run"]:
        return "max_emails_per_run reached"
    days = cfg["sending"]["no_repeat_days"]
    dup = conn.execute(
        "SELECT 1 FROM emails WHERE to_address=? AND status='sent' AND id!=? AND sent_at > datetime('now', ?)",
        (row["to_address"], row["id"], f"-{days} days")).fetchone()
    if dup:
        return f"already emailed {row['to_address']} in the last {days} days"
    if not os.getenv("SMTP_USER") or not os.getenv("SMTP_PASSWORD"):
        return "SMTP_USER / SMTP_PASSWORD not set in .env"
    return None


def send_one(conn, cfg, row, sent_this_run=0):
    problem = _guard(conn, cfg, row, sent_this_run)
    if problem:
        print(f"   NOT sent (email {row['id']}): {problem}")
        return False
    to = cfg["sending"].get("test_recipient") or row["to_address"]
    msg = EmailMessage()
    msg["From"] = os.getenv("SMTP_USER")
    msg["To"] = to
    msg["Subject"] = f"{row['subject']} [H4S-{row['id']}]"
    msg.set_content(row["body"])
    with smtplib.SMTP(os.getenv("SMTP_HOST", "smtp.gmail.com"), int(os.getenv("SMTP_PORT", "587"))) as s:
        s.starttls()
        s.login(os.getenv("SMTP_USER"), os.getenv("SMTP_PASSWORD"))
        s.send_message(msg)
    conn.execute("UPDATE emails SET status='sent', sent_at=? WHERE id=?", (now(), row["id"]))
    conn.execute("UPDATE papers SET status='awaiting_reply' WHERE id=?", (row["paper_id"],))
    conn.commit()
    print(f"   sent email {row['id']} to {to}")
    return True


def send_auto(conn, cfg):
    """full_auto mode only. approve_then_send waits for approve_interactive()."""
    if cfg["sending_mode"] != "full_auto":
        return 0
    n = 0
    for row in conn.execute("SELECT * FROM emails WHERE status='pending_approval'").fetchall():
        if send_one(conn, cfg, row, n):
            n += 1
    return n


def approve_interactive(conn, cfg):
    rows = conn.execute("SELECT * FROM emails WHERE status='pending_approval' ORDER BY id").fetchall()
    if not rows:
        print("No emails waiting for approval.")
        return
    sent = 0
    for row in rows:
        p = conn.execute("SELECT title FROM papers WHERE id=?", (row["paper_id"],)).fetchone()
        print("=" * 70)
        print(f"Email {row['id']} | paper: {p['title']}")
        print(f"To: {row['to_address']}  (test_recipient override: {cfg['sending'].get('test_recipient') or 'none'})")
        print(f"Subject: {row['subject']}\n\n{row['body']}\n")
        ans = input("Send? [y]es / [n]o (reject) / [s]kip / [q]uit: ").strip().lower()
        if ans == "q":
            break
        if ans == "n":
            conn.execute("UPDATE emails SET status='rejected' WHERE id=?", (row["id"],))
            conn.execute("UPDATE papers SET status='done' WHERE id=?", (row["paper_id"],))
            conn.commit()
        elif ans == "y":
            conn.execute("UPDATE emails SET approved_at=? WHERE id=?", (now(), row["id"]))
            conn.commit()
            if send_one(conn, cfg, row, sent):
                sent += 1


# ---- Step 12: reading replies (Model 1) ----
def handle_reply(conn, cfg, email_id, body, message_id=None, attachments=(), run_id=None):
    em = conn.execute("SELECT * FROM emails WHERE id=?", (email_id,)).fetchone()
    if em is None:
        print(f"No email with id {email_id}")
        return None
    out = ask_json(conn, cfg["models"]["screening"], REPLY_SYSTEM, body[:8000], "reply_classify",
                   cfg["prompt_version"], run_id, em["paper_id"], 500)
    rtype = out.get("reply_type", "unclear")
    links = out.get("links") or []
    message_id = message_id or f"manual-{email_id}-{now()}"
    conn.execute("INSERT OR IGNORE INTO replies(email_id,message_id,body,reply_type,links,summary,attachments,created_at)"
                 " VALUES(?,?,?,?,?,?,?,?)",
                 (email_id, message_id, body, rtype, json.dumps(links), out.get("summary"),
                  json.dumps(list(attachments)), now()))
    pid = em["paper_id"]
    if rtype in ("data_attached", "link_provided"):
        path = None
        for url in links:
            path = staging.try_download(url, pid)
            if path:
                break
        staging.stage(conn, pid, "reply_data", "staged" if (path or attachments) else "needs_manual",
                      out.get("summary") or "", links[0] if links else None,
                      path or (list(attachments)[0] if attachments else None))
    else:
        staging.stage(conn, pid, "manual_review", "needs_manual", f"Reply type: {rtype}. {out.get('summary') or ''}")
    conn.execute("UPDATE papers SET status='done' WHERE id=?", (pid,))
    conn.commit()
    print(f"   reply to email {email_id} classified as {rtype}")
    return rtype


def check_replies_imap(conn, cfg, run_id=None):
    host, user, pw = os.getenv("IMAP_HOST"), os.getenv("IMAP_USER"), os.getenv("IMAP_PASSWORD")
    if not (host and user and pw):
        print("IMAP not configured; skipping reply check (use 'paste-reply' instead).")
        return 0
    n = 0
    m = imaplib.IMAP4_SSL(host)
    m.login(user, pw)
    m.select("INBOX")
    _, data = m.search(None, "SUBJECT", '"H4S-"')
    for num in data[0].split():
        _, msgdata = m.fetch(num, "(RFC822)")
        msg = pyemail.message_from_bytes(msgdata[0][1], policy=policy.default)
        mid = msg.get("Message-ID")
        if conn.execute("SELECT 1 FROM replies WHERE message_id=?", (mid,)).fetchone():
            continue
        tok = re.search(r"H4S-(\d+)", msg.get("Subject", ""))
        if not tok:
            continue
        email_id = int(tok.group(1))
        if conn.execute("SELECT 1 FROM emails WHERE id=? AND status='sent'", (email_id,)).fetchone() is None:
            continue
        part = msg.get_body(preferencelist=("plain",))
        body = part.get_content() if part else ""
        saved = []
        for att in msg.iter_attachments():
            name = att.get_filename()
            if name:
                staging.STAGED_DIR.mkdir(parents=True, exist_ok=True)
                path = staging.STAGED_DIR / f"reply{email_id}_{re.sub(r'[^A-Za-z0-9._-]', '_', name)}"
                path.write_bytes(att.get_payload(decode=True) or b"")
                saved.append(str(path))
        if handle_reply(conn, cfg, email_id, body, mid, saved, run_id):
            n += 1
    m.logout()
    return n
