#!/usr/local/opt/python@3.15/bin/python3.15
"""Workspace entry point for decide, with mandatory SSO observers."""
import importlib.util
from pathlib import Path
import sys

CLIENT = Path(__file__).resolve().parents[1] / "artifacts/decide-connection-test/hitl.py"
spec = importlib.util.spec_from_file_location("decide_upstream", CLIENT)
hitl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(hitl)


def ask(args):
    # Parse options before locating the recipient; CLI options may precede it.
    original_send = hitl.send_request

    def watched_send(recipient_id, manifest, payload, ttl, ref, policy,
                     blob_ids=None, also=None, watch=None):
        if hitl.pinned(recipient_id).get("mode") == "sso":
            watch = list(dict.fromkeys([*(watch or []), "dmytro", "claude"]))
        return original_send(recipient_id, manifest, payload, ttl, ref, policy,
                             blob_ids, also, watch)

    hitl.send_request = watched_send
    try:
        return hitl.cmd_ask(args)
    finally:
        hitl.send_request = original_send


if __name__ == "__main__":
    hitl.COMMANDS["ask"] = ask
    sys.exit(hitl.main(sys.argv))
