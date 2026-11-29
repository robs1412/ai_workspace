#!/usr/local/opt/python@3.15/bin/python3.15

from __future__ import annotations

import argparse
import contextlib
import imaplib
import json
import time
from email import message_from_bytes
from email.header import decode_header, make_header
from pathlib import Path

from email_worker_header_poll import (
    append_jsonl,
    load_credentials,
    normalize_message_id,
    record_header_worker_email_trace,
)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Archive one email-worker source selected by exact Message-ID."
    )
    parser.add_argument("--worker", required=True)
    parser.add_argument("--creds-file", required=True)
    parser.add_argument("--workspace-root", required=True)
    parser.add_argument("--state-dir", required=True)
    parser.add_argument("--message-id", required=True)
    parser.add_argument("--reason", default="approved_no_action_filing")
    parser.add_argument("--mail-server", default="")
    parser.add_argument("--destination", default="")
    return parser.parse_args()


def decode_value(value: str) -> str:
    try:
        return str(make_header(decode_header(value or "")))
    except Exception:
        return value or ""


def exact_matches(conn: imaplib.IMAP4_SSL, message_id: str) -> list[dict[str, str]]:
    query = f'HEADER Message-ID "<{message_id}>"'
    status, data = conn.uid("SEARCH", None, query)
    if status != "OK":
        raise RuntimeError(f"IMAP exact Message-ID search failed: {status}")

    matches: list[dict[str, str]] = []
    for uid in data[0].split() if data and data[0] else []:
        status, fetched = conn.uid(
            "FETCH", uid, "(BODY.PEEK[HEADER.FIELDS (MESSAGE-ID SUBJECT)])"
        )
        if status != "OK":
            continue
        raw = b"".join(part[1] for part in fetched if isinstance(part, tuple))
        if not raw:
            continue
        message = message_from_bytes(raw)
        found_id = normalize_message_id(message.get("Message-ID", ""))
        if found_id != message_id:
            continue
        matches.append(
            {
                "uid": uid.decode("ascii", errors="ignore"),
                "message_id": found_id,
                "subject": decode_value(message.get("Subject", "")),
            }
        )
    return matches


def select(conn: imaplib.IMAP4_SSL, mailbox: str, *, readonly: bool) -> None:
    status, _ = conn.select(f'"{mailbox}"', readonly=readonly)
    if status != "OK":
        raise RuntimeError(f"IMAP mailbox selection failed for {mailbox}: {status}")


def archive_destination(conn: imaplib.IMAP4_SSL, requested: str) -> str:
    if requested:
        return requested
    status, rows = conn.list()
    if status != "OK":
        raise RuntimeError(f"IMAP mailbox list failed: {status}")
    folders: list[tuple[str, str]] = []
    for raw in rows or []:
        line = raw.decode("utf-8", errors="replace")
        mailbox = line.rsplit(" ", 1)[-1].strip().strip('"')
        folders.append((line, mailbox))
    for line, mailbox in folders:
        if "\\Archive" in line:
            return mailbox
    for _, mailbox in folders:
        if mailbox == "[Gmail]/All Mail":
            return mailbox
    raise RuntimeError("No IMAP archive mailbox is advertised")


def main() -> int:
    args = parse_args()
    worker = str(args.worker).strip().lower()
    target_id = normalize_message_id(args.message_id)
    if not target_id or "@" not in target_id:
        raise SystemExit("A valid exact Message-ID is required.")

    workspace_root = Path(args.workspace_root).resolve()
    state_dir = Path(args.state_dir).resolve()
    credentials = load_credentials(Path(args.creds_file), args.mail_server)
    conn = imaplib.IMAP4_SSL(
        credentials["server"], int(credentials["imap_port"]), timeout=25
    )
    action = "archive_move_to_all_mail"
    moved = False
    subject = ""
    try:
        conn.login(credentials["user"], credentials["password"])
        destination = archive_destination(conn, str(args.destination).strip())
        select(conn, "INBOX", readonly=False)
        inbox_before = exact_matches(conn, target_id)
        if len(inbox_before) > 1:
            raise RuntimeError(
                f"Refusing ambiguous archive: {len(inbox_before)} INBOX matches"
            )
        if inbox_before:
            subject = inbox_before[0]["subject"]
            uid = inbox_before[0]["uid"]
            if "MOVE" in conn.capabilities:
                status, _ = conn.uid("MOVE", uid, f'"{destination}"')
                if status != "OK":
                    raise RuntimeError(f"IMAP MOVE failed: {status}")
            elif "X-GM-EXT-1" in conn.capabilities and destination == "[Gmail]/All Mail":
                status, _ = conn.uid(
                    "STORE", uid, "-X-GM-LABELS", r"\Inbox"
                )
                if status != "OK":
                    raise RuntimeError(f"IMAP archive label removal failed: {status}")
                action = "archive_remove_inbox_label"
            else:
                status, deleted_rows = conn.uid("SEARCH", None, "DELETED")
                if status != "OK":
                    raise RuntimeError(f"IMAP deleted-state check failed: {status}")
                deleted_uids = deleted_rows[0].split() if deleted_rows and deleted_rows[0] else []
                if deleted_uids:
                    raise RuntimeError(
                        "Refusing archive while unrelated deleted messages are pending"
                    )
                select(conn, destination, readonly=True)
                destination_before = exact_matches(conn, target_id)
                if len(destination_before) > 1:
                    raise RuntimeError(
                        f"Refusing ambiguous archive: {len(destination_before)} destination matches"
                    )
                select(conn, "INBOX", readonly=False)
                inbox_before = exact_matches(conn, target_id)
                if len(inbox_before) != 1:
                    raise RuntimeError("Exact INBOX source changed during archive preparation")
                uid = inbox_before[0]["uid"]
                if not destination_before:
                    status, _ = conn.uid("COPY", uid, f'"{destination}"')
                    if status != "OK":
                        raise RuntimeError(f"IMAP archive copy failed: {status}")
                select(conn, destination, readonly=True)
                if len(exact_matches(conn, target_id)) != 1:
                    raise RuntimeError("Archive copy readback failed before source removal")
                select(conn, "INBOX", readonly=False)
                inbox_before = exact_matches(conn, target_id)
                if len(inbox_before) != 1:
                    raise RuntimeError("Exact INBOX source changed before source removal")
                status, _ = conn.uid(
                    "STORE", inbox_before[0]["uid"], "+FLAGS.SILENT", r"(\Deleted)"
                )
                if status != "OK":
                    raise RuntimeError(f"IMAP archive source flag failed: {status}")
                status, _ = conn.expunge()
                if status != "OK":
                    raise RuntimeError(f"IMAP archive expunge failed: {status}")
                action = "archive_copy_verified_then_remove_inbox_source"
            moved = True

        select(conn, "INBOX", readonly=True)
        inbox_after = exact_matches(conn, target_id)
        select(conn, destination, readonly=True)
        destination_after = exact_matches(conn, target_id)
        if inbox_after or len(destination_after) != 1:
            raise RuntimeError(
                "Archive readback failed: expected zero INBOX matches and one destination match"
            )
        subject = subject or destination_after[0]["subject"]
    finally:
        with contextlib.suppress(Exception):
            conn.logout()

    logged_at = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    proof_marker = f"{worker}:archived:{target_id}"
    archive_row = {
        "logged_at": logged_at,
        "worker": worker,
        "source_message_id": target_id,
        "subject": subject,
        "reason": str(args.reason),
        "mailbox_mutation": moved,
        "action": action if moved else "archive_already_complete_readback",
        "inbox_match_count": 0,
        "destination_match_count": 1,
        "proof_marker": proof_marker,
    }
    append_jsonl(workspace_root / "archive-log.jsonl", archive_row)
    if state_dir != workspace_root:
        append_jsonl(state_dir / "archive-log.jsonl", archive_row)
    record_header_worker_email_trace(
        state_dir,
        worker,
        credentials,
        {
            **archive_row,
            "classification": "archived/no-action",
            "manager": "avignon",
            "event": "email_archived",
        },
        event="email_archived",
    )
    print(
        json.dumps(
            {
                "ok": True,
                "worker": worker,
                "message_id": target_id,
                "action": archive_row["action"],
                "inbox_match_count": 0,
                "destination_match_count": 1,
                "proof_marker": proof_marker,
            },
            separators=(",", ":"),
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
