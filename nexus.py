import argparse
import json
import os
import subprocess
import sys
import requests

API_URL = os.getenv("NEXUS_API_URL", "http://127.0.0.1:8000").rstrip("/")
API_KEY = os.getenv("NEXUS_API_KEY", "")
HEADERS = {"X-API-Key": API_KEY} if API_KEY else {}

SESSION_FILE = ".nexus_session.json"

def load_session():
    if not os.path.exists(SESSION_FILE):
        return None
    with open(SESSION_FILE, "r", encoding="utf-8") as f:
        return json.load(f)

def cmd_install_hook(args):
    hooks_dir = os.path.join(".git", "hooks")
    os.makedirs(hooks_dir, exist_ok=True)

    # 1. prepare-commit-msg: embeds trace trailers directly into the commit message
    prep_path = os.path.join(hooks_dir, "prepare-commit-msg")
    prep_script = (
        '#!/bin/sh\n'
        'if [ -f ".nexus_session.json" ]; then\n'
        '  python nexus.py trailer "$1"\n'
        'fi\n'
    )
    with open(prep_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(prep_script)

    # 2. post-commit: binds the finalized commit hash in server.py
    post_path = os.path.join(hooks_dir, "post-commit")
    post_script = (
        '#!/bin/sh\n'
        'if [ -f ".nexus_session.json" ]; then\n'
        '  python nexus.py bind\n'
        'fi\n'
    )
    with open(post_path, "w", encoding="utf-8", newline="\n") as f:
        f.write(post_script)

    print("Installed prepare-commit-msg and post-commit Git hooks.")

def cmd_install_claude_hook(args):
    claude_dir = ".claude"
    os.makedirs(claude_dir, exist_ok=True)
    settings_path = os.path.join(claude_dir, "settings.json")

    settings = {}
    if os.path.exists(settings_path):
        with open(settings_path, "r", encoding="utf-8") as f:
            settings = json.load(f)

    settings.setdefault("hooks", {})
    settings["hooks"]["Stop"] = [
        {
            "hooks": [
                {
                    "type": "command",
                    "command": "python nexus.py auto-capture"
                }
            ]
        }
    ]
    with open(settings_path, "w", encoding="utf-8") as f:
        json.dump(settings, f, indent=2)

    print(f"Configured automatic Claude Code Stop hook in {settings_path}")

def cmd_trailer(args):
    state = load_session()
    if not state or not state.get("last_trace_id"):
        return
    msg_file = args.msg_file
    with open(msg_file, "r", encoding="utf-8") as f:
        content = f.read()

    if "Nexus-Trace-ID:" in content:
        return

    prompt_clean = (state.get("last_prompt") or "").replace("\n", " ").strip()
    trailers = (
        f"\n\nNexus-Trace-ID: {state['last_trace_id']}\n"
        f"Nexus-Model: {state.get('last_model', 'unknown')}\n"
        f"Nexus-Prompt: {prompt_clean}\n"
    )
    with open(msg_file, "w", encoding="utf-8") as f:
        f.write(content.rstrip() + trailers)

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
    if not state:
        print("No active session. Run: python nexus.py start \"your intent\"")
        sys.exit(1)

    diff = args.diff.replace("\\n", "\n") if args.diff else get_git_diff()
    if not diff.strip():
        print("No git diff found. Edit a tracked file first.")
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

def cmd_auto_capture(args):
    """Reads hook stdin JSON from Claude Code and logs the current git diff automatically."""
    raw = sys.stdin.read() if not sys.stdin.isatty() else "{}"
    try:
        hook_data = json.loads(raw) if raw.strip() else {}
    except json.JSONDecodeError:
        hook_data = {}

    diff = get_git_diff()
    if not diff.strip():
        return

    state = load_session()
    if not state:
        res = requests.post(
            f"{API_URL}/sessions/start",
            json={"user_id": "dev1", "agent_id": "claude-code", "project_id": "nexus-trace", "initial_intent": "Auto-captured session"},
            timeout=5,
        )
        state = {"session_id": res.json()["session_id"]}

    prompt = hook_data.get("prompt") or hook_data.get("last_assistant_message") or "Claude Code automated edit"
    res = requests.post(
        f"{API_URL}/sessions/{state['session_id']}/traces",
        json={"prompt": prompt[:500], "model": "claude-code", "output_diff": diff, "status": "accepted"},
        timeout=5,
    )
    if res.ok:
        state["last_trace_id"] = res.json()["trace_id"]
        state["last_prompt"] = prompt[:500]
        state["last_model"] = "claude-code"
        with open(SESSION_FILE, "w", encoding="utf-8") as f:
            json.dump(state, f, indent=2)

def cmd_bind(args):
    state = load_session()
    if not state or not state.get("last_trace_id"):
        return
    trace_id = args.trace_id or state["last_trace_id"]
    commit_hash = args.commit
    if not commit_hash:
        head = subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=True)
        commit_hash = head.stdout.strip()

    res = requests.post(
        f"{API_URL}/sessions/{state['session_id']}/commit",
        json={"commit_hash": commit_hash, "final_trace_id": trace_id},
        timeout=10,
    )
    res.raise_for_status()
    print(f"Bound commit {commit_hash[:7]} -> trace {trace_id}")

def cmd_inspect(args):
    res = requests.get(f"{API_URL}/commits/{args.commit}", timeout=10)
    res.raise_for_status()
    print(json.dumps(res.json(), indent=2))

def main():
    parser = argparse.ArgumentParser(prog="nexus", description="Nexus Trace CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("install-hook").set_defaults(func=cmd_install_hook)
    sub.add_parser("install-claude-hook").set_defaults(func=cmd_install_claude_hook)

    p_trailer = sub.add_parser("trailer")
    p_trailer.add_argument("msg_file")
    p_trailer.set_defaults(func=cmd_trailer)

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

    sub.add_parser("auto-capture").set_defaults(func=cmd_auto_capture)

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
