# Source and local adaptations

Selected MIT-licensed source files from [Stormlittleliu/dsh-headless-mcp](https://github.com/Stormlittleliu/dsh-headless-mcp/tree/ceb6d324cf04e48bfa5b55f17f4eb77b05a299af), version 0.2.7, commit ceb6d324cf04e48bfa5b55f17f4eb77b05a299af. See LICENSE.

The lifecycle, ledger and Windows shell modules are unmodified. core.mjs retains the headless executor and its supporting functions. This Linux adapter requires a local CLI and an explicit profile patch, uses DSH-managed authentication, disables interactive approval, forwards per-step accounting and omits raw prompt, event and response files. Removed unrelated plan, shell, auth, bootstrap and diagnostics entry points. Review upstream changes and re-run transport tests before refreshing these sources.
