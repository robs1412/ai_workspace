#!/usr/local/opt/python@3.15/bin/python3.15
"""Render a Robert pilot email with one verified Decide page."""
import argparse
import base64
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit
from uuid import UUID

from creator_decision_brief import brief_block

SOURCE_ROOT = Path(__file__).resolve().parents[1]
# The scheduler also installs a copy of this script without the Decide environment.
ROOT = SOURCE_ROOT if (SOURCE_ROOT / "scripts/decide.py").is_file() else Path("/Users/werkstatt/ai_workspace")


def verified_page(task_key, record, kind, state, check):
    request_id = str(UUID(record["request_id"]))
    local = json.loads((state / "requests" / f"{request_id}.json").read_text())
    link = local["link"]
    url = urlsplit(link)
    ref, separator, role = local["caller_ref"].rpartition(":")
    if not (local["request_id"] == request_id and link == record["link"]
            and url.scheme == "https" and url.netloc == "decide.koval.lan"
            and re.fullmatch(r"/s/[A-Za-z0-9_-]+", url.path) and not url.query and not url.fragment
            and local["recipient_id"] == "admin" and local["auth"] == "sso"
            and not local["co_recipients"] and set(local["watchers"]) == {"dmytro", "claude"}
            and separator and role == kind and (ref == task_key or ref.startswith(task_key + ":"))
            and datetime.fromisoformat(local["expires_at"].replace("Z", "+00:00")) > datetime.now(timezone.utc)):
        raise ValueError(f"{kind} request is outside the reviewed scope or expired")
    result = check(request_id)
    if result.get("request_id") != request_id or result.get("status") != "pending":
        raise ValueError(f"{kind} request is no longer pending")
    return link, ref, local


def verified_links(task_key, requests, state, check):
    """Validate legacy request pairs for already-sent mail and audit tools."""
    decision, ref, _ = verified_page(task_key, requests["decision"], "decision", state, check)
    dismiss, dismiss_ref, _ = verified_page(task_key, requests["dismiss"], "dismiss", state, check)
    if ref != dismiss_ref or decision == dismiss:
        raise ValueError("Expected a distinct pair for one revision")
    return {"decision": decision, "dismiss": dismiss}


def render_email(task_key, packet, state, check):
    if set(packet["decide_requests"]) != {"decision"}:
        raise ValueError("Prepare a single Decide page with an Already resolved choice before drafting")
    link, _, local = verified_page(task_key, packet["decide_requests"]["decision"], "decision", state, check)
    encoded = local["manifest"]
    manifest = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
    if packet.get("creator_decision_brief") is not None:
        brief = packet["creator_decision_brief"]
        if manifest.get("title") != brief["title"].strip() or brief_block(brief) not in manifest.get("blocks", []):
            raise ValueError("The signed page does not contain the dated decision brief")
    choices = manifest["answers"]["choices"]
    if not any(choice["value"] == "already_resolved" and choice["label"] == "Already resolved" for choice in choices):
        raise ValueError("Decide page is missing the Already resolved choice")
    subject_context = packet["email_context"].strip()
    if not subject_context or re.search(r"https?://|www\.", subject_context, re.IGNORECASE):
        raise ValueError("Use a short explanation with no additional links")
    task_ref = str(packet.get("ops_portal_or_domain_task") or packet.get("source_ref") or "")
    match = re.fullmatch(r"\s*OPS[\s#-]+(\d+)\s*", task_ref, re.IGNORECASE)
    work_link = (f"https://www.koval-distillery.com/ops/tasks.php?task_id={match.group(1)}"
                 if match else "https://wb.koval.lan/workspaceboard/ai-manager.php")
    work_label = "Work in AI Manager (open the OPS task)" if match else "Work in AI Manager"
    return f"Hi Robert,\n\n{subject_context}\n\nReview in Decide: {link}\n{work_label}: {work_link}\n\nBest,\n\nFrank"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("task_key")
    key = parser.parse_args().task_key
    read = """require '/Users/werkstatt/ops/bootstrap.php';
$q=get_event_pdo()->prepare('SELECT packet_json FROM koval_crm.ai_task_flow_packets WHERE dedupe_key=? AND archived_at IS NULL');
$q->execute([$argv[1]]);echo $q->fetchColumn();"""
    packet = json.loads(subprocess.check_output(["php", "-r", read, key], text=True))
    if (packet["parent_taskflow_key"] != "ai-project-p14-queue-decisions-20261109"
            or packet["dedupe_key"] != key or packet["decide_recipient"] != "admin"
            or packet["status"] not in {"blocked", "waiting", "review_ready"}):
        raise ValueError("Expected an open Robert pilot item")
    state = Path(os.environ.get("HITL_STATE", "/Users/werkstatt/.hitl"))

    def check(request_id):
        proc = subprocess.run([str(ROOT / ".venv-decide/bin/python"), str(ROOT / "scripts/decide.py"),
                               "check", request_id], capture_output=True, text=True, timeout=30,
                              env={**os.environ, "HITL_STATE": str(state)})
        return json.loads(proc.stdout)

    if packet.get("creator_decision_brief") is None:
        raise ValueError("Prepare a dated, plain-language decision brief before sending")
    print(render_email(key, packet, state, check))


if __name__ == "__main__":
    main()
