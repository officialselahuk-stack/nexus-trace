import os
import sqlite3
import requests
import streamlit as st
from watcher import ContextWatcher

DB_FILE = os.getenv("NEXUS_DB_PATH", "nexus.db")
API_URL = os.getenv("NEXUS_API_URL", "").rstrip("/")
API_KEY = os.getenv("NEXUS_API_KEY", "")

st.set_page_config(page_title="Nexus Trace MVP", layout="wide")
st.title("Nexus Trace — AI Code Provenance & Governance")

tab1, tab2 = st.tabs(["Commit Provenance Inspector", "CLAUDE.md Drift Watcher"])

def fetch_commits():
    if API_URL:
        headers = {"X-API-Key": API_KEY} if API_KEY else {}
        res = requests.get(f"{API_URL}/commits", headers=headers, timeout=10)
        res.raise_for_status()
        return res.json()

    if not os.path.exists(DB_FILE):
        return []
    conn = sqlite3.connect(DB_FILE)
    conn.row_factory = sqlite3.Row
    c = conn.cursor()
    c.execute("""
        SELECT c.commit_hash, c.bound_at, t.prompt, t.model, t.output_diff, t.trace_id
        FROM commits c
        LEFT JOIN traces t ON c.final_trace_id = t.trace_id
        ORDER BY c.bound_at DESC
    """)
    rows = [dict(r) for r in c.fetchall()]
    for r in rows:
        c.execute(
            "SELECT file_path, line_number FROM line_provenance WHERE trace_id = ?",
            (r["trace_id"],),
        )
        r["provenance"] = [dict(p) for p in c.fetchall()]
    conn.close()
    return rows

with tab1:
    try:
        rows = fetch_commits()
    except Exception as e:
        st.error(f"Could not fetch commits from API: {e}")
        rows = []

    if not rows:
        st.info("No bound commits yet. Log a trace and run git commit.")
    else:
        commit_hashes = [r["commit_hash"] for r in rows]
        selected = st.selectbox("Select Commit Hash", commit_hashes)
        record = next(r for r in rows if r["commit_hash"] == selected)

        col1, col2 = st.columns(2)
        with col1:
            st.subheader("AI Intent & Metadata")
            st.markdown(f"**Prompt:** `{record['prompt']}`")
            st.markdown(f"**Model:** `{record['model']}`")
            st.markdown(f"**Trace ID:** `{record['trace_id']}`")
            st.markdown(f"**Bound At:** `{record['bound_at']}`")

            prov = record.get("provenance", [])
            st.subheader("Line-Level Provenance")
            if prov:
                st.table(prov)
            else:
                st.caption("No mapped lines recorded for this trace.")

        with col2:
            st.subheader("Captured Diff")
            st.code(record["output_diff"] or "", language="diff")

with tab2:
    st.subheader("Context File Drift Check")
    context_path = st.text_input("Context File", value="CLAUDE.md")
    repo_path = st.text_input("Codebase Directory", value=".")
    if st.button("Scan for Stale Rules"):
        watcher = ContextWatcher(context_file=context_path)
        rules = watcher.extract_rules()
        drift = watcher.check_drift(repo_path)
        st.write("**Extracted Rules:**", rules)
        if isinstance(drift, str) or not drift:
            st.success("All rules match the codebase (or no rules found).")
        else:
            st.error(f"Stale rules detected: {drift}")
