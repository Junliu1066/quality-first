<p align="center"><a href="docs/images/ledger-en.png"><img width="100%" src="docs/images/ledger-en.png" alt="Quality First: No duplicates. One lost order. Tenant A retries and gets one entry. Tenant B uses the same request ID and gets none."></a></p>

<h1 align="center">Quality First</h1>

<p align="center"><strong>Your AI fixed A’s bug. Who checked on B?</strong></p>
<p align="center">An acceptance testing skill for coding agents.<br>Verify the fix, catch collateral damage, and check that denied actions stay denied.</p>

<p align="center"><a href="https://github.com/Junliu1066/quality-first/releases/download/qf2-preview-5005ca13d8db/Quality-First-skill-1.1.0-rc.1-5005ca13d8db.zip"><strong>Get the skill ↓</strong></a> · <a href="#run-it-locally">Demo</a> · <a href="#try-it-on-your-last-fix">Prompt</a> · <a href="README.md">中文</a></p>

## Would you merge this fix?

Tenant A submits a 300¢ order. A network retry leaves two entries in the ledger: 600¢. The fix sounds reasonable: **If we’ve seen this request ID, skip the write.**

Run the retry test again. One entry, 300¢. Green.

Now tenant B places a new 400¢ order. It happens to have the same request ID.

<details>
<summary><strong>Reveal why B’s order never lands</strong></summary>

Request IDs are unique **within a tenant**. Checking the ID alone turns B’s first order into a retry of A’s.

```diff
- WHERE request = :request
+ WHERE tenant = :tenant AND request = :request
```

| Independent ledger read | Request ID alone | Tenant + request ID |
|---|---:|---:|
| A retries the original order | 300¢ | 300¢ |
| B places a new order with the same ID | **0¢** | **400¢** |
| A request without permission | 0 writes | 0 writes |

Both fixes pass A’s retry test. **B’s first order tells them apart.**

This [SQLite demo](proof_demo.py) uses synthetic orders. An [independent observer](examples/observe_order.py) opens a fresh read-only connection after each attempt. It exercises sequential retries, not concurrent transactions or live payments.

</details>

**Next time you fix a bug, ask: whose legitimate action looks most like the one we just blocked?**

## Try it on your last fix

Unzip the [preview skill](https://github.com/Junliu1066/quality-first/releases/tag/qf2-preview-5005ca13d8db), give your agent the whole `quality-first/` directory, and point it at `SKILL.md`. Use your existing model and project tools. No extra API key or background service. [Setup guide →](https://github.com/Junliu1066/quality-first/blob/qf2-preview-5005ca13d8db/skills/quality-first/adapters/README.md)

Pick a bug you just fixed and paste this:

```text
Use Quality First for a read-only review. Don't edit the code.
Find a wrong fix that would still pass the original test.
In isolation, check the original bug, a neighboring workflow
that should still work, and an action that must still fail.
Give steps, expected and actual results. List untested cases separately.
```

What a useful PR comment looks like:

> **Regression reproduced.** A’s retry creates one entry, but B’s first order with the same ID creates zero instead of one. Unauthorized writes: zero. Concurrency not tested.

## Run it locally

[Download the demo source](https://github.com/Junliu1066/quality-first/releases/download/qf2-preview-5005ca13d8db/Quality-First-source-1.1.0-rc.1-5005ca13d8db.zip), unzip it, and run this from the source root. You need Python 3.11+ with SQLite. No model or third-party Python packages required.

```sh
python3 -IB proof_demo.py
```

These lines come from **three separate comparisons**. The first reproduces the duplicate. The next two catch a missing permission check and an overbroad fix.

```text
retry        DISCRIMINATES  amountCents: 300 -> 600
wrong-role   BLOCK          denied.rows: 0 -> 1
cross-tenant BLOCK          neighbor.rows: 1 -> 0
```

Two more comparisons return `UNVERIFIED`. An unrelated failure or two equivalent versions can’t prove that the test catches the intended fault.

## The database is right. Is the user seeing the right thing?

![Both versions store zero. Reopening shows four before the fix and zero after it.](docs/images/readback.svg)

The original test passed four times on each version. It only checked `4 → 4`, so even a function that always returned the old value passed. Try `4 → 0` and reopen. Suddenly `current or previous` turns a valid zero back into a four.

<details>
<summary><strong>Run the second experiment and compare results</strong></summary>

From the source root on macOS or Linux with `/usr/bin/git` (Git 2.38+ recommended):

```sh
python3 -IB behavior_demo.py
```

The [demo](behavior_demo.py) forces a disposable copy to return the old value. `survived` means the original test missed it. `distinguished` means the independent check caught it. `verified` applies only to the declared scenarios.

| Check | Faulty version | Fixed version |
|---|---|---|
| Run the project suite | Four green runs | Four green runs |
| Save `0` and read the database independently | `0` | `0` |
| Read through the application and reopen | `4` both times | `0` both times |
| Check a neighboring record | Still `6` | Still `6` |
| Attempt a write without permission | No writes | No writes |

</details>

## Give the next agent a better starting point

| When | What to keep |
|---|---|
| First working feature | Write “request IDs are unique within a tenant” in the [project standard](https://github.com/Junliu1066/quality-first/blob/qf2-preview-5005ca13d8db/skills/quality-first/references/QUALITY.md). Cite real code and review the draft. |
| Before merging | The web flow checks the tenant. [Does bulk import?](https://github.com/Junliu1066/quality-first/blob/qf2-preview-5005ca13d8db/skills/quality-first/references/guardrails/index.md) Trace both paths to the write. |
| At delivery | Use [project tools](https://github.com/Junliu1066/quality-first/blob/qf2-preview-5005ca13d8db/skills/quality-first/references/acceptance/index.md) to check the retry, the other tenant’s order and the denial. Name the gaps. |
| When a bug returns | Keep “two tenants, one request ID” in [project notes](https://github.com/Junliu1066/quality-first/blob/qf2-preview-5005ca13d8db/skills/quality-first/references/PROJECT-NOTES.md) as a regression case. |

Your agent can consult the [engineering library](https://github.com/Junliu1066/quality-first/blob/qf2-preview-5005ca13d8db/skills/quality-first/references/experience.md) on demand. Borrow counterexamples from other projects, but check the rules against your own.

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

**Send the puzzle to your next reviewer.** [Experiment](https://github.com/Junliu1066/quality-first/blob/main/README.en.md) · [Full-size image](docs/images/ledger-en.png) · [Source](proof_demo.py)

## License

**Source available, not open source.** Individuals may privately run and modify this version for personal noncommercial study, research and experimentation. Organizational use, commercial AI training or services, paid work and redistribution require separate prior written permission. See the [binding Chinese terms](LICENSE). Please share the [original repository link](https://github.com/Junliu1066/quality-first). [Earlier releases](https://github.com/Junliu1066/quality-first/releases) retain their respective licenses; prior MIT grants are unaffected.
