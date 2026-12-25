<h1 align="center"><img src="docs/images/quality-first.jpg" width="100%" alt="Quality First · AI code verification"></h1>

<p align="center"><strong>Give your coding agent a way to prove the fix.</strong></p>
<p align="center">Set the standard with your first working feature.<br>Before you ship, check what the user actually gets.</p>

<p align="center"><a href="https://github.com/Junliu1066/quality-first/releases/download/qf2-preview-5005ca13d8db/Quality-First-skill-1.1.0-rc.1-5005ca13d8db.zip"><strong>Download the skill ↓</strong></a>　 ·　 <a href="#try-the-demo">Run the demo</a>　 ·　 <a href="https://github.com/Junliu1066/quality-first/blob/qf2-preview-5005ca13d8db/skills/quality-first/adapters/README.md">Setup</a>　 ·　 <a href="README.md">中文</a></p>

## Four green runs. Why does the user still see stale data?

Change a quantity from `4` to `0`. Save it. Open it again. Both versions pass four rounds of project tests. Both store `0`. **Only the last step tells them apart.**

![Both versions save zero. Reopening shows four before the fix and zero after it.](docs/images/readback.svg)

The culprit is `current or previous`. A valid zero falls back to the old value. The test checks `4 → 4`, so even a function that always returns the old value passes.

The [demo](behavior_demo.py) goes one step further. **It puts the bug back in a disposable copy.** The original test stays green. An independent read catches the error. The neighboring record still holds `6`, and the unauthorized write never lands.

Now you know which regression test to keep: **change a nonzero value to zero, close the view, and reopen it.**

## Give the next agent your project's judgment

**Set a standard from real code.** Inventory needs the latest quantity. A signed contract needs the price at signing. Ask your agent to compare the code, tests, and [engineering library](https://github.com/Junliu1066/quality-first/blob/qf2-preview-5005ca13d8db/skills/quality-first/references/experience.md), then draft a [one-page standard](https://github.com/Junliu1066/quality-first/blob/qf2-preview-5005ca13d8db/skills/quality-first/references/QUALITY.md) with an example and a counterexample for your approval.

**Call for a review when you need one.** The UI blocks a refund. Can a bulk import still change the ledger? Two branches pass alone. Can they charge a customer twice together?

**Verify delivery.** Trace the action to the write and read it back through another entry point. Ask for steps, observed results, and gaps. Save the lessons worth keeping in [project notes](https://github.com/Junliu1066/quality-first/blob/qf2-preview-5005ca13d8db/skills/quality-first/references/PROJECT-NOTES.md) for the next agent.

## Try it on your last change

Unzip the [2.0 preview](https://github.com/Junliu1066/quality-first/releases/tag/qf2-preview-5005ca13d8db) and point your agent at `quality-first/SKILL.md`. Keep your current model and test tools. No extra key or background service. Paste this:

> Use Quality First for a read-only review. If the key fix had no effect, which user action would expose it first? Run that check, then try one neighboring feature and one action that should be denied. Give me steps, expected and observed results, and a separate list of what you couldn't run. Don't edit the code.

<details>
<summary><strong>Compare the two runs: what did the original test miss?</strong></summary>

| Check | Faulty version | Fixed version |
|---|---|---|
| Run the project suite | Four green runs | Four green runs |
| Save `0` and read the database independently | `0` | `0` |
| Read through the application and reopen | `4` both times | `0` both times |
| Check a neighboring record | Still `6` | Still `6` |
| Attempt a write without permission | No writes | No writes |

</details>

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

<details>
<summary><strong>CLI review, report fields and more experiments</strong></summary>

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

</details>

## License

**Source available, not open source.** Individuals may privately run and modify this version for personal noncommercial study, research and experimentation. Organizational use, commercial AI training or services, paid work and redistribution require separate prior written permission. See the [binding Chinese terms](LICENSE). Please share the [original repository link](https://github.com/Junliu1066/quality-first). [Earlier releases](https://github.com/Junliu1066/quality-first/releases) retain their respective licenses; prior MIT grants are unaffected.
