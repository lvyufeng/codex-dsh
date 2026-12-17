# Verification and measurements

These are version-specific trials on a development host. The dispatch measurements omit planning and final integration. No end-to-end savings target is claimed.

## Verification for 0.3.0

The user-level installation is shared by local sessions. The plugin source, manifest, tests and state directory have no project-specific dependency.

Offline coverage includes current files and Git revisions, isolated snapshots across two projects with identical file names, missing and mismatched paths, immutable context, pytest and Node checks, creation patches, backend selection, cancellation, accounting, budgets and session continuation. The MCP smoke suite uses the installed transport with disposable project fixtures and a fake DSH executable for model calls.

On 2026-12-16 a live Flash run in a non-Git JavaScript directory reproduced two failures among three tests, fixed the minute padding in one turn and passed all three. The patch passed git apply --check and the original file was unchanged. The reported DSH count was 8,452 tokens. An independent read-only inspection of the delegation skill returned the requested setting and file location in one call with 4,643 reported DSH tokens. No extra Codex session was started. Neither result measures the percentage of primary-model tokens saved.

## Astra call reduction in 0.4.0

The 2026-12-16 devbox experiment used the existing Astra conversation and CLI fallback. Both example inputs were fixed, one Python minute-padding change and one Node bounds check. The comparison ends when the main session has the complete patch and the independent test result. The same seven tests passed in all three variants. All six candidate patches passed git apply --check.

| Path | Astra requests | Uncached input plus output | Including cached input |
|---|---:|---:|---:|
| 0.3.1, submit and fetch each patch separately | 4 | 844 | 1,588,581 |
| Intermediate build with individual inline returns | 2 | 649 | 794,391 |
| 0.4.0, one batch with compact inline returns | 1 | 266 | 411,044 |

The batch reduced requests by 75%, uncached input plus output by 68.48%, and aggregate tokens including cache reads by 74.13%. The latter reflects a large existing context. The uncached measure covers 17 tokens for the batch tool invocation plus 249 uncached tokens in the next request. The baseline used 124 invocation tokens and 720 uncached input tokens across the corresponding four returns.

Each tool interaction is attributed the output of the call-generating response and the input of the first response that consumed its return. Uncached input subtracts cached_input_tokens. Reasoning is already included in output. Attribution includes tool framing and some conversation overhead. It excludes creating the shared task definitions, implementation, planning, report writing, final integration and DSH usage. The commands were preconfigured for all variants and the original version used separate calls. Two small jobs with one run per path do not demonstrate a persistent 70% reduction on production workloads. No background notification or fresh Codex session was used.

## Codex-directed ACP swarm in 0.5.0

On 2026-12-16 the devbox test used the same Astra session and the local CLI with preconfigured inputs. Two DSH Flash workers fixed integer multiplication in separate Python files. A third checked the results for negative and zero inputs. A shared pytest fixture went from zero to two passing tests in each variant. The separate path combined the patches locally before verification and inspection. Both swarm patches were byte-identical and passed git apply --check. A follow-up to a separate three-member job reused all three ACP session IDs.

| Dispatch and result collection | Astra requests | Uncached input | Output | Sum | Savings |
|---|---:|---:|---:|---:|---:|
| Separate edits and inspection | 3 | 350 | 57 | 407 | baseline |
| One staged swarm with a review summary | 1 | 205 | 19 | 224 | 45.0% |
| One swarm with independent criteria and a short verdict | 1 | 152 | 17 | 169 | 58.5% |

The input measurements use the consuming turn minus cached input. The separate calls consumed 109, 107 and 134 uncached tokens. The output measurements use the response issuing each call. The main conversation continued between measurements. This small, single-run comparison omits DSH usage, planning, preparation of the fixture and plan, final acceptance and integration. It measures dispatch and collection overhead. Both sides used ACP, so the comparison does not isolate the effect of changing transport or establish 70% end-to-end savings.

A second live example exercised the review loop. A test for exact halving of large integers would accept the first patch using floor division. The independent reviewer caught that halving -3 should truncate to -1 and requested a correction from the owner. Both DSH sessions resumed under one Codex submission. The final patch passed the large-integer test and a separate check on all 201 integers from -100 through 100. The original proposal matched 151 of them.

The offline suite covers ACP route checks, resume, permission refusal, notification filtering, timeout cancellation, disjoint writes, staged visibility, read-only reviewers, scope violations, ambiguous verdicts, targeted retries and preserving unrelated members. The installed MCP smoke test exercises seven tools with headless and direct fixtures.

A separate live call through the installed MCP server created three distinct ACP sessions, returned the full small diff with a PASS verdict and two passing tests, and passed git apply --check.

## Native tool availability in 0.5.1

On devbox with Codex 0.177.3 the plugin catalog listed seven DSH tools. Nine of ten loaded threads lacked the server and one retained six tools. A plain MCP reload refreshed only the thread that already knew the plugin. A tool call in the current thread initially returned an unknown server error.

Registering the user-level server through config/batchWrite with reloadUserConfig enabled and refreshing MCP made all ten loaded threads report one connected DSH server with seven tools each. The live model received the mcp__dsh namespace and called dsh_swarm with two ACP members. Following installation, the model called dsh_submit and dsh_result through the native interface. The server inventory still showed seven tools in every loaded thread. No other thread received a test prompt. Runtime availability and actual use by other models are distinct measurements.

The 80 offline tests include idempotent registration, preserving unrelated settings, rejecting conflicting registrations, migrating the old CLI fallback instruction and rejecting shell jobs in a Codex thread.

## Named ACP teams and scheduling in 0.6.1

The devbox trial on 2026-12-16 used native MCP calls. The first three-member job supplied a distinct color to each member. The next job provided no colors. All three resumed and one obtained another member's color through a peer question. The result reported three resumed sessions, one exchange and five pool hits. A later job following the MCP host upgrade recovered all three original colors, demonstrating that session history can outlive a connection.

Two file jobs used the same named writers and an independent reviewer. The second writer depended on the first. Both jobs started from the original files and improved the same test result from zero to two passes. The second job changed multiplier placement, resumed two writers, reused two connections and received a fresh review. In a separate negotiation the formatter countered a hexadecimal proposal with decimal output. The caller accepted 16. An initial formatting rejection of AGREED with a colon was reproduced, corrected and covered by a regression test.

The offline suite includes a dependency branch that runs before an unrelated blocked member finishes, cycle rejection, peer write rejection, owner and dependent retry, workspace and scope separation, busy team rejection, stale job detection, reset, different worker processes sharing a connection, cancellation while queued and idle retirement. These checks establish behavior. They do not measure a new percentage of Astra savings.

## Project isolation, dashboard and Max in 0.7.1

The 2026-12-16 devbox trial used a synthetic Git project. Only two selected pricing modules were visible to the writers. The frozen project included the importing receipt module, local Makefile and separate regression suite. One network-isolated Make target and three tests improved from 1/4 to 4/4. A follow-up refreshed the same detached checkout and retained the four passing checks. A separate pytest invocation in that worktree passed all three cases. The original repository stayed clean and the build marker stayed out of both checkouts.

Flash and M4 both advertised the max option. A two-model batch and its two continuations returned four confirmed Max selections. The three-member project job and revision confirmed six of six ACP turns with three connection reuses on the revision. A further mixed swarm used one Flash writer, one M4 writer and an M4 reviewer. All three confirmed Max and the regression suite went from 0/2 to 2/2. Catalog and wire tests reject a missing Max option, a lower wire mapping and a lower effective setting. ACP confirms the session configuration, not the provider's internal computation.

The native dashboard tool returned a local HTML path. Chromium verified search, type and result filters, dependency edges, model and effort labels, one explicit follow-up, zero automatic retries and desktop and 375-pixel layouts. The narrow layout had no horizontal page overflow. The dashboard tests cover missing and malformed history, data minimization, script escaping and JavaScript syntax.

## Automatic verification and bounded recovery in 0.8.0

A native batch of three synthetic tasks used the default wait and omitted test paths. Flash edited a Python module. Its automatically matched pytest suite went from one of three passes to three of three. M4 edited a CommonJS module and both discovered Node tests went from failing to passing. A new Markdown file received a blind review and retained unverified status. The local dashboard recorded Max and a configured 96,000-token output limit on both models. This measures configuration and behavior, not the provider's effective hard limit.

Offline coverage includes explicitly truncated responses with partial edits, preserving a completed peer, rejected session changes, no replay on timeout or cancellation, duplicate metering events, ambiguous tests and symlinks. The eight MCP tool descriptions dropped from 1,611 to 510 characters. The change in description length does not measure total model input or establish a savings percentage.

## Compact metadata and session attribution in 0.8.2

The sum of the eight MCP tools' input and output JSON schemas decreased from 5,539 to 3,661 characters using the same serializer. The native server retains type constraints, required fields, enums and the structured result. This is a schema measurement. It does not measure prompt caching or model token savings.

A live create-only request for a new Python module discovered a preexisting test module. The baseline could not import the missing module. All three tests passed after the candidate was generated and the result recorded an unknown baseline. A separate development swarm encountered an ACP prompt error and was taken over by the main session. Its cause was unavailable in the old error format. The new adapter reports bounded error categories without echoing provider responses.

The dashboard was checked in a browser with separate all-session and other-session views. Synthetic rollouts cover delayed tool results, helper dispatch, duplicate usage events, illustrative source snippets, and partial task windows. The monitoring thread is excluded only from the other-session view. No end-to-end savings rate has been established.

## Delegation and review in 0.9.0

A live Codex client listed both plugin hooks as trusted after explicit owner approval. The first recognized direct write in a turn already in progress was denied once. Its earlier delegation predated activation. Packaged command tests exercise opt-out, turn isolation, one-shot denial and successful pass-through after native dispatch attempts. This checks routing behavior, not long-term adoption.

On a generated 64-line test file, the older patch excerpt required three native MCP reads totaling 3,464 serialized characters. The review source returned the complete diff in one read of 3,082 characters. The main session independently ran the tests. A separate Swarm development job encountered a prompt failure and required takeover. Neither the read count nor the response length estimates end-to-end Astra tokens.

## Cache measurements and independent checks in 0.10.0

A synthetic rollout with a prior turn outside the reporting window, duplicate usage events, a warm request and a short uncached request verifies the long-request and cross-turn counters. The counters cover measured input and cached input. A low hit rate alone cannot identify the provider's retention policy.

One native MCP batch ran three isolated tasks, each with a confirmed Max setting. Flash created a Python function without an existing test and passed three independent examples. M4 edited a nested module in explicit edit mode. Discovery found the mirrored pytest file under tests/unit and the score improved from one to three of three. Flash created a function and two tests in the same patch. Both ran successfully and the patch retained unverified status. The examples are synthetic. They do not estimate production verification rates.

An earlier development run found a companion module whose imports were unavailable inside the selected snapshot. The runner escalated that job. Offline tests cover imports from selected subdirectories, frozen examples during retry, standalone patch tests, invalid contracts, and the static-only mode. Selected snapshots may still lack project dependencies. Supply appropriate context or use project isolation when needed.

## Dispatch diagnostics and standalone programs in 0.11.0

The in-process MCP host returned structured hints for empty inspection scope, an invalid mode and a shell command supplied in the test field. Rollout fixtures distinguish an explicitly rejected attempt, an output without an ID and a linked job. A simulated low-hit request after an idle interval verifies the separate counter. These observations cannot establish the cause of a cache miss or a token savings rate.

A live native batch used two isolated examples. Flash corrected a C function and the automatically matched C harness went from zero of one to one of one. M4 created a Java program without an initial source and passed both independent standard input and output cases. Offline checks exercise a packaged Java assertion harness, deliberate wrong answers, retry, compile-only handling and rejection of a compile error as evidence of a failing repair baseline.
