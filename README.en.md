# Quality First

### Your AI says it’s fixed. Would the tests fail if you put the bug back?

Quality First is an **acceptance testing skill for coding agents**. Ask your agent to find a user action that exposes the bug, verify the fix, and check what else might have broken.

**[Download the 2.0 preview skill ↓](https://github.com/Junliu1066/quality-first/releases/download/qf2-preview-5005ca13d8db/Quality-First-skill-1.1.0-rc.1-5005ca13d8db.zip)** · [Run the demo](#try-the-demo) · [Release notes](https://github.com/Junliu1066/quality-first/releases/tag/qf2-preview-5005ca13d8db) · [中文](README.md)

Use your existing agent and test suite. No extra model key or background service. [Personal noncommercial study and research only.](LICENSE)

## Four green runs. Two versions. One broken feature.

In [this runnable example](behavior_demo.py), a user changes a quantity from `4` to `0`, saves, closes the view, and opens it again.

**The database says `0`. The user sees `4`.**

| Check | Faulty version | Fixed version |
|---|---|---|
| Run the project suite | Four green runs | Four green runs |
| Save `0` and read the database independently | `0` | `0` |
| Read through the application and reopen | `4` both times | `0` both times |
| Check a neighboring record | Still `6` | Still `6` |
| Attempt a write without permission | No writes | No writes |

The culprit is `current or previous`. A valid zero falls back to the old value. The test reaches that line, but it checks `4 → 4`. Both answers look right.

The demo makes a disposable copy **always return the old value**. The original test still passes. An independent read catches the bug. Now you know exactly which regression case to add: `4 → 0 → reopen`.

## Try it on the change you just made

Unzip the preview, give your agent the entire `quality-first/` directory or point it to `SKILL.md`, then paste this:

> Use Quality First for a read-only review. If the key line of this fix had no effect, which user action would expose it fastest? Check it with our existing tools. Then check one neighboring feature and one action that should be denied. Show steps, expected and actual results, and what you couldn't run. Don't edit the code.

The right answer depends on the project. Inventory should reflect the latest count. A signed contract may have to preserve the original terms. The preview keeps that reasoning in the project so the next agent can find it.

| When | Ask your agent |
|---|---|
| First working feature | Which implementation should we reuse? Draft a one-page standard with an example and a counterexample for my review. |
| Before a merge | Both branches pass alone. Could they charge the customer twice together? |
| Before shipping | The UI blocks the action. Can a bulk import still write the data? |
| When a bug returns | Why did our test miss it? What's the smallest case worth keeping? |

[Preview setup](https://github.com/Junliu1066/quality-first/blob/qf2-preview-5005ca13d8db/skills/quality-first/adapters/README.md) · [Engineering library](https://github.com/Junliu1066/quality-first/blob/qf2-preview-5005ca13d8db/skills/quality-first/references/experience.md) · [Review your project](#review-your-project) · [Read the report](#read-the-report)

## Try the demo

Use Python 3.11+ with SQLite and `/usr/bin/git` (Git 2.38+ recommended) on macOS or Linux. Download the revision containing this page, unpack it, and run from the repository root:

```sh
python3 -IB behavior_demo.py
```

[The demo](behavior_demo.py) creates its own temporary Git repositories and synthetic SQLite databases. It needs no model key or third-party Python packages. Look for these results in the Chinese CLI output:

| Version | Project tests | Business result | Independent control | Project mutation test |
|---|---|---|---|---|
| Faulty | 4 × `MATCH` | `violated` | `distinguished` | `not-run` |
| Fixed | 4 × `MATCH` | `verified` | `distinguished` | `survived` |

`distinguished` means the observer caught the intended fault without breaking the controls. `survived` means the project test reached the mutation but stayed green. Add a case where the two sources disagree. `verified` applies only to the declared scenarios.

The example contract calls for the latest value. A signed archive may need the original version while an editor displays the latest one. You can specify different expectations for each view.

## Review your project

### With a coding assistant

Copy the entire [skills/quality-first](skills/quality-first) directory into a client that supports Agent Skills, or ask your assistant to read [SKILL.md](skills/quality-first/SKILL.md). Try this prompt:

> Use Quality First for a read-only review. Start with the user action. Trace the code that determines the result and find other consumers of the same data. Pick an input that would expose a wrong implementation, a neighboring valid case and a request that must be rejected. Separate what the existing tests caught, what you independently verified and what remains unknown. Don't edit or commit anything.

The assistant interprets requirements, examples and confirmed historical behavior. The tools trace changes, record what ran and compare observations. **Running the CLI alone does not start an AI model or infer your business rules.**

### With the local CLI

Run from a trusted Quality First checkout outside the project. Replace `R` with its absolute path and choose one of these comparisons:

```sh
QF="$PWD/skills/quality-first"
R=/path/to/project

# HEAD versus the worktree, including non-ignored new files
python3 -IB "$QF/pr/review.py" "$R" --worktree --locations

# Two separate source exports, without Git history
python3 -IB "$QF/pr/review.py" /path/to/new --before /path/to/old --json

# Simulate integration in a complete local repository
python3 -IB "$QF/pr/review.py" "$R" --base refs/heads/main --head HEAD --json
```

By default these checks do not fetch, switch branches, modify the index or execute project code. `--locations` reveals eligible relative paths for local inspection. A worktree review is not a staged-object check, and a local ref is not proof of remote freshness. See the [PR guide](skills/quality-first/references/pr.md).

## Read the report

Start with `assessment`, then inspect `obligations`. For example, an observer may verify one rule while a dynamic dependency remains unresolved and the project suite hasn't run:

```json
{
  "business": "verified",
  "engineering": "unknown",
  "execution": "not-run",
  "privacy": "no-signal",
  "outbound": "not-checked"
}
```

The overall result is still `UNVERIFIED`. Likewise, a privacy block is not a business defect.

| Question | Evidence |
|---|---|
| Who could be affected? | `relations` traces upstream and downstream hints per snapshot. `impactLinks` explains why a file entered scope. Neither proves runtime execution. |
| What did the suite exercise? | `obligations[].projectReach` and `missingSites`. Line attribution currently covers the active thread of managed Python test methods. |
| Which action failed? | `business.rules[].differences` identifies the case, step, channel and field. Without independent evidence the business result stays `unknown`. |
| Could the tests detect this fault? | Compare independent `sensitivity` with `projectChallenge`. A failing variant still needs a cause check. |
| Is the risk new? | `findings` separates origin and category. Source references and parameter bindings differ from embedded data. Inspect outgoing bytes separately. |

[Review CLI](skills/quality-first/pr/review.py) exits: `0 SCOPED_CHECK` for completed scoped checks, `1 BLOCK` for a blocker, `2 UNVERIFIED` for missing evidence, `3 STALE` for a changed subject. Blockers can coexist with gaps. No exit code grants permission to merge, publish or share data.

## Turn a lead into a test

| Situation | Next step |
|---|---|
| Two branches pass separately and fail together | Pin a [native inventory](skills/quality-first/references/native.md) and run the base, head and two fresh integration copies. |
| A save succeeds but a view or export is stale | [Find other readers](skills/quality-first/references/discovery.md) and check [visible output, responses and storage](skills/quality-first/references/surfaces.md) separately. |
| A retry, cancellation or reordered action breaks the result | Generate draft cases from an explicit state model with [explore.py](skills/quality-first/pr/explore.py), then [observe each step](skills/quality-first/references/behavior.md). |
| The original tests always pass | Use a [controlled fault](skills/quality-first/references/proof.md) to challenge the same assertion. A startup error doesn't count. |
| The stack is unfamiliar | Read [pinned implementations and tests](skills/quality-first/references/catalog.md) and adapt the [testing method](skills/quality-first/references/learning.md) to your own contract. |

Analysis depth varies across Go, Python, JS/TS, Vue, HTML/CSS and SQL. Java, Kotlin and Swift provide lexical hints about packages, types and calls. These cannot replace compilation, runtime dispatch checks or device testing. See the [cross-stack guide](skills/quality-first/references/stacks.md) and [Android guide](skills/quality-first/references/android.md).

> **Before running code:** `--managed` executes project tests. `--exercise` runs an external observer that can execute the candidate. Use only reviewed code on an isolated, offline, resource-limited worker without credentials. Protect plans and observers outside the candidate. Temporary directories are not sandboxes. `--study` is a separate, opt-in network operation.

## More experiments

Run these from the repository root. The demos deliberately trigger failures; check the controls as well.

| Command | What to look for |
|---|---|
| `python3 -IB stack_demo.py --native` | A zero lost between SQLite, Go, JS and Python. Requires Go and Node; omit `--native` for static analysis. |
| `python3 -IB pr_demo.py` | A type conflict after integration and an unauthorized writer. |
| `python3 -IB live_demo.py` | Browser, API and database checks. Requires Chrome, Node and Playwright. |
| `python3 -IB proof_demo.py` | Duplicate writes, denied requests, cross-tenant effects and unrelated failures. |
| `python3 -ISB skills/quality-first/examples/migration.py` | Zero, null and neighboring records after migration, downgrade and rollback. |
| `python3 -IB assessment.py --demo` | Deliberately mixed predictions illustrate misses, false positives and attribution errors. This is not a benchmark. |
| `python3 -IB verify.py` | Check actual completions against the toolkit's [test inventory](cases.txt). Missing, duplicate or skipped tests cannot pass. |

[Architecture](skills/quality-first/references/architecture.md) · [Optional project memory](skills/quality-first/references/memory.md) · [Privacy and outgoing data](skills/quality-first/references/privacy.md) · [Delivery and rollback](skills/quality-first/references/release.md) · [Repository CI](.github/workflows/quality.yml)

## License

**Source available, not open source.** Individuals may privately run and modify this version for personal noncommercial study, research and experimentation. Organizational use, commercial AI training or services, paid work and redistribution require separate prior written permission. See the [binding Chinese terms](LICENSE). Please share the [original repository link](https://github.com/Junliu1066/quality-first). [Earlier releases](https://github.com/Junliu1066/quality-first/releases) retain their respective licenses; prior MIT grants are unaffected.
