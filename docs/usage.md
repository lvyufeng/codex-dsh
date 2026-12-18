# Using codex-dsh

[Installation](installation.md) · [Project workspaces](#project-workspaces-and-local-builds) · [Named teams](#named-members-and-dependencies) · [Dashboard](#local-dashboard) · [Terminal examples](#terminal-examples)

Codex calls native MCP tools. Use the same main conversation to plan, dispatch and review work. File requests take an absolute workspace and paths relative to it. Text requests need only a task.

## Tool reference

| Tool | When to use it |
| --- | --- |
| `dsh_submit` | Send a single text, inspection, edit or repair request. |
| `dsh_batch` | Submit up to four independent jobs with separate snapshots. |
| `dsh_swarm` | Coordinate a shared goal with two to four members, including an optional blind reviewer. |
| `dsh_result` | Collect one job or a list of up to eight IDs without starting another model. |
| `dsh_evidence` | Retrieve a bounded patch, test or diagnostic excerpt from a completed edit. |
| `dsh_followup` | Continue a successful job within its original file scope and remaining turn budget. |
| `dsh_cancel` | Request cancellation. Confirm the resulting state before retrying. |
| `dsh_dashboard` | Refresh the local HTML report and return its path. |

### Example inspection

```json
{
  "task": "Explain how the plugin discovers the working directory.",
  "mode": "inspect",
  "workspace": "/absolute/path/to/codex-dsh",
  "files": ["plugins/dsh/projects.py"]
}
```

## Modes and boundaries

| Inputs to dsh_submit | Execution | Result |
|---|---|---|
| task only | Plain text, no workspace tools | Short answer |
| mode inspect and files | Read selected files without edits | Short analysis |
| files or create, no explicit test | Match local companion tests or request an independent ACP review when eligible | Test result or unverified patch |
| files and test | Reproduce a failing check, edit, retest and retry up to twice | Review, blocked or escalation |

With WORKTREE (default), inputs are snapshotted from the current files on disk, including selected uncommitted files. Git is optional. For committed snapshots set base to a Git revision and use the repository root. All selected paths are relative. Use context for additional worker-visible, read-only references and support for verifier-only dependencies. Select up to 40 distinct files and 2 MiB of approved UTF-8 sources, documentation or diagnostics. Path checks reject symlinks and common private names. Content classification and permission to share remain the supervisor's responsibility.

Automatic verification supports pytest, Node's built-in test runner and standalone C and Java programs on Linux. The select expression applies to pytest. Tests run under Bubblewrap without network access against a fresh copy including the frozen verifier inputs. Use edit for other languages and verification methods. Only an explicit project build target runs Make. Jobs do not install dependencies or publish changes.

### Automatic verification

For Python checks on WORKTREE snapshots, the verifier follows static imports from selected files, including companion tests. It looks in the workspace root, src and the importing file's directory, with a 200-probe ceiling and the existing snapshot size and file limits. Discovered modules stay outside the worker directory. Ambiguous locations, symlinks and unsupported paths are skipped. Use explicit support for dynamic imports or isolation=project for larger trees. No dependencies are downloaded.

When Python tests are editable, the verifier runs the original suite against the candidate in a separate sandbox before accepting changed tests. Original regressions and patch-supplied checks are reported separately. Neither alone earns independent review status. For new code supply independent examples based on the requirements, even when delegating test creation. Selected import and interface errors during test collection can trigger same-session repairs with a fixed error category and no raw traceback. Repeated diagnostics and the existing round cap still stop retries.

For auto and explicit edit jobs on working files without a supplied test or Make target, the plugin looks for up to six unambiguous companion tests. Examples include `tests/test_money.py` for `money.py` and `price.test.js` for `price.js`. Discovery uses a fixed set of sibling and test directories. Ambiguous filenames, links, mixed test runtimes and files outside the selection budget are skipped. A discovered check can start green. When a new module prevents test collection before creation, auto mode reruns the frozen tests on the candidate. A result such as `?->3/3` means the baseline was unavailable. Explicit repair mode still requires a reproduced failure. The response identifies the matched tests. The local runner keeps these files out of the worker directory and sends counts instead of raw companion-test failures. A passing companion suite covers only the tests named in the result.

If no test is matched, unmetered ACP auto jobs with one to three stage-one writers and no reviewer add an independent blind reviewer. Explicit review criteria remain preferable. A reviewer PASS alone leaves the job unverified. Use an explicit test for repairs. In 0.10.0, `mode="edit"` also discovers tests. To skip executable tests and automatic review on dsh_submit, use `mode="patch"`. Static checks still run. Never use automatic verification with untrusted code.

### Independent examples and patch-supplied tests

When the task specifies the expected behavior of a synchronous Python function, Codex can give `dsh_submit`, a batch item or `dsh_swarm` up to 16 examples. Each entry names a selected Python file, public function, positional arguments and expected JSON result. Use a trusted workspace. Include edge cases that follow from the requirements.

```json
{
  "task": "Implement triple(n) for all integers.",
  "workspace": "/absolute/path/to/project",
  "create": ["triple.py"],
  "examples": [["triple.py", "triple", [-2], -6], ["triple.py", "triple", [0], 0]]
}
```

The runner materializes examples only inside the isolated verifier, alongside any selected Python tests. Tests use JSON serialization with sorted keys for exact comparison. Use edit mode for an explicit Python test with examples. Examples are limited to 8,192 serialized characters and cannot be combined with a test selector or Make target. Repairs continue to require a reproduced failure. Failed example checks return counts without exposing private cases. When every failure maps to one Python file, the swarm retries its owner and dependents, including the blind reviewer. The complete suite runs again. Never infer expected values from a candidate.

Discovery checks exact filenames including mirrored `src` paths, `test/`, `tests/unit/` and JS test extensions. For Python auto checks, the verifier adds the snapshot's src and selected module directories to its import path. It does not read missing dependencies from the live workspace.

When no independent check is available, up to six changed pytest or Node test files of one runtime can run inside the verifier. A passing result appears as `self_tests` with status `unverified`. It cannot establish independent acceptance. Markdown edits receive a static check for unclosed top-level fenced blocks. Review prose and links separately.

### Long documents and repeated transforms

Text requests return short advice. For approved material, use `create` to deliver complete sections. For restricted material, keep every private input local. Ask for a generator using synthetic examples, review the complete diff and validate the generator before running it locally.

A sample `dsh_submit` request uses only synthetic inputs.

```json
{
  "task": "Create report_sections.py. sections(rows) returns Markdown for [name, count] rows. Use a level-two heading for each name, a blank line and a Count line ending in a newline. Separate sections with an extra newline. Preserve order and repeated names. Empty input returns an empty string.",
  "workspace": "/absolute/path/to/report",
  "create": ["report_sections.py"],
  "examples": [
    ["report_sections.py", "sections", [[]], ""],
    ["report_sections.py", "sections", [[["A", 0], ["A", 7]]], "## A\n\nCount: 0\n\n## A\n\nCount: 7\n"]
  ]
}
```

Batch independent reads, retain the results locally and render groups of edits together. During iteration surface diagnostics and changed previews. Check the complete final content and layout independently. The generator checks alone cannot establish final accuracy.

### Standalone Java and C

On Linux, use one frozen C test with a main function returning zero on success or one Java test class with a main method. Java runs with assertions enabled. Discovery recognizes `test_value.c`, `value_test.c`, `ValueTest.java` and mirrored Maven source and test paths. Use selected support files for required source dependencies. Ambiguous or mixed test runtimes are skipped. The runner does not resolve Maven dependencies or launch JUnit.

For a program with a main entry point, specify up to four exact stdin and stdout cases in an edit without a separate test. Include the final newline when expected.

```json
{
  "workspace": "/absolute/project",
  "mode": "edit",
  "task": "Double one input integer and print the result with a newline.",
  "create": ["Main.java"],
  "examples": [["Main.java", "main", ["-4\n"], "-8\n"], ["Main.java", "main", ["0\n"], "0\n"]]
}
```

A standalone check runs in an isolated snapshot with fixed compiler arguments. C uses GCC with C11. Java uses javac with annotation processing disabled. Use a trusted local JDK or the optional [pinned local image](installation.md#java-verifier). Compilation alone, missing compilers and patch-supplied tests cannot earn independent review status. Without a test the runner checks C syntax or Java compilation where possible. A missing dependency can require additional context. Use `mode="patch"` to disable executable checks.

### Correcting a rejected dispatch

For inspect mode select nonempty relative files or context, and omit test. For text alone supply a task. A native submission can report `status="invalid"` with a short corrective hint. Supply a single test filename, never a command. On an unknown status, check whether a job already started before retrying. A missing result does not prove a worker failed.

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

### Optional Astra accounting

The device owner can enable the rolling hour panel by creating the empty marker `~/.config/codex-dsh/astra-metrics`. It is disabled by default. The dashboard reads local Codex primary Astra rollout files through the read-only state index. It persists only aggregate counts in the report and in `astra-hour.json` beside it. Remove the marker and refresh the dashboard to hide the panel. Remove the aggregate file separately if no longer needed.

The panel separates attempts, calls linked to submitted jobs, explicitly invalid inputs and final outputs with no job ID. Counts can differ for batches, hidden results and jobs outside the window. The confirmed-turn mean uses complete turns with a linked submission, including any subsequent takeover cost. It does not establish successful delivery. Long-idle low hits count first requests at least an hour after an observed prior completion. Compaction counts come from local history events.

The panel flags requests with at least 65,536 input tokens and at most 10% cached input. It counts a low-hit first request separately when a previous completed turn and the subsequent turn start are both visible. The numbers describe observed usage. They cannot establish eviction, billing or savings. The code patch denominator includes review and unverified candidates, excluding documentation-only changes. Patch-supplied tests are displayed separately.

The panel sums uncached input plus output across active main sessions, including the one viewing it. Cached input appears separately. Reasoning tokens are already part of output. Dispatch share counts tool-call records with at least one directly detectable submit, batch or swarm call divided by all tool-call records. The tracker filters common string and comment examples, matches helper results against recent job IDs and submission times and carries dispatch context across Code Mode waits. Calls grouped in a single record count once. Detection remains approximate. Helpers without visible job IDs may be missed. Mixed tool results may contribute unrelated characters to the discovery volume.

The HTML view displays anonymous session rows sorted by uncached input plus output. To exclude a monitoring thread from the default view, place the lowercase SHA-256 digest of that thread ID alone in the marker file. The all-sessions view remains available. The report stores no raw thread IDs or conversation text. The dashboard refreshes while an opted-in MCP host is active, including periods without new jobs. Counts for the last hour cover primary sessions. Job outcomes are host-wide across the recent 100 jobs and include the monitor.

A complete turn must have both start and completion events within the reporting window. Post-result usage starts at the last matched terminal result in such a turn. It includes consuming the result, verification and any subsequent work. The text-only subtotal covers turns whose last linked result contains only known text jobs. Low-hit input is a subset of uncached input. A short wait is a Code Mode wait under ten seconds. These metrics can help identify orchestration overhead. They cannot establish that subsequent work was redundant.

The panel indicates partial reads when the 64-thread, 32 MiB per file or 128 MiB total scan bounds exclude relevant history. It cannot establish acceptance, a per-task baseline or savings by itself.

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

Use dsh_batch for one to four independent assignments. Supply items in dsh_submit format and a shared wait_seconds. The standalone CLI accepts the JSON array directly. Each assignment uses a separate snapshot and returns a result in input order. Never submit overlapping edits for automatic integration.

```sh
printf '%s' '[{"task":"Summarize the interface","mode":"inspect","files":["api.py"]},{"task":"Improve the examples","files":["README.md"]}]' | codex-dsh batch
```

By default dsh_swarm, dsh_batch, dsh_result, dsh_submit and dsh_followup wait locally for up to 2,460 seconds, with a configured MCP timeout of 2,520 seconds. For background execution pass wait_seconds=0 or --wait 0. Collect up to eight IDs with one dsh_result. Keep the original ID on interruption. This is blocking or explicit collection, with no unsolicited turn injection. dsh_followup reuses the original scope and session, including for successful patches. Previous patches are preserved under numbered names. A failed revision leaves the previous candidate.patch intact.

Edits run available Python, JSON, Bash and JavaScript syntax checks locally. Parser failures and failing tests return directly to DSH. An edit can include a test with a green baseline. Repairs still require a failing baseline. An unverified status means no independent test passed. Patches up to 1,000 bytes are returned inline in full. Larger changes return a summary. The default results omit worker usage. Detailed usage remains local. For a large candidate, call `dsh_evidence({job,source:"review"})` and inspect `text`. Pass the returned `next` as `offset` until null. Pages contain up to 12,000 decoded characters, including complete context and line endings. Finish reading before requesting revisions. Only review and unverified candidates are available in this mode. The patch, test and failure sources return short line excerpts. Use match for literal filtering and offset with the returned next value. dsh_cancel requests cancellation of a pending job. Always confirm the terminal status.

Jobs live under ~/.local/state/codex-dsh/jobs/JOB_ID. Review candidate.patch in the intended workspace. Check for concurrent edits and run git apply --check where applicable. Integrate only after independent review. DSH maintains its own session history. The adapter stores source snapshots, job data and compact results outside projects. Neither model output nor passing unit tests guarantee correctness.

## Backends and cost controls

Codex uses native MCP. The serve command is the stdio transport entry point. The default auto route prefers DSH ACP v1 when a local ACP profile exists and no DSH budget is set. The MCP host leases an exclusive ACP stdio connection for each turn. A saved session resumes by ID. The client checks the selected provider and model, declines permission prompts and discards reasoning content. CODEX_DSH_BACKEND=acp requires ACP. The [pinned headless adapter](../plugins/dsh/vendor/NOTICE.md) and direct CLI remain available as headless and direct. A resumed job retains its original backend. ACP occupancy does not measure billed tokens. ACP and swarm jobs require an unset or zero DSH budget. An ambiguous execution is never automatically replayed for comparison. A job permits three rounds including retries. Each member turn has a hard execution limit of 1,800 seconds. ACP pool admission has a separate 600-second limit. Meaningful ACP activity resets the 600-second idle timer. Direct and headless adapters use completed steps as progress. The request output cap follows the local provider default, reduced by any lower per-model limit or CODEX_DSH_MAX_OUTPUT_TOKENS override. Without a route default it uses 32,768. Explicit truncation can continue in the original session within the three-round limit. After a local execution timeout, an eligible ACP worker can continue once on a new connection with its original session, model, Max effort and isolated files. This requires confirmed cleanup and counts toward the same three-round limit. Cancellation, queue expiry and uncertain transport failures stop without replay. No DSH token cap is imposed by default. A positive CODEX_DSH_TOKEN_BUDGET optionally stops work at step boundaries. A step may overshoot. Partial usage indicates incomplete accounting.

The summary and targeted excerpts reduce data returned to the primary chat. They do not measure primary model usage. Run python3 -B plugins/dsh/digest.py for DSH statistics. Compare equal-quality results and include unsuccessful attempts, cache reads and integration work before estimating savings.

## Verification and recovery in 0.11.5

For a Bash script, pass a frozen harness such as `test="tests/test_tool.sh"`. The harness can define mock functions before sourcing the selected script. For exact output use `examples=[["tool.sh","main",["42\n"],"42\n"]]`. Runs use the isolated verifier. A nonzero exit fails the check. A missing runtime or command can make the check inconclusive.

For a single JSON file, use a frozen `test="settings.schema.json"` with the local jsonschema library. External schema references are disabled. Unique companion tests and sibling schemas can be discovered automatically. Static checks, patch-supplied tests and blind reviews alone do not establish independent behavioral correctness.

On a failed frozen example, a worker receives a case number and bounded mismatch details instead of raw arguments and output. When a Python module is unambiguously present in the snapshot, the verifier can retry collection with its parent on the import path. Recovery never downloads dependencies. Unresolved environment errors require local investigation. The three-turn limit and Max reasoning requirement still apply.

## Terminal examples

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
