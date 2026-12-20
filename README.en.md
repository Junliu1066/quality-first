# Quality First

**Help your coding assistant locate affected features before making a change and prove what still works afterwards.**

[中文](README.md) · [Agent Skill](skills/quality-first/SKILL.md) · [PR guide](skills/quality-first/references/pr.md) · [Cross-stack guide](skills/quality-first/references/stacks.md) · [License](LICENSE)

Quality First combines an Agent Skill with local tools. Start with an uncommitted change, two exported directories, or a pull request. No project configuration is required. The report separates observed failures, missing evidence, and leads for further review. It never authorizes a merge.

> **Source available, not open source.** This version is licensed for personal noncommercial learning and research. See the terms below.

## Where did the zero go?

An inventory row in SQLite contains a legitimate `0`. A Go producer starts omitting empty fields from JSON. The JS view and a Python report both see a missing value. A test that only reads a quantity of seven would miss the regression.

| Input | Faulty producer → JS / Python | Preserved field, two fresh runs |
|---|---|---|
| `0` | `missing` / `missing` | `0` / `0` |
| `7` | `7` / `7` | `7` / `7` |
| `-1` | Rejected before delivery | Still rejected |

Run the [disposable example](stack_demo.py) on macOS or Linux with Python 3.11+. The static walkthrough does not require a model, a database service or third-party Python packages. If previewing an unmerged PR, download that branch and run the last command from its extracted root instead.

```sh
git clone https://github.com/Junliu1066/quality-first.git
cd quality-first
python3 -IB stack_demo.py
```

Expect `GO_JSON_OMIT` and `UNVERIFIED`: the inspector found a risk and traced consumers, but has not run the application. With trusted local Go and Node installations, run `python3 -IB stack_demo.py --native` to exercise the real serialization and readers. The JS logic runs in Node, not a browser. The example runs only its own synthetic code. Preserving zero is a requirement of this example, not a universal policy.

## Use it with an AI assistant

Copy the entire [Skill directory](skills/quality-first) into a compatible Agent Skills client, keeping its subdirectories. Alternatively ask your assistant to read [SKILL.md](skills/quality-first/SKILL.md). The instructions and detailed guides are in Chinese; you can ask for results in your language.

> Review this change without editing it. What will a user notice? Trace the other readers and writers. Find a counterexample, an unaffected neighbor and a rejected input. For unfamiliar technology, compare the official implementation and tests for the relevant version. Separate actual observations from hypotheses and untested conditions.

The host assistant interprets requirements and investigates code. The CLI finds evidence and proposes follow-ups. It does not start a separate model, upload your code for inference, or train itself in the background.

## Inspect your own project

Run from a trusted copy **outside** the candidate. Set `R` to the project root and `BASE` to an independently checked full commit ID or full branch ref. Git inspection needs a complete local checkout and `/usr/bin/git` (2.38+ recommended). By default this does not fetch, switch branches, modify the index, or run project code.

```sh
QF="$PWD/skills/quality-first"
python3 -IB "$QF/pr/review.py" "$R" --worktree --locations
python3 -IB "$QF/pr/review.py" "$NEW_EXPORT" --before "$OLD_EXPORT" --json
python3 -IB "$QF/pr/review.py" "$R" --base "$BASE" --head HEAD --deep --json
```

- `--worktree` compares HEAD with the current files, including non-ignored new files. It is not an audit of the staged objects.
- `--before` compares two separate clean exports, without Git history. Commit mode instead simulates a three-way integration in a disposable object store.
- `--json` exposes `coverage`, separate old and new `impactLinks`, and `reviewTasks` for the current subject. `--locations` reveals eligible relative paths locally. Paths are anonymized by default.

| Stack | Static evidence | What still needs checking |
|---|---|---|
| Go | Package links, selectors, JSON tags and skip hints. `--deep` uses a fixed helper built with `go/parser`. | Build tags, replacements, runtime ownership, native and race tests |
| Python | AST, `src` layout, relative imports, public signatures, mutable defaults, swallowed exceptions, changes to tests and fixtures | Actual call sites, decorators, runtime loading and effects |
| JS, TS, JSX, TSX, Vue | Relative imports, destructuring, template bindings, requests, field access and some zero-value fallbacks | Framework build, type checking, actual render and late responses |
| HTML and CSS | Local script, stylesheet and nested resource references | Deployment URLs, layout, visibility and accessibility |
| SQL | Table links, embedded queries, destructive changes, constraints and unfiltered writes | Same-engine migration on populated fixtures, failed transactions, restore and independent readback |
| Other stacks | Change scope, branch facts, controls and explicit cross-language contracts | Consult native tooling and upstream tests; run local counterexamples instead of assuming coverage |

`--deep` uses independent system tools. To add TypeScript AST parsing, pass `--deep --typescript "$TS_LIB"` with an absolute path outside the reviewed project to the pinned `lib/typescript.js` from `typescript@5.9.3`. Without it, Node can check supported syntax; neither mode replaces the project's type checker. See the [tool and trust boundaries](skills/quality-first/references/stacks.md).

### Coordination and protected checks

```sh
python3 -IB "$QF/pr/review.py" "$R" --base "$BASE" --peer refs/heads/another --locations
python3 -IB "$QF/pr/review.py" --github "$REPO" --target main --json
python3 -IB "$QF/pr/review.py" "$R" --base "$BASE" --head "$HEAD_SHA" --github "$REPO" --target main --pr "$PR"
```

`--peer` compares concurrent branches and their impact. Pairwise checks do not establish the final multi-branch result. A clean Git merge is not proof of compatible behavior. `--github` explicitly enables read-only `gh` access to `OWNER/REPO`. Select an open PR to check its current revision, independent approval, discussions, classic protection, and check sources on both head and proposed merge. No automatic merges, hooks or polling.

Keep optional ownership, forbidden edges, allowed paths, consumer contracts and test inventories in an external reviewer-controlled [policy](skills/quality-first/references/pr.md). Only on trusted code in an already isolated worker, pin the review subject and use `--managed --expect "$PIN"` to run base, head and two clean integration checks. This is **not a sandbox**.

PR exit codes: `1 BLOCK` for a confirmed violation or failed check, `3 STALE` for changed evidence, `2 UNVERIFIED` for gaps, `0 SCOPED_CHECK` for completion within scope. `authorized` is always false.

## Learn from upstream, verify locally

```sh
python3 -IB "$QF/scripts/benchmark.py" match --stack vue --topic state
python3 -IB "$QF/pr/review.py" "$R" --worktree --study --json
```

The first command matches [15 pinned module references](skills/quality-first/references/catalog.md) offline. The second explicitly checks relevant public source and test pairs for Go, CPython, TypeScript and SQLite via `gh`. No candidate paths or source are sent. `matched` means file digests match a fixed revision, not that the latest release or your application passed.

Compare the [Go encoder](https://github.com/golang/go/blob/a9ce111d580581fb925ae88f125c69b7d93504ea/src/encoding/json/encode.go#L735) with its [omission tests](https://github.com/golang/go/blob/a9ce111d580581fb925ae88f125c69b7d93504ea/src/encoding/json/encode_test.go#L52). Then test your own contract: must the key be present, and what do existing clients do with zero, null and absence? [Learning](skills/quality-first/references/learning.md) and opt-in [project memory](skills/quality-first/references/memory.md) can inform future reviews, not change policy or waive failures.

## Reproduce the checks

| Command from repository root | Exercise |
|---|---|
| `python3 -IB pr_demo.py` | Two passing branches fail together; an unauthorized writer is caught separately |
| `python3 -ISB skills/quality-first/examples/migration.py` | Detect a downgraded zero becoming null; verify new and old rows, a neighbor and transaction rollback |
| `python3 -ISB skills/quality-first/examples/rollback.py` | Read a mix of old and new formats after fallback |
| `python3 -IB proof_demo.py` | Detect duplicate writes, authorization errors and cross-tenant effects |
| `python3 -IB live_demo.py` | Browser, API and SQLite observations; requires local Chrome, Node and Playwright |
| `python3 -IB demo.py` | Pricing counterexamples, bypasses, conflicting writes and stale results |
| `python3 -IB verify.py` | Check the toolkit's exact test inventory, including actual completions |

[This repository's CI](.github/workflows/quality.yml) tests this toolkit, not your project. The older [offline adapter](skills/quality-first/references/offline.md) is separate and limited to flat Python examples. Use [protected native checks](skills/quality-first/references/native.md), [behavioral controls](skills/quality-first/references/proof.md), [cross-surface checks](skills/quality-first/references/surfaces.md) and [outgoing content inspection](skills/quality-first/references/privacy.md). Never run an unknown PR with secrets, personal data or release privileges. Check staged objects, outgoing history and actual artifacts separately. [Release guidance](skills/quality-first/references/release.md).

## License

Individuals may privately run and modify this version only for personal noncommercial study, research and experimentation. Organizational use, including internal evaluation, commercial AI use, paid work and redistribution require separate prior written permission. See the [binding Chinese terms](LICENSE). [Earlier releases](https://github.com/Junliu1066/quality-first/releases) retain their respective licenses; prior MIT grants are unaffected.
