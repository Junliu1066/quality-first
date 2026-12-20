# Quality First

[中文](README.md) · [Personal noncommercial use only](LICENSE)

> **Source available, not open source.** Individuals may privately run and modify this version only for personal noncommercial study, research and experimentation. Organizational use, including internal evaluation, commercial AI use, paid work and redistribution require separate prior written permission. See the [binding Chinese terms](LICENSE). [Earlier releases](https://github.com/Junliu1066/quality-first/releases) retain their respective licenses; prior MIT grants are unaffected.

Ask an AI to find a counterexample, not to approve its own code. Use a separate, repeatable check for the result.

```sh
git clone https://github.com/Junliu1066/quality-first.git
cd quality-first
python3 -IB demo.py
python3 -IB verify.py
```

Python 3.11+, standard library only. The offline demo builds disposable shop revisions. A hidden discount, wrong zero type, indirect storage dependency, conflicting writes and a mutable default trigger `BLOCK`. The repaired version returns `LOCAL_PASS`. A later edit invalidates the fingerprint (`STALE`); an empty test run returns `UNVERIFIED`. The demo exits successfully only if it observes the expected sequence.

## Does the test detect the intended defect?

The [six acceptance cards](skills/quality-first/references/acceptance.md) turn engineering guidance and two incident reports into local counterexamples, unaffected controls, evidence and recovery checks. Try `python3 -ISB skills/quality-first/examples/rollback.py`. The old reader rejects a row written by the new version; a compatible reader still sees the old and new data after switching writes back. This is a disposable SQLite exercise, not a verdict about your release.

Use the [engineering checklist](skills/quality-first/references/engineering.md) before implementation. For high-risk rules, reproduce a specified failure, protect a neighboring success and a negative case, then verify the candidate in two fresh runs. `python3 -IB proof_demo.py` exercises sequential retries, authorization and tenant isolation against disposable SQLite files. The [optional proof tool](skills/quality-first/references/proof.md) checks one observation contract at a time. A matching native test inventory alone is not proof of business behavior. For browser, API and storage observations, `python3 -IB live_demo.py` requires local Chrome, Node and Playwright; it is not a phone test.

## Protect test data and decide when to release

Use isolated synthetic fixtures. Keep real accounts, credentials, customer data and raw receipts out of source, notes and uploads, including private repositories. Run `python3 -IB skills/quality-first/scripts/outbound.py files README.md` to inspect explicit bytes. `NO_MATCH` is a limited heuristic result, never permission. Check the [actual index, outgoing commits and final archive](skills/quality-first/references/privacy.md) separately: a secret removed in the last commit can still be pushed.

`python3 -IB skills/quality-first/scripts/delivery.py . --base refs/remotes/origin/main` compares local snapshots only. Cached equality is not live verification. Preserve conflicting or unsynchronized edits. Recommend a version per batch; confirm the exact scope before changing the official version, tagging, publishing or installing. See [version and sync decisions](skills/quality-first/references/release.md). Neither command installs hooks or contacts a remote.

## References and history

[15 module references](skills/quality-first/references/catalog.md) link to pinned source, tests and historical changes. Try `python3 -IB skills/quality-first/scripts/benchmark.py match --stack vue --topic state`. Matching and comparison are advisory, not authorization. `delta` compares supplied dependency graphs; the optional `watch` command uses GitHub CLI to check upstream files. [Local memory](skills/quality-first/references/memory.md) records decisions and test history on explicit invocation. Keep previous tools and data when upgrading a preview: a changed harness requires review, not automatic migration.

## Three ways to use it

- Read the public [knowledge cards](skills/quality-first/references) or download the knowledge pack. The cards and [agent instructions](skills/quality-first/SKILL.md) are in Chinese. Ask your assistant to respond in your language.
- Copy the entire `skills/quality-first` directory into an Agent Skills client or ask the client to read the entry file. Prompt: “Find a minimal counterexample, check for bypasses and conflicting writers, run the relevant regression suite and report any missing evidence.” No automatic hooks or remote model calls.
- Run the CLI on the bundled example:

```sh
python3 -IB skills/quality-first/scripts/check.py examples/shop --policy examples/policy.json --trusted-adapter examples/adapter.py
```

Use a trusted policy and single-file Python adapter **outside** the candidate. For each of `lint`, `business`, `regression` the adapter receives the group name and absolute source directory. Return exit 0 and a JSON object mapping exactly the expected case names to booleans. Report infrastructure errors with a nonzero exit. Duplicates, skips, missing results and empty groups cannot pass. Reuse `--expect` with a previous subject hash to detect drift; tests always rerun. Exit codes: 0 local pass, 1 block or mandatory review, 2 incomplete, 3 stale.

## Limits

The integrated import check is restricted to flat Python modules with supported static imports, not packages or arbitrary runtime dispatch. Attribute checks track direct names and simple local aliases, not runtime identity. Other stacks can supply an explicit graph to [boundary.py](skills/quality-first/scripts/boundary.py). The example tests are shop-specific; replace them with your own reviewed contracts and linters.

This is not a sandbox. The integrated adapter may run candidate code with inherited privileges. Run only reviewed inputs in isolated, disposable workers without credentials. A local result is not a signed attestation. This repository's Actions workflow tests this toolkit, not other projects. Require protected CI and independent review in each target repository. Do not trust a PR to define its own approval policy.
