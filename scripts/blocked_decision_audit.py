"""Verify outcomes for sent creator notices and append changes to the DB audit trail."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
from urllib.parse import urlsplit
from uuid import UUID

WORKSPACE = Path("/Users/werkstatt/ai_workspace")
STATE = Path(os.environ.get("HITL_STATE", "/Users/werkstatt/.hitl"))
HELPER = Path(__file__).with_name("blocked_notice_poll.php")


def read_verified(request_id):
    result = subprocess.run(
        [str(WORKSPACE / ".venv-decide/bin/python"), str(WORKSPACE / "scripts/decide.py"), "check", request_id],
        env={**os.environ, "HITL_STATE": str(STATE)}, capture_output=True, text=True, timeout=10,
    )
    return json.loads(result.stdout)


def outcome(case, read=read_verified):
    recipient = case["recipient"]
    requests = case["requests"]
    verified = []
    for kind, item in requests.items():
        request_id = str(UUID(item["request_id"]))
        url = urlsplit(item["link"])
        if url.scheme != "https" or url.netloc != "decide.koval.lan" or url.query or url.fragment or not re.fullmatch(r"/s/[A-Za-z0-9_-]+", url.path):
            raise ValueError("Invalid request binding")
        # Read local request metadata before accepting a remotely verified result.
        local = json.loads((STATE / "requests" / f"{request_id}.json").read_text())
        if (local["request_id"], local["link"], local["recipient_id"], local["auth"]) != (
            request_id, item["link"], recipient, "sso",
        ):
            raise ValueError("Stored request recipient or link differs")
        result = read(request_id)
        if result.get("request_id") != request_id:
            raise ValueError("Request readback differs")
        status = result.get("status")
        if status == "answered":
            if result.get("answered_by") != recipient or result.get("caller_ref") != local["caller_ref"]:
                raise ValueError("Signed actor or source differs")
            choice = (result.get("answer") or {}).get("choice")
            signed_at = result.get("signed_at")
            if not signed_at:
                raise ValueError("No signed timestamp")
            label = result.get("answer_label")
            status = "already_resolved" if choice == "already_resolved" or (kind == "dismiss" and str(label).lower().startswith("already resolved")) else "answered"
            verified.append({"state": status, "request_id": request_id, "choice": choice, "choice_label": label,
                             "answered_by": recipient, "signed_at": signed_at})
        elif status in {"pending", "withdrawn", "expired"}:
            verified.append({"state": status, "request_id": request_id})
        else:
            raise ValueError("Decide did not verify a current state")
    answered = [result for result in verified if result["state"] in {"answered", "already_resolved"}]
    if len(answered) > 1:
        raise ValueError("Multiple signed outcomes need source review")
    result = answered[0] if answered else next((v for v in verified if v["state"] == "pending"), verified[0])
    return result | {"checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}


def helper(action, payload=None, case=None):
    command = subprocess.run(["php", str(HELPER), action, *([case] if case else [])], input=None if payload is None else json.dumps(payload),
                             capture_output=True, text=True, timeout=18, check=True)
    return json.loads(command.stdout)


def audit_case(case):
    try:
        primary = case["requests"]["decision"]
        if sha256(primary["link"].encode()).hexdigest() != case["decision_url_sha256"]:
            raise ValueError("Decision link changed since delivery")
        verified = outcome(case)
        return helper("audit-record", {"case_key": case["case_key"], "sent_handoff": case["sent_handoff"],
                                       "decision_request_id": primary["request_id"], "outcome": verified})
    except (OSError, KeyError, ValueError, subprocess.SubprocessError):
        return {"status": "retry"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--read-only", action="store_true")
    parser.add_argument("--case", help="Audit one exact notice immediately after verified Sent")
    args = parser.parse_args()
    candidates = helper("audit-list", case=args.case)
    if args.read_only:
        print(json.dumps({"eligible": len(candidates)}))
        return
    with ThreadPoolExecutor(max_workers=4) as workers:
        results = list(workers.map(audit_case, candidates))
    print(json.dumps({"checked": len(results), "verified": sum(r["status"] == "recorded" for r in results),
                      "retry": sum(r["status"] == "retry" for r in results)}))


if __name__ == "__main__":
    main()
