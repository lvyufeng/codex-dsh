// Devbox adaptation of dsh-headless-mcp 0.2.7. See ../NOTICE.md.
import { spawn } from "node:child_process";
import { existsSync, mkdirSync } from "node:fs";
import os from "node:os";
import path from "node:path";
import { createProcessLifecycle } from "./run-lifecycle.mjs";
import { resolveWindowsShell } from "./windows-shell.mjs";

export const VERSION = "0.2.7";

export function headlessHome() {
  return process.env.DSH_HEADLESS_HOME || path.join(os.homedir(), ".dsh-headless");
}

export function defaultRunsDir() {
  return process.env.DSH_HEADLESS_RUNS || path.join(headlessHome(), "runs");
}

function stamp() {
  const d = new Date();
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}-${pad(d.getHours())}${pad(d.getMinutes())}${pad(d.getSeconds())}`;
}

function makeRunDir(runsDir) {
  const dir = path.join(runsDir, `${stamp()}-${Math.random().toString(36).slice(2, 8)}`);
  mkdirSync(dir, { recursive: true });
  return dir;
}

function emit(callback, payload) {
  if (typeof callback !== "function") return;
  try {
    const pending = callback(payload);
    if (pending && typeof pending.then === "function") pending.catch(() => {});
  } catch {
    // Advisory only.
  }
}

function timeoutSeconds(value, allowExpired = false) {
  const seconds = Number(value);
  if (!Number.isFinite(seconds) || seconds < 0 || (!allowExpired && seconds === 0)) throw new RangeError("timeoutSec must be a positive number of seconds.");
  return seconds;
}

export async function runHeadless(options) {
  const {
    task,
    cwd = process.cwd(),
    permission = "workspace-write",
    sessionId,
    timeoutSec = 1800,
    runsDir = defaultRunsDir(),
    dshCli,
    env = {},
    label = "execute",
    profilePatch,
    signal,
    onEvent,
    onRunStart,
    drainGraceMs,
    killGraceMs,
  } = options;

  if (!task || !task.trim()) throw new Error("A non-empty task is required.");
  if (!existsSync(cwd)) throw new Error(`Working directory not found: ${cwd}`);
  const timeout = timeoutSeconds(timeoutSec) * 1000;

  if (!dshCli || !profilePatch) throw new Error("Expected local DSH and a profile patch.");
  const backend = { command: dshCli, kind: "local" };
  const runDir = makeRunDir(runsDir);
  const args = [
    "--profile", "headless", "--patch", profilePatch, "--json",
    "--permission-mode", permission, "--approval-policy", "never",
  ];
  if (sessionId) args.push("--session-id", sessionId);
  args.push("-");

  const childEnv = {
    ...process.env,
    DSH_PERMISSION_MODE: permission,
    ...env,
  };

  let buffer = "";
  let lifecycle = null;
  let final = null;
  let resolvedSessionId = sessionId || null;
  let sessionObserved = false;
  const tools = {};
  const usage = { inputTokens: 0, outputTokens: 0, cacheReadTokens: 0, cacheWriteTokens: 0, totalTokens: 0 };
  const counts = { events: 0, tools: 0, toolCalls: 0, types: {} };

  const resultFor = (summary) => {
    const exitCode = summary.exitCode ?? (summary.error ? -1 : null);
    const timedOut = summary.timedOut === true;
    const aborted = summary.aborted === true;
    const finalReason = summary.finalReason ?? final?.reason?.kind ?? null;
    const reportReceived = summary.reportReceived === true || final !== null;
    const text = final?.text ?? "";
    const reason = timedOut ? "timeout" : aborted ? "aborted" : finalReason;
    const ok =
      exitCode === 0 &&
      !timedOut &&
      !aborted &&
      reportReceived &&
      reason !== "error" &&
      reason !== "aborted" &&
      !summary.error &&
      summary.cleanupConfirmed === true &&
      !summary.drainTimedOut;
    return {
      ok,
      exitCode,
      timedOut,
      reason,
      finalReason,
      reportReceived,
      aborted,
      timings: summary.timings,
      deadlinePhase: summary.deadlinePhase,
      drainTimedOut: summary.drainTimedOut === true,
      cleanupConfirmed: summary.cleanupConfirmed === true,
      stdinError: summary.stdinError,
      sessionObserved,
      sessionId: resolvedSessionId,
      text,
      usage,
      tools,
      wallSeconds: Math.round(summary.elapsedMs / 100) / 10,
      workdir: cwd,
      permission,
      label,
      backend: backend.kind,
      runId: path.basename(runDir),
      runDir,
    };
  };

  if (signal?.aborted) {
    const result = resultFor({
      exitCode: null,
      timedOut: false,
      aborted: true,
      finalReason: null,
      reportReceived: false,
      elapsedMs: 0,
      timings: { spawn: 0, firstEvent: null, firstTool: null, final: null, exit: null, close: null, deadline: null },
      deadlinePhase: null,
      drainTimedOut: false,
      cleanupConfirmed: false,
      stdinError: null,
    });
    return result;
  }

  let child;
  if (process.platform === "win32") {
    const quoted = args.map((a) => (/[\s"]/.test(a) ? `"${a.replace(/"/g, '\\"')}"` : a)).join(" ");
    const isPath = /[\\/]/.test(backend.command) || /^[A-Za-z]:/.test(backend.command);
    const commandLine = isPath ? `""${backend.command}" ${quoted}"` : `${backend.command} ${quoted}`;
    child = spawn(resolveWindowsShell(), ["/d", "/s", "/c", commandLine], {
      cwd,
      env: childEnv,
      windowsVerbatimArguments: true,
      windowsHide: true,
      stdio: ["pipe", "pipe", "pipe"],
    });
  } else {
    child = spawn(backend.command, args, {
      cwd,
      env: childEnv,
      detached: true,
      stdio: ["pipe", "pipe", "pipe"],
    });
  }

  if (child.pid) emit(onRunStart, { runId: path.basename(runDir), runDir });

  const parseEventLine = (line) => {
    const trimmed = String(line).trim();
    if (!trimmed) return;
    let event;
    try {
      event = JSON.parse(trimmed);
    } catch {
      return;
    }
    if (!event || typeof event !== "object" || Array.isArray(event)) return;
    const type = typeof event.type === "string" && event.type ? event.type : "unknown";
    lifecycle?.observeEvent(type);
    counts.events += 1;
    counts.types[type] = (counts.types[type] || 0) + 1;

    const reportedSessionId = typeof event.sessionId === "string" && event.sessionId ? event.sessionId : null;
    if ((event.type === "session" || event.type === "final") && reportedSessionId) {
      resolvedSessionId = reportedSessionId;
      sessionObserved = true;
    }
    if (event.type === "final") {
      final = event;
      lifecycle?.observeFinal(event);
    }
    if (event.type === "tool_call" && event.tool) {
      tools[event.tool] = (tools[event.tool] || 0) + 1;
      counts.tools += 1;
      counts.toolCalls += 1;
    }
    if (event.type === "status" && event.usage) {
      usage.inputTokens += Number(event.usage.inputTokens || 0);
      usage.outputTokens += Number(event.usage.outputTokens || 0);
      usage.cacheReadTokens += Number(event.usage.cacheReadTokens || 0);
      usage.cacheWriteTokens += Number(event.usage.cacheWriteTokens || 0);
      usage.totalTokens += Number(event.usage.totalTokens || 0);
    }

    const payload = {
      type,
      elapsedMs: lifecycle?.elapsedMs() ?? 0,
      counts: { ...counts, types: { ...counts.types } },
    };
    if (resolvedSessionId) payload.sessionId = resolvedSessionId;
    emit(onEvent, { ...payload, phase: event.phase, usage: event.usage });
  };

  const handleChunk = (chunk) => {
    buffer += chunk;
    let index;
    while ((index = buffer.indexOf("\n")) >= 0) {
      const line = buffer.slice(0, index);
      buffer = buffer.slice(index + 1);
      parseEventLine(line);
    }
  };

  lifecycle = createProcessLifecycle(child, {
    timeoutMs: timeout,
    signal,
    stdinData: task,
    drainGraceMs,
    killGraceMs,
    onStdout: handleChunk,
    onStderr: () => {},
  });

  await lifecycle.done;
  if (buffer.trim()) parseEventLine(buffer);
  buffer = "";
  const summary = lifecycle.snapshot();


  const result = resultFor(summary);
  return result;
}
