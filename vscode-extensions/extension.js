const vscode = require("vscode");
const fs = require("fs");
const path = require("path");
const { execFile } = require("child_process");

let statusBarItem;
let activePrompt = "IDE AI-assisted edit";

function getWorkspaceRoot() {
  const folders = vscode.workspace.workspaceFolders;
  return folders && folders.length > 0 ? folders[0].uri.fsPath : null;
}

function getApiUrl() {
  return vscode.workspace.getConfiguration("nexusTrace").get("apiUrl") || "http://127.0.0.1:8000";
}

function runGitDiff(cwd) {
  return new Promise((resolve) => {
    execFile("git", ["diff", "HEAD"], { cwd }, (err, stdout) => {
      if (!err && stdout && stdout.trim()) return resolve(stdout);
      execFile("git", ["diff"], { cwd }, (err2, stdout2) => {
        resolve(!err2 && stdout2 ? stdout2 : "");
      });
    });
  });
}

async function ensureSession(cwd, apiUrl) {
  const sessionFile = path.join(cwd, ".nexus_session.json");
  if (fs.existsSync(sessionFile)) {
    try {
      return JSON.parse(fs.readFileSync(sessionFile, "utf8"));
    } catch (_) {}
  }

  const editorName = vscode.env.appName.toLowerCase().includes("cursor") ? "cursor" : "vscode";
  const res = await fetch(`${apiUrl}/sessions/start`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      user_id: process.env.USERNAME || process.env.USER || "dev1",
      agent_id: editorName,
      project_id: path.basename(cwd),
      initial_intent: activePrompt,
    }),
  });
  if (!res.ok) throw new Error(`Failed to start session: ${res.status}`);
  const data = await res.json();
  const state = {
    session_id: data.session_id,
    last_trace_id: null,
    last_prompt: activePrompt,
    last_model: editorName,
    intent: activePrompt,
  };
  fs.writeFileSync(sessionFile, JSON.stringify(state, null, 2), "utf8");
  return state;
}

async function captureTrace(cwd, promptOverride) {
  const diff = await runGitDiff(cwd);
  if (!diff.trim()) return;

  const apiUrl = getApiUrl();
  const editorName = vscode.env.appName.toLowerCase().includes("cursor") ? "cursor" : "vscode";
  const promptToUse = promptOverride || activePrompt;

  try {
    const state = await ensureSession(cwd, apiUrl);
    const res = await fetch(`${apiUrl}/sessions/${state.session_id}/traces`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        prompt: promptToUse,
        model: editorName,
        output_diff: diff,
        status: "accepted",
      }),
    });
    if (!res.ok) return;
    const data = await res.json();

    state.last_trace_id = data.trace_id;
    state.last_prompt = promptToUse;
    state.last_model = editorName;
    fs.writeFileSync(path.join(cwd, ".nexus_session.json"), JSON.stringify(state, null, 2), "utf8");

    statusBarItem.text = `$(check) Nexus: ${promptToUse.slice(0, 28)}`;
    statusBarItem.tooltip = `Last trace ${data.trace_id} logged`;
  } catch (err) {
    statusBarItem.text = "$(warning) Nexus: Offline";
    statusBarItem.tooltip = `Start server.py to capture traces (${err.message})`;
  }
}

function activate(context) {
  statusBarItem = vscode.window.createStatusBarItem(vscode.StatusBarAlignment.Left, 100);
  statusBarItem.command = "nexus-trace.setPrompt";
  statusBarItem.text = `$(history) Nexus: ${activePrompt}`;
  statusBarItem.tooltip = "Click to set the active AI prompt for Nexus Trace";
  statusBarItem.show();
  context.subscriptions.push(statusBarItem);

  context.subscriptions.push(
    vscode.commands.registerCommand("nexus-trace.setPrompt", async () => {
      const input = await vscode.window.showInputBox({
        prompt: "Enter the AI prompt or task intent you are working on",
        placeHolder: "e.g., Add JWT refresh token rotation to auth.py",
        value: activePrompt === "IDE AI-assisted edit" ? "" : activePrompt,
      });
      if (input !== undefined && input.trim()) {
        activePrompt = input.trim();
        statusBarItem.text = `$(history) Nexus: ${activePrompt.slice(0, 28)}`;
        const cwd = getWorkspaceRoot();
        if (cwd) await captureTrace(cwd, activePrompt);
      }
    })
  );

  context.subscriptions.push(
    vscode.commands.registerCommand("nexus-trace.logNow", async () => {
      const cwd = getWorkspaceRoot();
      if (!cwd) return;
      await captureTrace(cwd);
      vscode.window.showInformationMessage("Nexus Trace: Captured current diff.");
    })
  );

  context.subscriptions.push(
    vscode.workspace.onDidSaveTextDocument(async (doc) => {
      const auto = vscode.workspace.getConfiguration("nexusTrace").get("autoCaptureOnSave");
      if (!auto) return;
      if (doc.fileName.endsWith(".nexus_session.json") || doc.fileName.endsWith("nexus.db")) return;
      const cwd = getWorkspaceRoot();
      if (cwd) await captureTrace(cwd);
    })
  );
}

function deactivate() {}

module.exports = { activate, deactivate };
