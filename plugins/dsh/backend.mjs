// One internal executor per turn. The Codex-facing server only receives a short result.
import { existsSync, writeFileSync, renameSync } from "node:fs";
import { join, dirname } from "node:path";
import { runHeadless, VERSION } from "./vendor/src/core.mjs";
import { recordAndAppend } from "./vendor/src/ledger.mjs";

process.umask(0o077);
if (process.argv[2] === "--check") {
  console.log(VERSION);
  process.exit(0);
}
const root = dirname(process.cwd());
let input = "";
process.stdin.setEncoding("utf8");
for await (const part of process.stdin) input += part;
const request = JSON.parse(input);
const { model, session, task, limit, timeout, cli, patch, textOnly } = request;
const controller = new AbortController();
const stop = (why) => controller.abort(why);
const cancelled = () => existsSync(join(root, "cancel"));
let active = performance.now();
const timer = setInterval(() => {
  if (cancelled()) stop("cancelled");
  else if (performance.now() - active >= request.idle_timeout * 1000) stop("timeout");
}, 200);
timer.unref();
process.once("SIGTERM", () => stop("cancelled"));
let steps = 0, missing = 0, tokens = 0;
const permission = textOnly ? "read-only" : "workspace-write";
const onEvent = (event) => {
  if (event.type !== "status" || event.phase !== "step_end") return;
  steps++;
  active = performance.now();
  const n = event.usage?.totalTokens;
  if (Number.isSafeInteger(n) && n > 0) tokens += n;
  else missing++;
  if (limit !== null && tokens >= limit) stop("budget");
  const file = join(root, "progress.json");
  writeFileSync(file + ".tmp", JSON.stringify({ steps, tokens, missing }));
  renameSync(file + ".tmp", file);
};
if (cancelled()) stop("cancelled");
const result = await runHeadless({
  task, permission, sessionId: session, timeoutSec: timeout, signal: controller.signal,
  dshCli: cli, profilePatch: patch, runsDir: join(root, "runs"), onEvent,
});
clearInterval(timer);
const reason = result.aborted ? controller.signal.reason : result.reason;
const ok = result.ok && reason === "completed" && result.sessionObserved &&
  (!session || session === result.sessionId);
const row = {
  model, backend: "dsh-headless-mcp", steps, missing,
  code: ok ? 0 : result.timedOut || reason === "timeout" ? 124 : result.exitCode || 1,
  reason: result.ok && !ok && reason === "completed" ? "session-mismatch" : reason || "incomplete",
  seconds: result.wallSeconds, usage: result.usage, session: result.sessionId,
  summary: result.text.slice(0, 400), cleanup: result.cleanupConfirmed, runId: result.runId,
};
process.env.DSH_HEADLESS_LEDGER = join(root, "ledger.jsonl");
delete process.env.DSH_HEADLESS_LOG_TASKS;
recordAndAppend({
  client: { name: "codex-dsh", version: "0.11.5" },
  tool: "dsh_execute", task, cwd: process.cwd(), permission,
  result: { ...result, ok, reason: row.reason }, extra: { model, steps, missing },
});
console.log(JSON.stringify(row));
