#!/usr/local/opt/python@3.15/bin/python3.15
"""Render a Robert pilot email for review from the exact Task Flow request pair."""
import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit
from uuid import UUID

ROOT = Path(__file__).resolve().parents[1]


def verified_links(task_key, requests, state, check):
    links = {}
    refs = []
    for kind in ("decision", "dismiss"):
        record = requests[kind]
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
        links[kind] = link
        refs.append(ref)
    if refs[0] != refs[1] or links["decision"] == links["dismiss"]:
        raise ValueError("Expected a distinct pair for one revision")
    return links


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

    links = verified_links(key, packet["decide_requests"], state, check)
    print(f"Hi Robert,\n\n{packet['owner_question']}\n\n"
          f"Review the source and choose a response: {links['decision']}\n\n"
          f"If this question is already resolved: {links['dismiss']}\n\n"
          "Confirm your choice on the page. A dismissal sends this reminder back to Frank "
          "to verify against the source.\n\nFrank")


if __name__ == "__main__":
    main()
