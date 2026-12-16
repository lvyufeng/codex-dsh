# Codex DSH Worker

Delegate bounded work from any local Codex chat. The current chat decides what to delegate, receives a short result and checks only the evidence it needs. Eight native tools are registered in user settings under mcp_servers.dsh. The plugin supplies delegation instructions. No project configuration is required.

Octopus DeepSeek-V4.1-Flash and MiniMax M4 both use Max reasoning. Codex directs the work and retains final acceptance. Use Flash for mechanical tasks, parallel Flash writers for multi-file work and mixed M4 and Flash roles for difficult bugs. Keep work local when delegation plus acceptance costs more Astra tokens or when takeover is necessary. Sessions start fresh by default. Related swarm jobs can opt into named member history. Input and inference are billable. Delegate work with substantial reading or implementation, keep simple tasks local and never send credentials, private information or unauthorized material.

## Quick start

Ask Codex to have DSH review selected files, edit a document or fix a reproducible test. For MCP, specify the current absolute workspace for each file task. A blocking submission normally returns the final result in one tool call.

```json
{
  "task": "Identify where the result cache is invalidated. Cite the relevant lines.",
  "mode": "inspect",
  "workspace": "/absolute/path/to/your/project",
  "files": ["src/cache.ts", "src/store.ts"]
}
```

Codex sessions use native MCP tools only. If tools are unavailable, Codex handles the work locally. Shell jobs with CODEX_THREAD_ID set are rejected. The examples below are for manual use outside Codex. The CLI uses the current directory unless --workspace is given. Each example is independent.

```sh
printf 'Summarize the following public release notes in one sentence. ...' | codex-dsh submit
codex-dsh submit --mode inspect --file src/cache.ts --task 'Find invalidation paths'
codex-dsh submit --file README.md --context src/cli.py --task 'Update the CLI examples'
codex-dsh submit --create src/util.rs --task 'Add a small slug helper with unit tests'
codex-dsh submit --file lib.js --test lib.test.js --task 'Fix the rounding regression'
codex-dsh submit --base HEAD --file src/example.py --test tests/test_example.py --select rounding --task 'Fix rounding'
codex-dsh result JOB_ID ANOTHER_JOB_ID
codex-dsh followup JOB_ID --task 'Which callers depend on that behavior?'
codex-dsh evidence JOB_ID patch --match rounding
codex-dsh cancel JOB_ID
```

## Modes and boundaries

| Inputs to dsh_submit | Execution | Result |
|---|---|---|
| task only | Plain text, no workspace tools | Short answer |
| mode inspect and files | Read selected files without edits | Short analysis |
| files or create, no test | Edit isolated copies or create listed files | Unverified candidate patch |
| files and test | Reproduce a failing check, edit, retest and retry up to twice | Review, blocked or escalation |

With WORKTREE (default), inputs are snapshotted from the current files on disk, including selected uncommitted files. Git is optional. For committed snapshots set base to a Git revision and use the repository root. All selected paths are relative. Use context for additional worker-visible, read-only references and support for verifier-only dependencies. Select up to 40 distinct files and 2 MiB of approved UTF-8 sources, documentation or diagnostics. Path checks reject symlinks and common private names. Content classification and permission to share remain the supervisor's responsibility.

Automatic verification supports a pytest file or Node's built-in test runner. The select expression applies to pytest. Tests run under Bubblewrap without network access against a fresh copy including the frozen verifier inputs. Use edit for other languages and verification methods. No automatic builds, environment installation, shared filesystem edits, commits or publishing.

## Project workspaces and local builds

The default `isolation="snapshot"` keeps the small selected-file workflow. Use `isolation="project"` on a Git repository root for a cross-module change. The same options are available on dsh_submit, dsh_swarm and individual batch items.

```json
{
  "task": "Fix cents conversion without breaking receipt totals.",
  "workspace": "/absolute/path/to/price-tools",
  "isolation": "project",
  "members": [{"name": "money", "task": "Correct the conversion", "files": ["pricing/money.py"]}],
  "test": "test_receipt.py",
  "build_target": "check",
  "review": "Check exact integer conversion for zero and refunds.",
  "review_model": "minimax-m4"
}
```

- Project mode freezes eligible Git-tracked source and documentation plus explicitly selected inputs. WORKTREE includes local tracked changes. A commit or ref uses Git blobs. The tree has a 12,000-file and 128 MiB limit. The explicit selection still has a 40-file and 2 MiB limit. Missing files, links, submodules, binary files, LFS pointers, private paths and unsupported extensions are omitted. The result reports the omission count. Projects requiring excluded resources need separate verification.
- Local verification sees the project. DSH sees selected files and context by default. Enable `share_project` only when the entire eligible tree is approved for the model. The selected test and support files stay out of model directories. Verification diagnostics can reach the model. Each writer retains its original path restrictions.
- On Linux, `build_target` takes a single Makefile target. Use only trusted, offline build checks. Bubblewrap creates a network-isolated, memory-backed writable build directory from a frozen source copy. Each build has a 120-second timeout. Pytest or Node checks use a separate clean copy. The check total includes the build when present. Build products are discarded.
- Successful project edits publish a detached Git worktree at `~/.codex/worktrees/dsh-<job>/<repo>` with the candidate applied. The original checkout stays untouched. Follow-ups check for changes before refreshing it. Preserve changes you want before removing a worktree with Git. These are persistent checkouts. No automatic merge or cleanup occurs. Read-only tasks produce no checkout.

## Local dashboard

Call `dsh_dashboard` to refresh the private self-contained report at `~/.local/state/codex-dsh/dashboard.html`. Job events update it automatically. Open that file in a browser to filter the most recent 100 jobs by project, ID, mode and status. The view includes dependency arrows, stage, model, ACP confirmations, session reuse, peer exchanges, checks, automatic rework and supervisor requests. The page requires no listener or remote resources. A copied HTML file shows a snapshot.

The activity log counts explicit follow-up, evidence and cancellation requests. An escalation requests attention. It does not establish that someone intervened. Unknown historical counts appear as a dash. The report omits prompts, answers, session IDs, diffs and raw logs. It includes job IDs, project folder names and member labels. It does not estimate token savings.

## Reasoning and model selection

Use `model` per job or member, and `review_model` for a different blind reviewer. Accepted IDs are `deepseek-v4.1-flash` and `minimax-m4`. Each ACP turn verifies the model route and the advertised Max option. When needed, the client requests Max and checks the returned value before sending a prompt. This also applies on resume and pool reuse. Missing support or a mismatched setting stops that turn. The compatibility adapters set the same Max profile and require an exact catalog mapping. The dashboard distinguishes configured-only routes from ACP-confirmed settings. Neither measurement exposes a provider's internal compute. Codex's own reasoning setting is independent.

## One goal with multiple DSH workers

Codex retains problem analysis, design, ownership assignments and final acceptance. Call `dsh_swarm` with a plan or run `codex-dsh swarm < plan.json`. File tasks require an absolute workspace in MCP. The CLI defaults to the current directory.

```json
{
  "task": "Apply the same integer rounding rule to both conversion paths.",
  "members": [
    {"task": "Update the encoder", "files": ["encode.py"]},
    {"task": "Update the decoder", "files": ["decode.py"]}
  ],
  "review": "Check both paths truncate toward zero for positive, negative and very large integers.",
  "test": "tests/test_conversion.py"
}
```

With `review`, specify one to three writers. Each receives the selected source snapshot in an isolated directory. Writes must stay within the assigned files or create paths. A read-only reviewer sees merged files and Codex criteria without the writers' claims or test diagnostics. A concrete `FIX path | evidence` resumes the owner, affected dependents and reviewer. Unclear verdicts, design choices and scope violations stop the job for Codex. A reviewer PASS is a model assessment. Independent verification still requires a failing baseline and a green rerun for repairs. Review the actual patch before integrating.

Without `review`, specify two to four members, each with a task. Stage 1 runs ready assignments in parallel. Stage 2 reads the merged first-stage files and short reports. Omit files and create for read-only members. Use context for shared inputs. Test and support files stay outside worker directories. Failure diagnostics can reach workers. One followup resumes the same members in their original scopes. A pending job accepts no second prompt. The job directory stores per-member attempts under `team/<number>/`. Cancellation propagates to active members. Results never modify the original workspace.

### Named members and dependencies

For related jobs, give Codex a stable team name and one unique name per member. A member may depend on multiple named members via `after`. In the example, the caller can start as soon as the schema change finishes, even while the independent documentation task is running.

```json
{
  "workspace": "/absolute/path/to/project",
  "team": "records-api",
  "task": "Preserve missing optional fields when records are serialized.",
  "members": [
    {"name": "schema", "task": "Fix serialization", "files": ["schema.py"]},
    {"name": "docs", "task": "Document the contract", "files": ["README.md"]},
    {"name": "caller", "after": ["schema"], "task": "Update the caller", "files": ["client.py"]}
  ],
  "review": "Check omitted keys and explicit nulls independently.",
  "test": "tests/test_records.py"
}
```

- The scheduler checks for unknown names and cycles before dispatch. Each member receives the selected original inputs, transitive prerequisite edits and compact direct prerequisite reports. Independent branches cannot observe partially completed edits. A stage 2 member also depends on every stage 1 member.
- A named member may send one `ASK name | question` or `PROPOSE name | detail` per round. This creates a dependency at runtime. After the recipient finishes its assignment, it answers in its own session. Replies must leave files unchanged. Proposals can be accepted or countered. The proposer must confirm agreement. Ambiguity, cycles, repeated requests and scope changes stop the job for Codex. The local scheduler forwards these messages without involving the main model. Blind reviewers stay outside negotiations.
- Team names use an ASCII letter followed by up to 47 letters, digits, underscores or hyphens. Member names follow the same rule with a 32-character total limit. History is shared by jobs for this local user with the same resolved workspace, team, model, member names, stages, dependencies, selected paths, write roles and review mode. Changes to task text or file contents do not reset that history. The source snapshot is refreshed every job. Use distinct names for unrelated work, branches or trust boundaries.
- Omit `team` for fresh sessions. Set `reset_team` to true to start a new history under the same name. Session IDs expire from reuse after seven idle days. Reset and expiry do not delete underlying DSH history. Only completed jobs with usable results retain IDs. Reuse does not imply Codex acceptance. A busy team rejects simultaneous submissions and only its latest job can receive follow-up. Blind reviewers always start fresh across jobs.
- Each MCP host keeps up to four warm ACP processes and retires them after five idle minutes. The session closes after each turn. An idle process can serve a new session or resume an existing one. Model, permission mode and configuration must match. File tools also require the same isolated working directory. Text sessions have file tools disabled. Timeout, cancellation and uncertain disconnects discard the affected connection without replay.
- Compact metrics, when present, report resumed members, connection pool hits and peer exchanges. They count different events. A peer exchange may require multiple DSH turns. They do not estimate Codex token savings.

The design draws on [acpx flows](https://github.com/openclaw/acpx/blob/main/docs/flows.md) for staged execution, [DSH swarm orchestrator](https://github.com/linkbag/dsh-swarm-orchestrator) for separate builders and reviewers, and [product subagents](https://github.com/shaokeyibb/dsh-plugin-product-subagents) for follow-up sessions. These projects are optional reading. The plugin implements its own local controller.

Use dsh_batch for one to four independent assignments. Supply items in dsh_submit format and a shared wait_seconds. The CLI accepts the JSON array directly. Each assignment uses a separate snapshot and returns a result in input order. Never submit overlapping edits for automatic integration.

```sh
printf '%s' '[{"task":"Summarize the interface","mode":"inspect","files":["api.py"]},{"task":"Improve the examples","files":["README.md"]}]' | codex-dsh batch
```

By default dsh_swarm, dsh_batch, dsh_result, dsh_submit and dsh_followup wait locally for up to 1,080 seconds, with a configured MCP timeout of 1,140 seconds. For background execution pass wait_seconds=0 or --wait 0. Collect up to eight IDs with one dsh_result. Keep the original ID on interruption. This is blocking or explicit collection, with no unsolicited turn injection. dsh_followup reuses the original scope and session, including for successful patches. Previous patches are preserved under numbered names. A failed revision leaves the previous candidate.patch intact.

Edits run available Python, JSON, Bash and JavaScript syntax checks locally. Parser failures and failing tests return directly to DSH. An edit can include a test with a green baseline. Repairs still require a failing baseline. An unverified status means no independent test passed. Patches up to 1,000 bytes are returned inline in full. Larger changes return a summary. The default results omit worker usage. Detailed usage remains local. dsh_evidence reads a bounded patch, test or failure excerpt. Use match for literal filtering and offset with the returned next value. dsh_cancel requests cancellation of a pending job. Always confirm the terminal status.

Jobs live under ~/.local/state/codex-dsh/jobs/JOB_ID. Review candidate.patch in the intended workspace. Check for concurrent edits and run git apply --check where applicable. Integrate only after independent review. DSH maintains its own session history. The adapter stores source snapshots, job data and compact results outside projects. Neither model output nor passing unit tests guarantee correctness.

## Cost controls

Codex uses native MCP. The serve command is the stdio transport entry point. The default auto route prefers DSH ACP v1 when a local ACP profile exists and no DSH budget is set. The MCP host leases an exclusive ACP stdio connection for each turn. A saved session resumes by ID. The client checks the selected provider and model, declines permission prompts and ignores reasoning chunks. CODEX_DSH_BACKEND=acp requires ACP. The [pinned headless adapter](plugins/dsh/vendor/NOTICE.md) and direct CLI remain available as headless and direct. A resumed job retains its original backend. ACP occupancy does not measure billed tokens. ACP and swarm jobs require an unset or zero DSH budget. An ambiguous execution is never automatically replayed for comparison. A job permits three rounds including retries. Each member turn has a 150-second limit. No DSH token cap is imposed by default. A positive CODEX_DSH_TOKEN_BUDGET optionally stops work at step boundaries. A step may overshoot. Partial usage indicates incomplete accounting.

The summary and targeted excerpts reduce data returned to the primary chat. They do not measure primary model usage. Run python3 -B plugins/dsh/digest.py for DSH statistics. Compare equal-quality results and include unsuccessful attempts, cache reads and integration work before estimating savings.

## User-level installation on Linux

Requires Codex CLI, local DSH with a Web profile containing the two Octopus model routes and an existing credential reference, system Python 3.12 with PyYAML, and a Python environment with the MCP 2 SDK. Node 22 runs the pinned executor. Test-backed mode also needs Bubblewrap and an available test runner. Keep the checkout in place.

```sh
CODEX_DSH_MCP_PYTHON=/absolute/path/to/venv/bin/python ./install.sh
codex plugin list -m devbox-local --json
codex mcp get dsh --json
PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 python3 -B -m pytest -q -p no:cacheprovider plugins/dsh test_install.py
"$(cat ~/.config/codex-dsh/mcp-python)" -B smoke.py
```

The installer fingerprints the MCP registration with the plugin version for tool schema refreshes. It registers the local marketplace and plugin, creates a launcher and explicitly registers the user MCP server. Python 3.11+ is required for configuration parsing. For a running Desktop daemon, websocket-client in the MCP environment enables hot reload through the local control socket. Other installations pick up the registration at startup. Conflicting user registrations are preserved. No specific working directory is registered. The smoke tests dispatch only to a mock DSH binary in temporary home directories. To remove both registrations run `codex plugin remove dsh@devbox-local` and `codex mcp remove dsh`.
