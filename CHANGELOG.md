# Changelog

All notable changes to this registry are listed here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the versions follow [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- "Known limitations" in the README has two tables that are computed from the data: what each concept is still missing, and the first and the last day of each calendar. `docs/facts.json` has the same numbers under `limitations`.

### Changed

- The ISO 4217 list comes from iso4217 v2.0.3, and the ISO 3166 list from iso3166 v1.15.12. Their codes are the same.
- The coverage universe of currency conventions is now the circulating currencies, and not every active code of ISO 4217. It goes from 178 names to 154. Since iso4217 2.0.0, codes for metals, for tests and for no currency count as active too. Money-market bases and spot lags belong to currencies in use. The vendored list keeps every code.

### Fixed

- The notes of `FRN` in 0.4.0 left out that other bond terms have another rule for the end of a month under the same name. The record holds the rule of PACCAR and Deere. The other one, of Autoliv and Vodafone, has no record yet. `docs/source-notes.md` puts them side by side. No value changes.

## [0.4.0] - 2026-12-28

### Added

- The calendars of settlement-calendar v0.5.0, copied byte for byte: `tools/settlement_calendar_snapshot.json`. They say when payment systems, settlement systems and market associations are closed, and how well each date is known.
- Business-day conventions in `conventions.json`: `FOLLOWING`, `MODFOLLOWING`, `PRECEDING`, `MODPRECEDING`, `NEAREST` and `NONE`, from the FpML 5.14 schema. `NEAREST` is not the closest business day: it moves forward from a Sunday or a Monday, and back from any other day. `docs/source-notes.md` has the definitions and what the registry reads in them.
- `FRN`, the convention of floating-rate notes, also called the Eurodollar convention, as a business-day convention and as a roll. It rests on the public terms of two bond programmes, because the ISDA text that FpML points to is licensed. Each date is counted from the one before it, after that one was adjusted. This is a reading of the terms, and nothing independent confirms it: see `docs/source-notes.md`.
- Roll conventions in `conventions.json`: the days `1` to `30`, `EOM`, `IMM`, `SFE`, `IMMNZD`, the weekdays `MON` to `SUN`, and `NONE`, from the FpML 5.14 schema. A roll says on which day of a month, or of the week, a schedule falls. The days 29 and 30 give the last day of a shorter month. `IMMCAD`, `IMMAUD` and `TBILL` are not there yet, because they depend on holidays.
- The engine counts business days. `load_calendars` reads the file, and `joint` puts one or several calendars together. The result says whether a date is a business day, steps to the next, the previous or the n-th one, and counts them. Every answer carries the weakest evidence of the days it looked at. A date outside the range of a calendar is refused, and nothing is extrapolated.
- The engine adjusts dates. `adjust` moves one date by a business-day convention, with one calendar or several. A modified convention never looks into the next month, so it still has an answer at the end of a calendar. `adjust_schedule` moves the dates of a whole schedule, each one alone, with one convention for the first date, one for the last and one for those in between. When two dates land on the same day, the schedule is refused, and no period is dropped without a word. `chained_dates` gives the dates of `FRN`.
- Schedules on a roll. `roll_date` gives the day of a roll in one month, and `schedule` and `shift` take a `roll` instead of `end_of_month`. A schedule on the 30th goes from 28 February to 30 May, which its dates alone do not say. A schedule whose first day is not on the roll is refused and not moved.
- The dates that the engine reaches are compared with QuantLib 1.44.1: business days, by a convention or by steps, the rolls `IMM` and `SFE`, and adjusted schedules. `NEAREST` is left out, because QuantLib has another rule under that name. `FRN` and `IMMNZD` have no counterpart that is known.
- The verification report of a release has a section "Not adopted yet". It lists what newer releases of the sibling registries changed and this registry did not adopt, such as calendars with a longer range. A release stops when a sibling has changed or withdrawn something that it would ship.

### Changed

- Schema version 1.2.0. Every released file stays valid.
  - A business-day adjustment whose `direction` is `nearest` must now have `following_weekdays`, the weekdays from which a date moves forward. No released file has used that direction.
  - `chained` marks a convention that counts each date from the one before it. It is a field of a business-day adjustment, and a kind of roll.
  - A roll that counts the weekdays of a month can start after a given day, with `after_day`.
- The record `ACT/ACT.ICMA` and the source notes now say plainly that one rule is an inference: where the regular periods behind an odd one are counted from. ICMA's text does not state it, and other texts count from another day. No value changes.
- The ISO 4217 list comes from iso4217 v2.0.2, and the list of markets from exchange-calendar v2.44.2. Their codes are the same.

## [0.3.0] - 2026-12-27

### Added

- Frequencies in `conventions.json`: `D`, `W`, `M`, `Y` and `T`, one record for each unit of time. "Every 3 months" is `M` with a multiplier of 3, which the user of the data gives.
- Stubs: `ShortInitial`, `LongInitial`, `ShortFinal` and `LongFinal`. They say where a schedule puts the days that do not fill a regular period.
- The engine builds schedules. `schedule` cuts the time between two dates into periods, from a frequency, a multiplier and, when they do not fill it, a stub. `shift` moves one date by a number of periods. Every date is counted from one anchor, so a schedule that starts on the 31st does not drift to the 30th. Dates are unadjusted: weekends and holidays play no part. Each period also carries the regular periods that it lies in, and `periods_per_year` says how many of them make a year.
- `ACT/ACT.ICMA`, the customary day count of fixed-rate bonds outside the US dollar. The record also covers the FpML code `ACT/ACT.ISMA`, because the formula is the same. The engine computes it: `year_fraction` takes the `schedule` and the `frequency`. It reproduces the amounts that ISDA published for this method in 1998 and the fractions that SIX prints in its guide to accrued interest. For some odd periods the sources disagree on where regular periods are counted from: `docs/source-notes.md` says what the registry does and when that matters.
- `BUS/252`, business days divided by 252, as data. The contract names the calendar. The engine refuses this record until it can count business days.
- Schedules and `ACT/ACT.ICMA` are compared with QuantLib 1.44.1, on fixed lists at every change and on random cases every week. They have the same dates, and the same fractions once QuantLib is given the same regular periods.

### Changed

- Schema version 1.1.1. The descriptions say how `period_length_times_frequency` treats an odd period, and what the inputs `schedule`, `frequency` and `business_calendar` are. The rules are the same, so every valid file stays valid. The denominator `leap_day_dependent` stays reserved, now without a promised date.
- ICMA's own version of `ACT/365L` gets no record for now. The source notes promised one, but no public ICMA text was found that states the rule.
- The ISO 4217 list comes from iso4217 v2.0.0. It counts fourteen more codes as active, such as `XAU`, `XDR` and `XTS`, so the coverage universe of currency conventions grows from 164 to 178.
- The ISO 3166 and ISO 10383 lists come from iso3166 v1.15.10 and iso10383 v1.2.0. Their codes are the same.
- The packages this repository uses for its checks are looked up in a database of known vulnerabilities on each push and every day.
- Each verification report in `docs/` has its SHA-256 beside it.

## [0.2.0] - 2026-12-25

### Added

- The first day counts in `conventions.json`: `1/1`, `ACT/360`, `ACT/364`, `ACT/365.FIXED` and `ACT/365L`. Each one was read in a public document, the Regulatory Oversight Committee's technical guidance on derivatives data elements, and names the row.
- The 30/360 family, from the same document: `30/360` (Bond Basis), `30/360.US.EOM`, `30E/360`, `30E/360.ISDA` and `30E+/360`. The document gives two rules under the name 30/360, so there are two records.
- `ACT/ACT.ISDA` and `ACT/ACT.AFB`, checked against worked examples that ISDA published in 1998.
- `NL/365`. The document does not say whether a 29 February at the end of a period counts. The record leaves it out, as QuantLib does.
- `tools/quantlib_oracle.py`, which compares every convention that QuantLib also has with what QuantLib 1.44.1 gives. The records name the comparison and its range, and `docs/divergence_triage.json` explains the one difference. A weekly workflow runs QuantLib itself on new dates.
- The names of QuantLib's day counters are now part of the coverage universe of day counts. `Actual/365.25` is ruled out, because no public standard defines it, and so is `Simple`, which is not a market convention.
- Property tests of every day count: a fraction is never negative and never shrinks when the period grows, and a period can be cut in two for the conventions where that holds.
- `docs/source-notes.md`, which says where sources disagree or leave a question open, and what the registry does about it.
- Schema version 1.1.0. A day count can depend on the end of its calculation period: denominator `leap_year_of_period_end`, with the input `period_end`.
- `fin_conventions`, a reference engine in Python. `year_fraction` computes a year fraction from a day-count record, as an exact fraction of two integers. It reads the formula from the record, and raises an exception for a formula it does not implement or an input that is missing.
- The engine computes the 30/360 family, ACT/ACT ISDA and ACT/ACT AFB. `year_fraction` takes a `termination_date` for the conventions that need one. The two ACT/ACT reproduce the worked examples ISDA published in 1998.

### Changed

- The schema says exactly which 29 February `actual_days_excluding_feb_29` leaves out: each one after the start date and up to the end date included. The denominator `leap_day_dependent` can't be used: it is reserved until the registry states which leap day counts.
- The schema also says exactly how the 30/360 rules work and in which order, and how the denominators `split_by_calendar_year` and `whole_years_then_remainder` count.
- The release manifest also lists the engine, its reference values, the source notes and the verdicts on differences with QuantLib.
- The ISO 3166 list comes from iso3166 v1.15.7. Its codes are the same.

## [0.1.0] - 2026-12-23

The foundation of the registry. It holds no conventions yet: the data files are valid and empty.

### Added

- `schema.json`, schema version 1.0.0, for the three layers: conventions as parameters, dated market facts, and fixing definitions. Every value will carry its source, its status and how it was verified.
- `conventions.json`, `markets.json` and `fixings.json`, empty until the first conventions arrive.
- The closed lists that coverage is measured against: the FpML codes for day counts, business-day conventions, rolls, periods, stubs and compounding, the ISO 4217 currencies, and the markets of exchange-calendar.
- `tools/mic_aliases.json`, which maps the exchange-calendar markets that use an expired identifier to their current ISO 10383 MIC, with the evidence for each. A MIC is in use when ISO 10383 marks it `ACTIVE` or `UPDATED`.
- `tools/validate.py`, which refuses contradictory records, broken references, and evidence labels that do not match what they rest on. QuantLib is never the only evidence for a formula, and never evidence for a market fact.
- `tools/check_coverage.py`, which counts what is recorded, ruled out or missing for every concept.
- `registry_release.schema.json`, which describes the manifest of a release: every file with its size and SHA-256, and where each vendored list comes from.
- `tools/check_release.py`, which holds the version, this changelog and the files to each other.
- `scripts/release.sh`, which tags a version only when every check passed and CI succeeded for that exact commit. Each release has a verification report in `docs/`.
- A daily workflow that reports an overdue review, a missed recheck date, or a sibling registry whose codes have changed.
- `NOTICE`, with the terms of the FpML code lists.
