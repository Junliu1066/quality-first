# Quality First

Start with the first real workflow and [draft a project standard](skills/quality-first/references/QUALITY.md). Your coding assistant searches the [library](skills/quality-first/references/experience.md) itself and uses the project's existing tools. [Review changes](skills/quality-first/references/guardrails/index.md) only on request, [verify delivery](skills/quality-first/references/acceptance/index.md) against actual outcomes, and keep [project notes](skills/quality-first/references/PROJECT-NOTES.md) when helpful. [Agent integration](skills/quality-first/adapters/README.md) needs no additional service.

**Ask your coding assistant to follow a change all the way to the user. Find out what broke, what still works, and what nobody tested.**

[中文](README.md) · [Try the demo](#try-the-demo) · [Review your project](#review-your-project) · [Read the report](#read-the-report) · [License](#license)

Quality First combines an [Agent Skill](skills/quality-first/SKILL.md) with local command-line tools. Start with uncommitted changes, two source exports, or a pull request. You don't need a project-wide policy to start a read-only review.

## 1.1.0-rc.1 local candidate: two scopes, not two standards

**Daily development** follows the change and its consumers. Ask for a separate review after implementation if you want one. A branch review belongs here too: compare both sides, the isolated preview and, if available, the actual two-parent result. None of these actions merges a branch.

**Project checkup** is opt-in. It inspects the current project, including unchanged files, and names coverage gaps. An empty diff is not a clean bill of health. Neither mode automatically refactors the project.

```sh
python3 -IB skills/quality-first/pr/assess.py daily "$repo" --worktree
python3 -IB skills/quality-first/pr/assess.py daily "$repo" --base "$base" --head "$topic" --json
python3 -IB skills/quality-first/pr/assess.py checkup "$project" --locations
python3 -IB resilience_demo.py
```

Run from the trusted source archive. The first three commands collect local static leads, not runtime proof or approval. The last exercises an offline print queue: what happens when work stops arriving? [Scope, limits and rollback](docs/v1-1-release.md) · [Review examples](skills/quality-first/references/inspection.md) (Chinese)

## Optional references: find the failure before writing the fix

A Swift utility reports a successful CSV export, but the last row sometimes disappears. Ask your assistant to trace writes, flushes and the success notification, then read the buffered output example in the [engineering library](skills/quality-first/references/experience.md). The Markdown and source cards are directly readable without Python. Maintainers can run `python3 -IB skills/quality-first/scripts/experience.py --audit` to check local material. Old query flags are for compatibility only.

Go’s `encoding/csv.Writer` and `TestError` illustrate the distinction between accepting bytes and finishing a write. Accept a header, refuse the final flush and check the success message. Compare the entire output on a normal run. This does not establish durability on a network volume. [Local experiments](skills/quality-first/references/transfer.md) · [Sources and licenses](docs/sources.md)

The library covers **318 practices from 108 repositories**: 274 navigation pointers, 42 static readings of pinned code and tests, and 2 pinned readings with separate local experiments. The counts are exclusive. No upstream test execution is implied. There is no model key, server or database requirement. References cannot change an audit verdict.

Separately, **199 locally authored comparisons** describe failure scenarios and possible checks. They are not additional upstream findings or executed tests. For example, “Android sends two requests after rotation” raises a question about the lifetime of the loading task. Check it across screen recreation and process death separately.

**Install or roll back.** Verify the supplied SHA-256 values independently. Unpack to a new directory and select `quality-first/` from the skill ZIP or `quality-first/skills/quality-first/` from the source ZIP. Keep all subdirectories, including the evidence index. Select one copy in the client and check the loaded version in a new session. To roll back, select the complete previous copy, restart the session and rerun checks; never overlay packages or reuse receipts. For local discovery use Python 3.11+ on macOS or Linux. Project detection uses bounded filename and manifest hints, not execution. Pass only a short, sanitized task and an approved module path. CLI messages and practice notes are primarily in Chinese. [Scope and limitations](docs/v1-release.md)

Preview and checkout may need the same discount rule. Shipping and discounts may merely share a threshold today. Ask the assistant to trace both callers and show an input that distinguishes the interpretations, not to merge similar code automatically. Review-only work never authorizes a refactor.

Use the [reference map](skills/quality-first/references/route.md) as needed. The optional `quality` list points to local reading; `DECISION_DIVERGENCE` highlights a previously matching threshold that changed on one side. Neither defines business intent or grants approval. See the [maintenance examples](skills/quality-first/references/architecture.md) and [three-arm quality trial](docs/quality-trial.md).

Follow the [strict review guide](skills/quality-first/references/pr.md) for high-risk changes. `release` and `build` identify the inspector; `version` is the legacy wire contract unless `--strict` is selected. Check `assessment.coverage` separately from scenario results. See [paired trials](docs/trials.md) and [packaging](docs/candidate.md).

For new work, start with an implementation and its test in the same project. Review existing work directly. Use `--json --brief` for triage and `--json --sites` to identify changes for independently confirmed rules. See the [review guide](skills/quality-first/references/pr.md). Compatible ordering requirements are checked separately. A successful isolated component check is not a system pass. Recheck the latest integration tree, not a working copy or an earlier base.

`python3 -IB paired.py --trials FILE --trials-sha256 SHA256` summarizes externally graded JSON. Supply `arms` in native, previous, candidate order, each with a distinct `version`, the same `conditions` and nonempty `items`. Each row contains a unique `id`, `workload`, `phase` (`first`, `change`, `merge`, `audit`), booleans `highRisk`, `correct`, `falsePositive`, `unsafePass`, and nonnegative integers or null for `elapsedMs`, `tokens`, `rework`. Use lowercase SHA-256 for versions, conditions, workloads and file pins. Record new requirements separately. Only matched observations contribute to cost deltas. Inspect losses and unsafe passes separately. Exit 0 means scored, never approved.

## All tests passed. Why does the user still see 4?

A user changes a quantity from `4` to `0`. The database holds `0`, but reopening the view shows `4`. The reader uses `current or previous`, so a valid zero falls back to the old value.

The existing test calls the right function. It just happens to test `4 → 4`. Either implementation passes.

| Check | Faulty version | Fixed version |
|---|---|---|
| Run the project suite | Four green runs | Four green runs |
| Save `0` and read the database independently | `0` | `0` |
| Read through the application and reopen | `4` both times | `0` both times |
| Check a neighboring record | Still `6` | Still `6` |
| Attempt a write without permission | No writes | No writes |

Now change the fixed version in a disposable copy to **always return the old value**. The original test still passes. The independent observer catches the error. That's the difference between checking a fix and checking whether your tests will catch the next regression.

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

**Correct totals, wrong recipients?** Run `python3 -IB system_demo.py`. Swapping two destinations without changing totals yields `trace.x` and `trace.y`. Either legal order passes. A control that only drops one delivery leaves the rule unverified. The optional [physical trace protocol](skills/quality-first/references/system.md) checks per-object receipts, required precedence, capture windows and instance identity. Static `runtimeLinks` and `timingLeads` are prompts for investigation, not observed failures.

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
| `python3 -IB schedule_demo.py` | Two rounds of controlled interleavings, shared and separate instances, stale writes and excessive rejection, then SQLite rollback and crash recovery in separate processes. |
| `python3 -IB paired.py --demo` | Compare two pinned reports by fault family without cancelling out regressions. See `--help` for the input format. The full verification suite also needs Node (tested with Node 24). |
| `python3 -IB stack_demo.py --native` | A zero lost between SQLite, Go, JS and Python. Requires Go and Node; omit `--native` for static analysis. |
| `python3 -IB pr_demo.py` | A type conflict after integration and an unauthorized writer. |
| `python3 -IB live_demo.py` | Browser, API and database checks. Requires Chrome, Node and Playwright. |
| `python3 -IB proof_demo.py` | Duplicate writes, denied requests, cross-tenant effects and unrelated failures. |
| `python3 -ISB skills/quality-first/examples/migration.py` | Zero, null and neighboring records after migration, downgrade and rollback. |
| `python3 -IB assessment.py --demo` | Deliberately mixed predictions illustrate misses, false positives and attribution errors. This is not a benchmark. |
| `python3 -IB verify.py` | Check actual completions against the toolkit's [test inventory](cases.txt). Missing, duplicate or skipped tests cannot pass. |
| `python3 -IB verify_parallel.py --workers 10` | Optional POSIX recheck with full discovery in each worker, whole-module assignment and a 120-second shared worker budget. It does not replace serial verification or CI. |

[Architecture](skills/quality-first/references/architecture.md) · [Optional project memory](skills/quality-first/references/memory.md) · [Privacy and outgoing data](skills/quality-first/references/privacy.md) · [Delivery and rollback](skills/quality-first/references/release.md) · [Repository CI](.github/workflows/quality.yml)

## License

**Source available, not open source.** Individuals may privately run and modify this version for personal noncommercial study, research and experimentation. Organizational use, commercial AI training or services, paid work and redistribution require separate prior written permission. See the [binding Chinese terms](LICENSE). Please share the [original repository link](https://github.com/Junliu1066/quality-first). [Earlier releases](https://github.com/Junliu1066/quality-first/releases) retain their respective licenses; prior MIT grants are unaffected.
