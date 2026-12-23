# Rules

These are the release and hygiene rules this repository follows, and the place where each one is enforced. They come from iso4217's [RELEASE_PATTERN.md](https://github.com/slimissa/iso4217/blob/v1.9.7/RELEASE_PATTERN.md), which explains the failure behind each rule. The numbers are the same; the sentences here are this repository's own.

**Citing a rule.** Inside this repository, write the bare ID: `H7`. Another repository writes `fc/H7`. A test checks that every ID cited here has a row below.

## Releases

| ID | Meaning | Where it is enforced |
| --- | --- | --- |
| E1 | A release starts only from a clean, current `main` | Not applicable yet: the release script comes later in phase F0 |
| E2 | A release starts only for a new version that the changelog describes | Not applicable yet: the release script comes later in phase F0 |
| E3 | Every place that holds the version changes together, and is then compared | Not applicable yet: the release script comes later in phase F0 |
| E4 | What the release generates is checked after it is generated | Not applicable yet: the release script comes later in phase F0 |
| E5 | Every check that CI runs also runs before the release commit exists | Not applicable yet: the release script comes later in phase F0 |
| E6 | Every workflow that a push starts must finish before anything is tagged | Not applicable yet: the release script comes later in phase F0 |
| E7 | A tag is created only when all of them succeeded | Not applicable yet: the release script comes later in phase F0 |
| E8 | A pushed tag is never moved or replaced | Not applicable yet: the release script comes later in phase F0 |

## Hygiene

| ID | Meaning | Where it is enforced |
| --- | --- | --- |
| H1 | A script longer than a line or two is a file, never a heredoc | `tests/test_rules.py` refuses a heredoc in a workflow, the Makefile or a shell script |
| H2 | Look at the difference before you stage it, and stage files by name | `CONTRIBUTING.md` asks for it |
| H3 | Only a finished, successful run counts as green | Not applicable yet: nothing here reads a CI status before the release script |
| H4 | Anything that needs more than one level of quoting is a file too | `tests/test_rules.py`, with H1 |
| H5 | No pipe or fallback may hide the exit code of a check | `tests/test_ci.py` refuses pipes, chains and `continue-on-error` around checks |
| H6 | When text quotes something the code decides, both change together | `tools/gen_facts.py` computes the numbers. `tests/test_sentinel.py` compares the inventories with the Makefile, the workflow and the vendoring tools |
| H6b | What was committed can differ from what is on disk | `tools/gen_registry_release.py` can read a release from its tag alone, and the daily workflow does |
| H6c | A claim about a file states what is in it, not what was meant to be | `tools/check_release.py` compares each claim in `tools/release_claims.json` with the file it names |
| H6d | A check says something only about the object it was made for | `tools/validate.py` checks each data file against its own definition. `tools/gen_registry_release.py` refuses a shallow clone, where a release could be missed |
| H7 | A check that could not run has failed | `tools/common.py` gives it exit code 2, and `tools/sentinel_gates.json` accepts only 0 |
| H8 | Every tool runs somewhere, or its broken parts stay unseen | `tests/test_ci.py` fails on a tool that is neither in the gate nor excused with a reason |
| H9 | Every lockfile is audited on each push | Not applicable: no lockfile exists before phase F4b, which adds `Cargo.lock` and a daily `cargo audit` (D10) |
| H10 | A check that has never been seen to fail proves nothing | `tests/test_rules.py` requires a test file for each tool, with a case for exit code 1 and one for exit code 2 |
