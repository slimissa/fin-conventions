# Rules

These are the release and hygiene rules this repository follows, and the place where each one is enforced. They come from iso4217's [RELEASE_PATTERN.md](https://github.com/slimissa/iso4217/blob/v1.9.7/RELEASE_PATTERN.md), which explains the failure behind each rule. The numbers are the same; the sentences here are this repository's own.

**Citing a rule.** Inside this repository, write the bare ID: `H7`. Another repository writes `fc/H7`. A test checks that every ID cited here has a row below.

## Releases

| ID | Meaning | Where it is enforced |
| --- | --- | --- |
| E1 | A release starts only from a clean, current `main` | `scripts/release.sh`, step 1. It also requires a signed-in `gh` and the packages that `constraints.txt` pins |
| E2 | A release starts only for a new version that the changelog describes | `scripts/release.sh`, step 2, with `tools/check_release.py` |
| E3 | Every place that holds the version changes together, and is then compared | `scripts/release.sh`, step 3, with `tools/bump_version.py`. `tools/check_release.py` compares the places |
| E4 | What the release generates is checked after it is generated | `scripts/release.sh`, step 4, runs `tools/gen_registry_release.py` and `tools/gen_facts.py` again with `--check`. There are several generators, so the gates do the comparing |
| E5 | Every check that CI runs also runs before the release commit exists | `scripts/release.sh`, step 4, runs `tools/sentinel_gates.json`. `tests/test_sentinel.py` holds that list to the one CI runs. The dependency audit is the exception: its answer changes with the day, and step 6 waits for it |
| E6 | Every workflow that a push starts must finish before anything is tagged | `scripts/release.sh`, step 6. `tools/release_steps.py` reads the list from `.github/workflows/` and stops when it cannot tell what a push starts |
| E7 | A tag is created only when all of them succeeded | `scripts/release.sh`, step 7. The message is read back from the tag before the tag is pushed |
| E8 | A pushed tag is never moved or replaced | `scripts/release.sh` has no command that changes a pushed tag. The daily workflow compares the newest release with its manifest |

## Hygiene

| ID | Meaning | Where it is enforced |
| --- | --- | --- |
| H1 | A script longer than a line or two is a file, never a heredoc | `tests/test_rules.py` refuses a heredoc in a workflow, the Makefile or a shell script |
| H2 | Look at the difference before you stage it, and stage files by name | `CONTRIBUTING.md` asks for it. `scripts/release.sh`, step 5, stages its files by name and refuses any other change |
| H3 | Only a finished, successful run counts as green | `tools/release_steps.py` treats a run that is missing or unfinished as no answer, and one that failed or was cancelled as a no |
| H4 | Anything that needs more than one level of quoting is a file too | `tests/test_rules.py`, with H1. The longer parts of the release are in `tools/release_steps.py` |
| H5 | No pipe or fallback may hide the exit code of a check | `tests/test_ci.py` refuses pipes, chains and `continue-on-error` around checks |
| H6 | When text quotes something the code decides, both change together | `tools/gen_facts.py` computes the numbers. `tests/test_sentinel.py` compares the inventories with the Makefile, the workflow and the vendoring tools |
| H6b | What was committed can differ from what is on disk | `tools/gen_registry_release.py` can read a release from its tag alone, and the daily workflow does |
| H6c | A claim about a file states what is in it, not what was meant to be | `tools/check_release.py` compares each claim in `tools/release_claims.json` with the file it names, before the release and for as long as nothing has changed since |
| H6d | A check says something only about the object it was made for | `tools/validate.py` checks each data file against its own definition. `tools/gen_registry_release.py` refuses a shallow clone, where a release could be missed |
| H7 | A check that could not run has failed | `tools/common.py` gives it exit code 2, and `tools/sentinel_gates.json` accepts only 0 |
| H8 | Every tool runs somewhere, or its broken parts stay unseen | `tests/test_ci.py` fails on a tool that is neither in the gate nor excused with a reason |
| H9 | Every lockfile is audited on each push | The `audit` job of `.github/workflows/validate.yml` runs `pip-audit` on `constraints.txt` and the QuantLib pin on each push. `.github/workflows/scheduled-checks.yml` does it every day. `Cargo.lock` comes with phase F4b and gets a daily `cargo audit` (D10) |
| H10 | A check that has never been seen to fail proves nothing | `tests/test_rules.py` requires a test file for each tool, with a case for exit code 1 and one for exit code 2 |
