# fin-conventions: roadmap to perfection

As of 2026-12-23 (first written 2026-11-21) · Owner: Le P'tit · Repo: `slimissa/fin-conventions`

Amended 2026-12-23 by control directives 001: `health.json` replaced by the qlf-sentinel client contract (D3), Layer B keyed by ACTIVE ISO 10383 MICs (D11), FpML universes corrected to the 5.14 Recommendation. Amended again in session F0c: US calendars follow control directives 002, and the integrity tools in §1.3 match what this registry needs. Amended on 2026-12-26 with control's decisions of 25 and 26 December.

Confidence tags: [Confirmed] = read in a primary source or a sibling repo today · [Likely] = strong inference · [Guess] = gap filled, verify before relying on it.

---

## 0. The goal in one paragraph

fin-conventions is the 7th QuantOS registry. It holds the conventions that turn dates into money: day-count fractions, business-day conventions, roll rules, frequencies, stubs, settlement cycles, money-market bases, spot lags and fixing definitions. **"Perfect" means three things, each machine-checked:** every value is correct against an outside reference, every value in the coverage universe is either present or carries an explicit verdict, and every claim in the docs is verified by CI. The benchmark is `slimissa/iso10383` v1.1.8: one JSON source of truth, everything else generated or checked against it, 18 release gates, a verification report per release. [Confirmed: iso10383 README and `docs/v1.1.8-verification.md`]

---

## 1. Definition of Done: what "perfect" means here

A release is "perfect" only when every line below is true **and checked by a tool**, not by a person reading it.

### 1.1 Correctness

- [ ] Every day-count convention agrees with **QuantLib (pinned)** on the full oracle grid (section 5), or the disagreement has a triage verdict in `docs/divergence_triage.json`.
- [ ] Every formula has **published worked examples** where a public source has them, stored as fixtures with their citation.
- [ ] **Property-based tests (Hypothesis)** pass on every push and, on many more dates, every week. The weekly run also compares 100,000 random date pairs with QuantLib. The properties: fraction ≥ 0, additivity where the convention promises it, ACT/360 ≥ ACT/365F, 30E/360 ≤ 360 days a year, and so on.
- [ ] Year fractions are returned as an **exact rational** (`numerator/denominator`, integers) plus a convenience float. The cross-language fixture compares integers, never floats with a tolerance.
- [ ] Every dated value (settlement cycle, spot lag, money-market basis) cites the **issuer's own document** in `note`, with `effective_from`.
- [ ] Zero `[Guess]`-level data. Unknown means `unconfirmed` + `recheck_date`, `predicted`, or a triage verdict.

### 1.2 Full coverage

Coverage is defined against a **closed, vendored universe**, so "full" is a number a script computes, not an opinion.

| Concept | Universe (vendored, with `review_by`) | Full coverage = |
| --- | --- | --- |
| Day count | FpML `dayCountFractionScheme` 2-3 (13 codes [Confirmed]) + QuantLib day counters (vendored in F1) | Every value implemented, or `out_of_scope` with a reason |
| Business-day convention | FpML 5.14 `BusinessDayConventionEnum` (8 codes [Confirmed]) | Same |
| Roll convention | FpML 5.14 `RollConventionEnum` (46 codes: EOM, FRN, IMM family, SFE, TBILL, NONE, day-of-month 1 to 30, weekdays [Confirmed]) | Same |
| Frequency / period | FpML 5.14 `PeriodExtendedEnum` (5 codes [Confirmed]) | Same |
| Stub | FpML 5.14 `StubPeriodTypeEnum` (4 codes [Confirmed]) | Same |
| Compounding method | FpML 5.14 `CompoundingMethodEnum` (4 codes: Flat, None, Straight, SpreadExclusive [Confirmed]) | Same |
| Settlement cycle | Every MIC in exchange-calendar (74 today [Confirmed]), mapped to its ACTIVE ISO 10383 MIC through `tools/mic_aliases.json`, × instrument class | Dated value or verdict for every pair |
| Money-market basis, spot lag | Every circulating ISO 4217 currency in the iso4217 snapshot, and not every active code (control, 2026-12-29) | Dated value or verdict (`unpublished`, `no_market`) |
| Overnight RFR / fixing definition | Every benchmark whose administrator publishes a methodology (SOFR, €STR, SONIA, SARON, TONA, CORRA, AONIA, …) [Likely] | Definition fields complete, administrator document cited |

A coverage tool (`tools/check_coverage.py`) prints the ratio per concept. CI fails if any universe value has neither a record nor a verdict.

### 1.3 Engineering (the iso10383 bar)

- [ ] One JSON source of truth per layer; `schema.json` with its own schema version (two axes, as in iso4217's `axes.json`).
- [ ] Exports: SQL in 4 dialects (ANSI, PostgreSQL, MySQL, SQLite) tested on real PostgreSQL 15 and MySQL 8; CSV in 4 dialects; deterministic Parquet with the version in the footer; all `--check` drift-tested.
- [ ] Wrappers in Python, JavaScript, Go and Rust, each bundling a byte-identical copy of the JSON and running **one generic engine** driven by the data.
- [ ] A cross-language fixture: one JSON of queries, identical outputs from all four runners, `--strict` (a skipped suite fails).
- [ ] A command-line tool (`fincon`), as iso10383 has `iso10383_cli.py`.
- [ ] `scripts/release.sh` with the essential eight (E1–E8) and the hygiene rules (H1–H10), cited by ID from `docs/rules.md`.
- [ ] `registry_release.json` + schema (the only list of file hashes: no separate `checksums.json`), `tools/release_claims.json`, `docs/facts.json` with a generated README table, `check_mojibake.py`, `check_doc_links.py`, `check_recheck_dates.py`, `check_siblings_current.py`. Not used here: `check_stale_year_urls.py` and `check_expiring_sources.py`, which serve registries with fetchers. A legal source keeps its year for good; a doubtful value carries a `recheck_date` instead.
- [ ] **Date-driven checks run on a daily cron**, not only on push. In exchange-calendar today, `check_recheck_dates.py` runs only in `validate.yml` on push and PR. [Confirmed] fin-conventions fixes this from day one.
- [x] Vendored snapshots of iso4217, iso3166, iso10383, settlement-calendar and the FpML schemes, each with `review_by` and a freshness check.
- [ ] A verification report per release (`docs/vX.Y.Z-verification.md`) listing every gate and its exit code, as iso10383 does.
- [ ] ADRs in `docs/decisions/` for every binding choice; README "At a glance" table whose numbers are all machine-checked; "Known limitations" section.
- [ ] qlf-sentinel client contract CC-1 to CC-4 satisfied from the first release. A QLF manifest ships once a written QLF manifest spec exists.

---

## 2. Binding decisions (ADR 0001)

| # | Decision | Status |
| --- | --- | --- |
| D1 | Settlement calendars live in a separate registry, `settlement-calendar`. fin-conventions depends on it from phase F3. | Decided |
| D2 | One generic engine in 4 languages, driven by data; exact rational output. | Decided |
| D3 | QLF inclusion is decided later. The registry satisfies qlf-sentinel's client contract (CC-1 to CC-4) from its first release. `health.json` is withdrawn. | Decided, amended 2026-12-23 (DIR-001-A) |
| D4 | Name `fin-conventions` everywhere (repo, PyPI, npm, crates.io). All three names were unregistered on 2026-11-21. [Likely] | Decided |
| D5 | Formulas are data: each convention is a parameter set, not prose and not code. Clarification of 2026-12-28: the rule is data, and its inputs, such as the schedule and the frequency of ACT/ACT ICMA, still come from the call. The record lists them in `needs`. | Decided |
| D6 | Identifiers = FpML codes where they exist; aliases carry QuantLib names and the defining document's section. | Decided |
| D7 | ISDA and ICMA texts are licensed: the registry cites document, version and section, never the text. | Decided |
| D8 | Full coverage is measured against vendored universes; every universe value has a record or a verdict once its phase is reached. | Decided |
| D9 | A data decision is accepted only if it keeps traceability to real-world texts as high as possible and preserves trust in them. | Decided 2026-12-22 |
| D10 | Rust: committed `Cargo.lock` plus a daily scheduled `cargo audit`, from F4b. | Decided |
| D11 | Layer B is keyed by an ISO 10383 MIC in use (`ACTIVE` or `UPDATED`, ADR 0002). exchange-calendar MICs that are EXPIRED are mapped through a committed alias table; an unmapped or an unused entry fails CI. | Decided 2026-12-23 (DIR-001-B) |

---

## 3. Data layers

| Layer | File | Changes over time? | Example record |
| --- | --- | --- | --- |
| A. Vocabulary and formulas | `conventions.json` | Only per defining-document version | `ACT/ACT.ICMA`: numerator rule, denominator = period length × frequency, needs schedule |
| B. Market facts | `markets.json` | Yes, `effective_from` lists | US equity settlement T+2 → T+1 from 2024-05-28 [Confirmed: SEC rule] |
| C. Fixing definitions | `fixings.json` | Occasionally | SONIA: administrator BoE, publication lag, day-count basis |

### 3.1 Day-count record: formula as parameters

```json
{
  "id": "30E/360.ISDA",
  "family": "30/360",
  "aliases": {"quantlib": "Thirty360(Thirty360.German)", "document": "2006 ISDA Definitions §4.16(h)"},
  "numerator": {"kind": "thirty_360", "d1_rules": ["d1_31_to_30", "d1_eom_feb_to_30"], "d2_rules": ["d2_31_to_30", "d2_eom_feb_to_30_unless_termination"]},
  "denominator": {"kind": "fixed", "days": 360},
  "needs": ["termination_date"],
  "source": {"document": "2006 ISDA Definitions", "section": "4.16(h)", "licensed": true},
  "verification": {"class": "reference_compared", "reference": "QuantLib", "coverage": [...]}
}
```

[Guess: the QuantLib alias and the section number above are illustrations; F1 verifies each one against the real documents.]

The engine has one implementation per `numerator.kind` and per rule. Adding a convention means adding data and, at most, one new rule.

---

## 4. Phases

Each phase is one or more executor sessions in the fixed prompt format, ending with evidence, "Deviations and Limits" and the tarball.

| Phase | Delivers | Exit gate (all machine-checked) | Release |
| --- | --- | --- | --- |
| **F0 Scaffold** | Repo shape copied from iso4217 / iso10383; schema 1.0.0; every integrity gate; daily cron; `release.sh`; vendored iso4217, iso3166, iso10383, exchange-calendar and FpML universes; ADR 0001; qlf-sentinel client contract CC-1 to CC-4 | Empty data validates; CI green; `DRY_RUN=1` release passes; every gate has a test that makes it fail (H10) | 0.1.0 |
| **F1 Day count, core** | `1/1`, `ACT/360`, `ACT/364`, `ACT/365.FIXED`, `ACT/365L`, `NL/365`, `30/360`, `30/360.US.EOM`, `30E/360`, `30E/360.ISDA`, `30E+/360`, `ACT/ACT.ISDA`, `ACT/ACT.AFB`; Python reference engine; ACT/365.25 is out of scope, no public standard defines it (docs/source-notes.md) | QuantLib oracle grid green or triaged; Hypothesis invariants green; exact rationals | 0.2.0 |
| **F2 Schedules and ACT/ACT ICMA** | Frequency, stubs (short or long, first or last), schedule generation, ACT/ACT ICMA, BUS/252 as data only (it needs calendars). ICMA's own version of `ACT/365L` is not there, because no public ICMA text was found that states its rule (docs/source-notes.md). **CTO decision of 2026-12-27:** the regular periods behind an odd one are counted from the anchor of the schedule, and the record and the source notes say that this is an inference | Schedule fixtures against QuantLib; ICMA worked examples where public | 0.3.0 |
| **F3 Business days and rolls** | **Done.** F3a: the calendars of settlement-calendar v0.5.0, stepping, and the adjustment of one date by six conventions. F3b: `FRN` from public bond terms, the rolls, schedules on a roll, adjusted schedules. F3c: a sibling release is adopted within 30 days, and stops a release here only when it changes or withdraws what is shipped (ADR 0003). The rolls `IMMCAD`, `IMMAUD` and `TBILL` moved to F5: their dates depend on holidays of Montreal, Toronto and Sydney, and of the US Treasury's auctions, for which no calendar is vendored. Together: Following, Modified Following, Preceding, Modified Preceding, Nearest, None; EOM, IMM family, day-of-month rolls; joint calendars via settlement-calendar. An adjusted date carries the **weakest** evidence of the days it examined, in the order published, rule_derived, tentative, predicted, unconfirmed. A schedule that goes past the range of its calendar fails; nothing is extrapolated. The range is read from the calendar, never assumed. F3 implements stepping (next and previous business day, add, count) on the vendored data. It refuses a built file whose `meta.format_version` has a major other than 2. An adjusted date that looked at a doubtful day is doubtful, open days included | **Needs settlement-calendar S1 (0.2.0)**; adjustment fixtures on `EUTA`, `NYFD`, `GBLO`, `JPTO` and their joins. `USNY` is a calendar of its own, with its own evidence, never mapped to `NYFD`. `US-SIFMA-SETTLEMENT` is used for bond settlement, and `USGS` only where a contract defines its days by SIFMA's trading recommendations. Stepping reproduces settlement-calendar's reference rows. F3 vendors the settlement-calendar **release** that exists when it starts, never `main` | 0.4.0 |
| **X-fin Open points** | **Done.** The note of `FRN` names the other rule at the end of a month, currency conventions are measured against the circulating currencies, and the numbers in "Known limitations" are generated | The README equals what `gen_facts.py` computes | with 0.5.0, after F4a |
| **F4 Distribution** | SQL ×4, CSV ×4, Parquet; JS, Go and Rust engines; cross-language fixture; `fincon` CLI. F4a: a second `FRN` record, for the other rule at the end of a month. The dependency audit blocks also for the packages that only the comparison with QuantLib uses, and should not. The declarations of qlf-sentinel's contract, the release baseline included, once they are adopted and checked | All four runners agree byte for byte, `--strict`; dialect tests on real PostgreSQL and MySQL | **1.0.0** |
| **F5 Coverage close-out, Layer A** | Every remaining FpML scheme value implemented or `out_of_scope`; BUS/252 complete; the rolls `IMMCAD`, `IMMAUD` and `TBILL`, which need calendars from settlement-calendar | `check_coverage.py` = 100% for Layer A | 1.1.0 |
| **F6 Settlement cycles (Layer B)** | Dated cycles for all 74 exchange-calendar MICs × instrument classes, from regulators and CSDs (SEC, ESMA, FCA, SEBI, …); EU/UK/CH move to T+1 recorded with sources [Likely: 2027-10-11, verify] | Every pair has a value or verdict; recheck dates on every announced change | 1.2.0 |
| **F7 Currency conventions (Layer B)** | Money-market basis and spot lag for every circulating ISO 4217 currency. Codes for funds, metals, units of account and tests are active too and stay out, because these conventions belong to currencies in use (control, 2026-12-29); FX spot rules (USD holiday rule) using settlement-calendar. JPY conventions use `JPTO` | Every circulating currency has a value or verdict | 1.3.0 |
| **F8 Fixing definitions (Layer C)** | Overnight RFRs and remaining IBORs: administrator, publication lag, day-count basis, lookback and observation-shift options. A fixing points to a publication calendar in settlement-calendar (kind `benchmark_publication`, for example `US-NYFED-SOFR`); publication dates are never stored here. SOFR uses `US-NYFED-SOFR`, never `USGS`. A date in such a calendar is the day the rate is **for**; the publication delay is stored here | Every benchmark cites its administrator's methodology | 1.4.0 |
| **F9 Publication and QLF** | PyPI, npm, crates.io; QLF manifest regenerated at the tag; `registries.lock` entry | Published packages pass the cross-language fixture from the registry, not the repo | 1.5.0 |

---

## 5. The correctness machinery

### 5.1 Oracle grid (F1 onward)

- **Dates:** every pair (d1, d2) in a grid that covers every month-end, 28/29 February, 30/31 days, year boundaries, leap years 1904 / 2000 and the common year 2100, and same-day pairs. Dates start in 1901, the first year QuantLib supports. About 50k pairs. [Guess: tune the size in F1]
- **Reference:** QuantLib-Python, pinned in `constraints-divergence.txt`. The fixture file is generated by a script and committed; CI regenerates it in the weekly divergence workflow and diffs it.
- **Verdicts:** `library_error`, `registry_error`, `convention_difference`, `unpublished`, as in exchange-calendar.

### 5.2 Published examples

Where an authority publishes worked examples (ICMA, a central bank, a CSD rulebook), they become fixtures with citations. A published example beats the library: if QuantLib disagrees with a published example, the verdict is `library_error`.

### 5.3 Property tests

Hypothesis invariants per family, run in CI with a fixed seed and in the weekly workflow with a fresh one.

### 5.4 Exact arithmetic

The engine works in integers. A float appears only at the API edge. The fixture stores `[numerator, denominator]` reduced to lowest terms.

---

## 6. Sources

| Source | Use | Licence note |
| --- | --- | --- |
| ISDA Definitions (2006, 2021) | Defining document for most day counts and BDCs | Licensed: cite section only [Likely] |
| ICMA rules | ACT/ACT ICMA, bond conventions | Largely members-only [Likely] |
| FpML coding schemes and schema enumerations | Identifiers and the coverage universe | FpML Public License 3.0; schemes public, schemas need an ISDA sign-in [Confirmed] |
| Regulators and CSDs (SEC, ESMA, FCA, SEBI, DTCC, Euroclear, …) | Settlement cycles | Public |
| Benchmark administrators (NY Fed, ECB, BoE, SIX, BoJ, …) | Fixing definitions | Public |
| QuantLib | Reference implementation | BSD-style licence; used as an oracle, no code copied [Likely] |

When a site blocks the fetcher, the session asks Le P'tit to save the page as a PDF in Firefox and gives him the exact URLs.

---

## 7. Known risks

| Risk | Mitigation |
| --- | --- |
| Licensed defining documents can't be quoted | Cite sections; worked examples from public sources; QuantLib as oracle |
| QuantLib itself is wrong on an edge case | Published examples outrank the library; triage verdict `library_error` |
| Scope creep into a pricing library | The registry computes year fractions, schedules and adjusted dates only. No discounting, no curves |
| Coverage universe moves (FpML adds values) | Vendored scheme with `review_by`; daily cron catches expiry |
| Settlement-calendar slips and blocks F3 | F1–F2 need no calendar; F3 waits, nothing else does |

---

## 8. What this roadmap does not cover

- Pricing, discounting, curve building.
- Fixing **values** (rates). Only the definitions.
- Settlement calendars themselves (see `settlement-calendar-ROADMAP.md`).
- Sequencing against the other registries (see `PARALLEL-BUILD-PLAN.md`).
