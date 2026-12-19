import argparse
import json
import os
import subprocess
import sys
import requests

API_URL = "http://127.0.0.1:8000"
SESSION_FILE = ".nexus_session.json"
RECEIPTS_DIR = os.path.join(".nexus", "traces")

def load_session():
    if not os.path.exists(SESSION_FILE):
        print("No active session found. Run: python nexus.py start \"your intent\"")
        sys.exit(1)
    with open(SESSION_FILE, "r", encoding="utf-8") as f:
        return json.load(f)

def cmd_install_hook(args):
    hook_path = os.path.join(".git", "hooks", "post-commit")
    script = '#!/bin/sh\nif [ -f ".nexus_session.json" ]; then\n  python nexus.py bind\nfi\n'
    with open(hook_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(script)
    print(f"Installed Git post-commit hook at {hook_path}")

def cmd_start(args):
    payload = {
        "user_id": args.user,
        "agent_id": args.agent,
        "project_id": args.project,
        "initial_intent": args.intent,
    }
    res = requests.post(f"{API_URL}/sessions/start", json=payload, timeout=10)
    res.raise_for_status()
    session_id = res.json()["session_id"]

    state = {
        "session_id": session_id,
        "last_trace_id": None,
        "last_prompt": None,
        "last_model": None,
        "intent": args.intent,
    }
    with open(SESSION_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
    print(f"Started session: {session_id}")

def get_git_diff():
    result = subprocess.run(
        ["git", "diff", "HEAD"],
        capture_output=True, text=True, encoding="utf-8", errors="replace"
    )
    if result.returncode != 0 or not result.stdout.strip():
        result = subprocess.run(
            ["git", "diff"],
            capture_output=True, text=True, encoding="utf-8", errors="replace"
        )
    return result.stdout

def cmd_log(args):
    state = load_session()
    diff = args.diff.replace("\\n", "\n") if args.diff else get_git_diff()
    if not diff.strip():
        print("No git diff found. Stage or edit a tracked file first.")
        sys.exit(1)

    payload = {
        "prompt": args.prompt,
        "model": args.model,
        "output_diff": diff,
        "status": args.status,
    }
    res = requests.post(
        f"{API_URL}/sessions/{state['session_id']}/traces",
        json=payload, timeout=10
    )
    res.raise_for_status()
    data = res.json()

    state["last_trace_id"] = data["trace_id"]
    state["last_prompt"] = args.prompt
    state["last_model"] = args.model
    with open(SESSION_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)
    print(f"Logged trace: {data['trace_id']} | mapped files: {data.get('mapped_files', [])}")

def cmd_bind(args):
    state = load_session()
    trace_id = args.trace_id or state.get("last_trace_id")
    if not trace_id:
        print("No trace_id available. Log a trace first or pass --trace-id.")
        sys.exit(1)

    commit_hash = args.commit
    if not commit_hash:
        head = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True)
        commit_hash = head.stdout.strip()

    payload = {"commit_hash": commit_hash, "final_trace_id": trace_id}
    res = requests.post(f"{API_URL}/sessions/{state['session_id']}/commit", json=payload, timeout=10)
    res.raise_for_status()

    os.makedirs(RECEIPTS_DIR, exist_ok=True)
    receipt_path = os.path.join(RECEIPTS_DIR, f"{commit_hash}.json")
    with open(receipt_path, "w", encoding="utf-8") as f:
        json.dump({
            "commit_hash": commit_hash,
            "session_id": state["session_id"],
            "trace_id": trace_id,
            "prompt": state.get("last_prompt"),
            "model": state.get("last_model"),
        }, f, indent=2)

    print(f"Bound commit {commit_hash} -> trace {trace_id}")

def cmd_inspect(args):
    res = requests.get(f"{API_URL}/commits/{args.commit}", timeout=10)
    res.raise_for_status()
    print(json.dumps(res.json(), indent=2))

def main():
    parser = argparse.ArgumentParser(prog="nexus", description="Nexus Trace CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    p_hook = sub.add_parser("install-hook")
    p_hook.set_defaults(func=cmd_install_hook)

    p_start = sub.add_parser("start")
    p_start.add_argument("intent")
    p_start.add_argument("--user", default="dev1")
    p_start.add_argument("--agent", default="claude-code")
    p_start.add_argument("--project", default="nexus-trace")
    p_start.set_defaults(func=cmd_start)

    p_log = sub.add_parser("log")
    p_log.add_argument("prompt")
    p_log.add_argument("--model", default="claude-sonnet")
    p_log.add_argument("--status", default="accepted")
    p_log.add_argument("--diff", default=None)
    p_log.set_defaults(func=cmd_log)

    p_bind = sub.add_parser("bind")
    p_bind.add_argument("--commit", default=None)
    p_bind.add_argument("--trace-id", default=None)
    p_bind.set_defaults(func=cmd_bind)

    p_inspect = sub.add_parser("inspect")
    p_inspect.add_argument("commit")
    p_inspect.set_defaults(func=cmd_inspect)

    args = parser.parse_args()
    args.func(args)

if __name__ == "__main__":
    main()
