#!/usr/local/opt/python@3.15/bin/python3.15
"""Deliver the generated evening recap privately through National Outreach."""

import argparse
import fcntl
import imaplib
import json
import os
import re
import smtplib
import ssl
import tempfile
from datetime import date, datetime, time
from email.parser import BytesParser
from email.policy import default
from email.utils import getaddresses
from pathlib import Path

from nationaloutreach_mail_cycle import load_credentials, send_one
from p27_evening_recap import CENTRAL


SENDER = "vanessa.sterling@kovaldistillery.com"
RECIPIENTS = ["robert@kovaldistillery.com", "sonat@kovaldistillery.com"]


def credentials():
    runner = Path(__file__).with_name("run_nationaloutreach_auto.sh")
    configured = os.environ.get("NATIONALOUTREACH_CREDS_FILE")
    if not configured:
        match = re.search(r"NATIONALOUTREACH_CREDS_FILE:-([^}]+)", runner.read_text())
        if not match:
            raise RuntimeError("National Outreach mailbox configuration is unavailable.")
        configured = match.group(1)
    return load_credentials(Path(configured))


def verify_sent(creds, payload):
    with imaplib.IMAP4_SSL(creds["imap_server"], int(creds["imap_port"]), timeout=20) as mailbox:
        mailbox.login(creds["user"], creds["password"])
        if mailbox.select('"[Gmail]/Sent Mail"', readonly=True)[0] != "OK":
            raise RuntimeError("Gmail Sent is unavailable.")
        status, ids = mailbox.uid("search", None, "SUBJECT", f'"{payload["subject"]}"')
        if status != "OK":
            raise RuntimeError("Gmail Sent lookup failed.")
        for uid in reversed(ids[0].split()):
            status, values = mailbox.uid("fetch", uid, "(BODY.PEEK[])")
            raw = next((value[1] for value in values if isinstance(value, tuple)), None)
            if status != "OK" or raw is None:
                raise RuntimeError("Gmail Sent message could not be read.")
            message = BytesParser(policy=default).parsebytes(raw)
            if str(message["Subject"]) != payload["subject"]:
                continue
            if getaddresses([str(message["From"])])[0][1].lower() != SENDER:
                continue
            recipients = sorted(address.lower() for _, address in getaddresses(message.get_all("To", [])))
            if recipients != sorted(RECIPIENTS) or message.get("Cc") or message.get("Bcc"):
                raise RuntimeError("Existing recap has different recipients. Review Sent before retrying.")
            body = message.get_body(preferencelist=("plain",))
            if body is None:
                raise RuntimeError("Existing recap has no readable body.")
            return {
                "message_id": str(message["Message-ID"]),
                "uid": uid.decode(),
                "body_matches_current_report": body.get_content().replace("\r\n", "\n").strip() == payload["body"],
            }
    return None


def deliver(creds, payload, state, day, verify_only):
    proof = verify_sent(creds, payload)
    if verify_only:
        with smtplib.SMTP_SSL(
            creds["smtp_server"], int(creds["smtp_port"]), timeout=20, context=ssl.create_default_context()
        ) as server:
            server.login(creds["user"], creds["password"])
        print(json.dumps({"mailbox_ready": True, "to": RECIPIENTS, "existing_sent": proof}))
        return
    if proof is None:
        marker = state / f"{day}.attempted"
        try:
            with marker.open("x", encoding="utf-8") as handle:
                handle.write(datetime.now(CENTRAL).isoformat() + "\n")
        except FileExistsError as exc:
            raise RuntimeError("A previous attempt has no Sent proof. Review Gmail before retrying.") from exc
        with tempfile.TemporaryDirectory(prefix="delivery-", dir=state) as temporary:
            root = Path(temporary)
            draft = root / f"p27-recap-{day}.approved.json"
            draft.write_text(json.dumps(payload), encoding="utf-8")
            send_one(creds, draft, root / "sent", root / "failed", SENDER)
        proof = verify_sent(creds, payload)
        if proof is None or not proof["body_matches_current_report"]:
            raise RuntimeError("New recap delivery lacks matching Sent proof.")
    print(json.dumps({"date": str(day), "to": RECIPIENTS, **proof}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    now = datetime.now(CENTRAL)
    parser.add_argument("--date", type=date.fromisoformat, default=now.date())
    parser.add_argument("--reports", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    if not args.verify_only and (args.date != now.date() or now.time() < time(19)):
        parser.exit(1, "Delivery is enabled only for today's recap at or after 7 p.m. Central.\n")

    os.umask(0o077)
    try:
        report = (args.reports / f"{args.date}.txt").read_text(encoding="utf-8").strip()
        if not report.startswith(f"P27 evening recap · {args.date:%a, %b %d, %Y} · Central"):
            raise RuntimeError("Report header does not match the requested date.")
        payload = {
            "from": SENDER,
            "from_name": "Vanessa Sterling",
            "to": RECIPIENTS,
            "subject": f"P27 evening sales recap - {args.date}",
            "body": f"Hi Sonat and Robert,\n\n{report}\n\nVanessa Sterling\nOutreach Coordinator\nKOVAL Distillery",
            "source_ref": f"p27-evening-recap-{args.date}",
        }
        with (args.state / "delivery.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            deliver(credentials(), payload, args.state, args.date, args.verify_only)
    except (OSError, ValueError, RuntimeError, imaplib.IMAP4.error, smtplib.SMTPException) as exc:
        # Transport errors can contain service diagnostics. Keep scheduler logs free of mailbox details.
        if type(exc) is RuntimeError:
            parser.exit(1, f"{exc}\n")
        parser.exit(1, f"P27 recap delivery check failed ({type(exc).__name__}).\n")


if __name__ == "__main__":
    main()
