# Contributing

## Set up

You need Python 3.12 and git.

```bash
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -r requirements-dev.txt -c constraints.txt
```

## Run the gate

```bash
make gate
```

It runs the same commands as CI, in the same order. One of them reads the pinned releases of the sibling registries, so it needs the network. Every tool exits with 0 when it passed, 1 when it found a problem, and 2 when it could not run. Only 0 is a pass ([H7](docs/rules.md)).

## Report wrong data

Open an issue and say:

- **which value** is wrong: the file, the record and the field
- **what it should be**, and from which date if it changes over time
- **which primary source** says so: the regulator, the settlement system, the central bank, the benchmark administrator or the defining document, with its version and section, and a link when it is public

A vendor's website, a wiki or a library is a good lead, but not a source. **QuantLib is an oracle here**: the registry compares formulas with it, and a difference is worth an issue, but it does not decide who is right.

**ISDA and ICMA texts are licensed. Cite the document, the version and the section, and never copy the text**, not even in an issue.

A value that cannot be traced is recorded as `unconfirmed` with a date to look again, or as a verdict with a reason. It is not guessed.

## Change something

- Run `make gate` before each commit.
- Read `git diff`, then stage files by name ([H2](docs/rules.md)).
- A new check comes with a test that makes it fail ([H10](docs/rules.md)).
- Add a line to `## [Unreleased]` in [CHANGELOG.md](CHANGELOG.md) when a user of the registry would notice the change.
- A change to a decision in [docs/decisions](docs/decisions/) needs a new decision record.

## Compare with QuantLib

The gate compares the engine with committed files, so it does not need QuantLib. To run QuantLib itself, use a second environment:

```bash
python3 -m venv .venv-quantlib
.venv-quantlib/bin/python -m pip install -r requirements-divergence.txt -c constraints.txt -c constraints-divergence.txt
.venv-quantlib/bin/python tools/quantlib_oracle.py --check-live
```

It builds the committed files again, compares them byte for byte, then tries random pairs of dates, random schedules, random dates on the vendored calendars and random schedules adjusted on them. It prints the seed, and `--seed` repeats a run. A new day count is either added to `COMPARISONS` in `tools/quantlib_oracle.py`, or named in `NOT_COMPARED` with a reason.

**When the engine and QuantLib differ, change neither one to make the check pass.** Look for the answer in the document that the record cites.

- **The engine is wrong:** fix the engine or the record, and add a reference value that shows it.
- **The document agrees with the engine, or leaves the case open:** add an entry to `docs/divergence_triage.json`, and explain it in [source notes](docs/source-notes.md). An entry that covers no difference fails the check.

These entries are for day counts only. The schedules, the business days, the rolls and the adjusted schedules have no known difference, so a new one is a mistake to find. A new business-day convention goes into `BUSINESS_DAYS`, or into `BUSINESS_DAYS_NOT_COMPARED` with a reason. A new roll goes into `ROLLS` or `ROLLS_NOT_COMPARED` in the same way.

| Verdict | Meaning |
| --- | --- |
| `library_error` | The document is clear, and QuantLib does something else |
| `registry_error` | The registry is wrong, and the fix is not made yet |
| `convention_difference` | Both are defensible, because the document leaves the case open or the two follow different texts |
| `unpublished` | No public text settles the case |

`applies_to` names a case that the tool can recognise. A new kind of case goes into `CASES` in the tool.

To move to another version of QuantLib, change it in `constraints-divergence.txt`, in the tool and in `tools/sentinel_sources.json`, and run the tool with `--write`. Then update the version in the evidence of the records. The check names each one.

## Refresh a vendored list

For a sibling registry:

1. Change the version and the commit in `SIBLINGS`, in `tools/vendor_snapshots.py`. `tools/check_siblings_current.py` shows what a newer release would change: see [below](#when-a-sibling-registry-releases).
2. Run `python3 tools/vendor_snapshots.py --write --date YYYY-MM-DD` with the date of the day.
3. Update the version and the URL in `tools/sentinel_sources.json`.
4. Run `python3 tools/gen_facts.py --write`, then `make gate`.

For settlement-calendar, the steps are the same, with these differences:

- The pin is `SETTLEMENT_CALENDAR`, below `SIBLINGS`. The built file and three files of questions and answers are copied whole, so their hashes in `tests/test_vendor_snapshots.py` change too.
- `tools/check_siblings_current.py` compares the answers of the engine for every day, and not the entries of the file. A calendar that is only in the newer release is not compared. A file with another major `format_version` needs a new reader first: [calendars.py](fin_conventions/calendars.py).
- Run the tests. A question that has another answer now, or a question of a new kind, fails there. So does a reference value in `business_days.json`, `adjusted_schedules.json` or `chained_dates.json`, in `tests/fixtures/engine/`. Look for the reason in the changelog of settlement-calendar before changing one.
- Write the comparison with QuantLib again: `tools/quantlib_oracle.py --write`, as above. It stops when a calendar has a special opening or a weekend that changes, because that comparison does not cover them yet.
- Update the release that [source notes](docs/source-notes.md#calendars) names.

For the FpML lists, download the archives first: the coding schemes are public, and the schemas need an ISDA sign-in. Update the hashes, versions and dates in `tools/vendor_fpml.py`, then run it with `--write`. When a list has changed, the tool prints its new hash and stops. Check the change, put the hash in the table, and run it again.

`tools/sentinel_gates.schema.json` has no tool. Copy the file from qlf-sentinel at the new commit, then update its `.meta.json` and the hash in `tests/test_sentinel.py`.

A review date that has passed fails CI even when nothing else changed. Refresh the list, or run the same command again to confirm it.

## When a sibling registry releases

Every day, `tools/check_siblings_current.py` compares the newest release of each sibling registry with the copy here. [ADR 0003](docs/decisions/0003-sibling-releases.md) gives the reasons for these rules.

| What the check says | Daily run | What to do |
| --- | --- | --- |
| Has the same codes, or the same calendars | Passes, with a warning | Nothing. The pin can wait for the next refresh |
| Changes something | Passes, and an issue lists the release and the day from which the run fails | Refresh the list before that day, as above |
| Changes something, and the first release with a change is more than 30 days old | Fails | Refresh the list now |
| Cannot be used: a calendar is gone, the format has another major version, or the pinned tag is gone | Fails at once, and the issue lists it | Find out why in the sibling registry. A refresh would fail too |
| A registry cannot be read, or a release on the way to the newest one cannot be downloaded | Fails with exit code 2, and the issue stays as it is | Run the workflow again. If it fails again, look at the message |

The workflow opens, updates and closes the issue "A sibling registry has a release to adopt" by itself. It writes a comment only when the list changes.

A release of this registry runs the same check with `--release`. It stops when a sibling has changed or withdrawn something that the release would ship:

- a day that is no longer open or closed as here, a shorter range or weaker evidence, in any vendored calendar;
- a code that a record names, and that is gone or no longer in use;
- a newest release that cannot be used.

Everything else is deferred, however old it is: the release goes on, and its verification report lists it under "Not adopted yet". A newer file of settlement-calendar in which every answer is the same is listed there too, as "file-only", because the release ships the whole file. To see what a release would say, run `python3 tools/check_siblings_current.py --release`.

## Release

Only the maintainer releases.

1. Describe the release under `## [Unreleased]` in [CHANGELOG.md](CHANGELOG.md), without a version or a date.
2. Add a list for the new version to `tools/release_claims.json`: one claim for each statement in the changelog that a file can prove.
3. Commit, push, and wait for CI.
4. Try it. This changes nothing here or on GitHub:

   ```bash
   DRY_RUN=1 scripts/release.sh X.Y.Z
   ```

5. Release:

   ```bash
   scripts/release.sh X.Y.Z
   ```

6. Run the `gh release create` command it prints.

The script needs a clean `main` that equals `origin/main`, and `gh` signed in. It creates the tag last, only when CI succeeded for the release commit. If CI fails, push a fix and run the same command again: it resumes. A pushed tag is never moved ([E8](docs/rules.md)): a mistake in a release is corrected by the next one.
