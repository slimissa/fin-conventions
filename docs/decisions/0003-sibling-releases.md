# ADR 0003: a sibling release has 30 days

- Status: Accepted, 2026-12-28. Control confirmed the rules on 2026-12-28.
  Amended on 2026-12-29: a release that cannot be used is listed in the issue (P3), and a failed
  download does not start the clock (P2)

## Context

This registry copies codes and calendars from sibling registries, each at a pinned release. A daily
check compares the newest release of each with the copy. Until now it failed on the day a sibling
released a change, and the same check stopped a release of this registry. Both happened twice in one
week. Most of these changes made nothing wrong here.

## Decision

**P1. A calendar has changed when the engine answers differently for at least one day.** The check
asks the engine about every day of both ranges. The answer is open, closed or refused, with its
evidence.

**Why:** that is what a user sees. A closure that is added on a Sunday changes nothing, and a
comparison of the entries cannot tell.

**P2. A change to adopt opens an issue, or updates it. The daily run fails from the 31st day after
the first release that holds a change.** A release on the way that was downloaded and
cannot be read or used counts as a change. One that cannot be downloaded gives no answer: the check
exits with 2, and the issue stays as it is. When the newest release takes every change back, nothing
is left to adopt.

**Why:** one weekend must not turn the run red, and no change may be forgotten. A network that fails
for a moment must not give a wrong day.

**P3. What cannot be used fails at once:** a vendored calendar that is gone, a file with another
major `format_version`, or a pinned tag that is gone. The issue lists it too, before the changes
to adopt, and stays open until it is gone.

**Why:** waiting does not help. The next refresh would fail. An issue that closes while a release
cannot be used would say that all is well.

**P4. A release of this registry stops when upstream has changed or withdrawn an answer that it
ships.** That is a day that is no longer open or closed as shipped, a shorter range, or weaker
evidence, in any vendored calendar. A code that a record names and that is gone or no longer in use
stops it too.

**Why:** a release copies all the calendars, and a user can load each one, so it does not matter
whether a record names it. Weaker evidence withdraws a certainty that the release would state.

**P5. Everything else is deferred:** stronger evidence, a longer range, and codes that no record
names. The release goes on, and its verification report lists what was not adopted.

The report also lists a newer file of settlement-calendar that changes no answer, as "file-only".
It is no change to adopt: the daily check only warns, without an issue and without a deadline.

**Why:** the release is right without it, and the report keeps a record. The file of
settlement-calendar is shipped whole, so a reader of the release can want to know that a newer one
exists. Of the other registries only the codes are shipped, and the same codes are the same list.

**P6. A change that has waited for too long does not stop a release by itself.**

**Why:** the daily run is red already. P4 alone decides about a release.

## Consequences

- `tools/check_siblings_current.py` holds the rules. The daily workflow runs it alone, and the
  release gates run it with `--release`.
- Two copies can differ in their texts and still count as the same. A user who reads the texts of a
  calendar, and not only the answers, finds those of the pinned release. The report of a release
  names the calendars whose texts differ.
- The day of a release is the UTC date of its tag, because every sibling has one and it does not
  depend on GitHub.
- A release can ship calendars that are older than the newest ones. Its report says so.
- The order of the evidence is that of the engine: `published`, `rule_derived`, `tentative`,
  `predicted`, `unconfirmed`.
