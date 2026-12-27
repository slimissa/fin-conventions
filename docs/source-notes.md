# Source notes

Some sources disagree with each other, or leave a question open. This page says what each one states, where to read it, and what the registry does about it. It describes the texts and does not reprint them.

**The CDE guidance** below is *Harmonisation of critical OTC derivatives data elements (other than UTI and UPI): Revised CDE Technical Guidance – version 4*, published by the Regulatory Oversight Committee in December 2025 (ROC/2025/31): [public PDF](https://www.leiroc.org/publications/gls/Final_ROC202531-Revised-CDE-Technical-Guidance-Version-4.pdf), read on 2026-12-24. Its Table 4 sets the names that ISO 20022, FIX and FpML give to a day count side by side. Page numbers are the printed ones. "Section 4.6.1" is the one in the 2021 ISDA Definitions, a licensed text that this project has not read.

**The ISDA memo** is *EMU and Market Conventions: Recent Developments*, published by ISDA on 25 November 1998 (BS:9951.1): [public PDF](https://www.isda.org/a/AIJEE/1998-ISDA-memo-%E2%80%9CEMU-and-Market-Conventions-Recent-Developments%E2%80%9D.pdf), read on 2026-12-24. Its section 4 has worked examples for three ACT/ACT methods.

## BUS/252

The sources cite different paragraphs of section 4.6.1 for the same convention.

| Source | Paragraph |
| --- | --- |
| [FpML day count scheme, version 2-3](https://www.fpml.org/coding-scheme/day-count-fraction-2-3.xml), read on 2026-12-24 in the code list archive this registry extracts from | (v), the paragraph of `ACT/360` |
| CDE guidance, row A018, page 182 | (x) |
| [ISDA's response to the consultation on the guidance](https://www.isda.org/a/HAxgE/ISDA-Response-to-ROC-CDEv3-Consultation-103122.pdf), 31 October 2022, read on 2026-12-24 | (x) |

Two sources agree, and one of them is ISDA itself. **The registry will cite (x).** The record comes with phase F2, because the convention counts business days and needs a calendar.

## ACT/365L

The numerator is not in doubt: the actual number of days. The sources differ on when the year has 366 days.

| Rule | A year of 366 days when | Where |
| --- | --- | --- |
| ISDA | The calculation period ends in a leap year | CDE guidance, row A009, pages 174-175, FpML column. The FIX column says the same. So does [ISDA's response](https://www.isda.org/a/HAxgE/ISDA-Response-to-ROC-CDEv3-Consultation-103122.pdf), read on 2026-12-24 |
| ISO 20022 | The coupon is paid in a leap year | The same row, ISO 20022 column |
| ICMA, as reported | Annual coupons: the period contains a 29 February. Other frequencies: the period ends in a leap year | Secondary sources only, such as the [OpenGamma Strata documentation](https://strata.opengamma.io/day_counts/), read on 2026-12-24 |

- **End of the period or payment date.** The first two rules differ when a period ends on 31 December and its coupon is paid in January, and one of the two years is a leap year.
- **The ICMA rule.** This project has not found it in a text that ICMA publishes. The difference shows on annual coupons that fall in January or February. From 1 February 2023 to 1 February 2024, the year has 366 days under the ISDA rule and 365 under the reported ICMA rule. From 1 February 2024 to 1 February 2025, it is the other way round.

**The record `ACT/365L` holds the ISDA rule**, because its `id` is the FpML code, which FpML defines by the ISDA text. It needs `period_end`: interest that accrues inside a period ends before the period does, and the end of the accrual could fall in another year. The ICMA rule will get a record of its own in phase F2.

## NL/365

The CDE guidance, row A014, page 181, says that 29 February is left out of the count. It does not say what happens when a period starts or ends on that day. It names no FpML code and no ISDA paragraph.

The formula is `actual_days_excluding_feb_29`. It leaves out each 29 February that falls after the start date and up to the end date included:

| Period | Days counted |
| --- | --- |
| 28 February to 29 February 2024 | 0 |
| 29 February to 1 March 2024 | 1 |

**The record `NL/365` does the same**, and rests on two sources for it. QuantLib 1.44.1 gives these numbers of days, and `tools/quantlib_oracle.py` compares the two on every change. The [OpenGamma Strata documentation](https://strata.opengamma.io/apidocs/com/opengamma/strata/basics/date/DayCounts.html), read on 2026-12-24, says that the first day is left out and the last one counted. The class of the record is `reference_compared`, because the defining document alone does not settle the question.

`ACT/ACT.AFB` treats a 29 February at the ends of a period the other way round: see [its section](#actactafb).

## ACT/365.25

**There is no record, because no public standard was found that defines it.** These were searched:

- the [FpML day count scheme, version 2-3](https://www.fpml.org/coding-scheme/day-count-fraction-2-3.xml), whose codes are in `tools/fpml/day_count_fraction.json`, read on 2026-12-24
- the CDE guidance, Table 4, read on 2026-12-24
- the [FIX code set for day counts](https://orchimate.org/fixtrading/fix-latest/codeSets/CouponDayCountCodeSet), read on 2026-12-24

Software libraries do offer it. The [OpenGamma Strata documentation](https://strata.opengamma.io/day_counts/), read on 2026-12-24, lists it without naming a source. The registry records a convention only when a real text defines it (D9 in [ADR 0001](decisions/0001-registry-charter.md)). QuantLib has it under two names, `Actual/365.25` and `Actual/365.25 (inc)`, and both have the verdict `out_of_scope` in `conventions.json`.

## 30/360: one name, two rules

Row A001 of the CDE guidance, pages 166-168, gives two rules under one name. Both columns count 30-day months, and both treat the 31st the same way. They differ at the end of February.

| Column | The last day of February | Record |
| --- | --- | --- |
| FpML (the ISDA text, Bond Basis) | Never moved | `30/360` |
| FIX | Becomes the 30th, if the investment pays at the end of the month | `30/360.US.EOM` |

From 28 February to 31 March 2007, the first counts 33 days and the second 30.

**The registry has two records.** `30/360.US.EOM` always applies the rules for February, and its `id` says so. For an investment that does not pay at the end of the month, only the two FIX rules about the 31st are left, and these are the rules of `30/360`. So use that record. One record with a switch would give a wrong result to anyone who overlooks the switch.

## 30E/360.ISDA and the termination date

Row A007 of the CDE guidance, pages 171-172, turns the last day of February into the 30th at both ends of a period, with one exception: the end date stays as it is when it is the termination date of the transaction. The ISO 20022 and FIX columns say the same about the maturity date.

The two dates of a period do not show whether the transaction ends there, so the record needs `termination_date`. From 31 August 2006 to 28 February 2007, the result is 180 days, or 178 if the transaction ends on that day.

## 30E+/360

Row A016 of the CDE guidance, page 182, says two things about February in its ISO 20022 column. It first treats the last day of February as the 30th. It then says that the method equals the FIX one, and the FIX rules do not mention February at all.

**The record follows the FIX column**, which is a complete rule: a 31st at the start becomes the 30th, and a 31st at the end becomes the 1st of the next month. The guidance gives no FpML code and cites no ISDA paragraph.

## 30/360 conventions and equal dates

Taken literally, some of these formulas give a length to a period that starts and ends on the same day:

| Convention | Day | Days, taken literally |
| --- | --- | --- |
| `30E+/360` | 31 January | 1 |
| `30E/360.ISDA`, ending on that day | 29 February 2024 | -1 |
| `30E/360.ISDA`, ending on that day | 28 February 2023 | -2 |

None of the texts read here mentions this case. **The registry gives 0 to equal dates in every 30/360 convention**, because an empty period earns nothing. QuantLib gives the last two results of the table, and `docs/divergence_triage.json` records the difference.

## ACT/ACT.AFB

The CDE guidance, row A010, page 176, and page 3 of the ISDA memo describe the same method. Whole years are counted back from the end of the period, and what is left is divided by 366 if it contains a 29 February, otherwise by 365. A step back from 28 February lands on 29 February in a leap year.

**Neither says whether a 29 February counts when it is the last day of what is left.** The memo counts days from the first day included to the last day excluded, but says so only for the numerator. From 28 February 2004 to 29 February 2008, four years lead back to 29 February 2004, and one day is left:

| Source | Result | A 29 February on the last day |
| --- | --- | --- |
| This registry | 4 + 1/365 | Does not count, like the last day of any period |
| QuantLib 1.44.1, compared by `tools/quantlib_oracle.py` | 4 + 1/365 | Does not count |
| [OpenGamma Strata documentation](https://strata.opengamma.io/apidocs/com/opengamma/strata/basics/date/DayCounts.html), read on 2026-12-24 | 4 + 1/366, in a table of examples | Counts, going by that example. The same page says that the last day is excluded, and the [source code](https://github.com/OpenGamma/Strata/blob/main/modules/basics/src/main/java/com/opengamma/strata/basics/date/StandardDayCounts.java) excludes it, which gives 4 + 1/365 |

Strata also steps back differently on purpose. It rejects ISDA's rule for 28 February and lets only 29 February land on the end of February. From 28 February 2004 to 28 February 2008 it gives 4, where the ISDA rule gives 4 + 1/365. The record follows the ISDA rule, because the CDE guidance repeats it.

This boundary is the opposite of the one in `NL/365`, where a 29 February on the last day is left out and one on the first day is not. The two conventions come from different texts.

## An apparent error in the ISDA memo

On page 6, the memo's third example has a second period from 15 July 2003 to 15 January 2004. For the ISDA method it divides all 184 days by 365 and prints £504.11. The period runs into 2004, a leap year, and the memo's own description of the method on page 3 splits it: 170 days in 2003 and 14 in 2004. That gives 170/365 + 14/366, or £504.00. The fourth example, on page 7, splits such a period correctly.

The registry follows the description, and `tests/fixtures/engine/published.json` leaves this amount out. The engine reproduces every other ISDA and AFB amount in the memo's section 4.

## Frequencies

FpML and the CDE guidance both write a frequency as a unit and a number: every 3 months is the unit month with a multiplier of 3. **The registry has one record for each unit**, and the caller gives the number. The units are the types `PeriodEnum` and `PeriodExtendedEnum` of the FpML 5.14 schema, read on 2026-12-26 in the archive that ISDA distributes after a sign-in.

The CDE guidance, pages 49-50, has two values that no record holds, because neither gives a schedule:

- `ADHO` is for irregular payments. No rule can produce their dates.
- `DAIL` with a multiplier of 0 is for payments within one day. The guidance is about reporting, and a schedule of dates has nothing shorter than a day.

## Schedules

**Every date is counted from one anchor, never from the date before it.** One month after 31 August is 30 September. Two months after it is 31 October when counted from 31 August, and 30 October when counted on from 30 September. A schedule made step by step loses the end of the month and never gets it back.

SIX states this rule in public, for accrued interest on bonds: *Guide to the Calculation of Accrued Interest on SWXess*, version 5.0.1 of 21 January 2025, section 3.1, page 6 ([PDF](https://www.six-group.com/dam/download/the-swiss-stock-exchange/trading/trading-provisions/clearing-and-settlement/guide-to-calculation-of-accrued-interest-on-swxess.pdf), read on 2026-12-26). It counts multiples of months from an anchor date, warns against counting from the previous date, and takes the last day of a month that is too short.

**The user of the engine always says whether dates stay at the end of the month.** The dates alone do not tell. A schedule that starts on 30 November 2023 with periods of 3 months can continue in two ways:

| Dates stay at the end of the month | Second date | Third date |
| --- | --- | --- |
| Yes | 29 February 2024 | 31 May 2024 |
| No | 29 February 2024 | 30 May 2024 |

The two agree on the second date, so nobody would notice a wrong guess before the third. `end_of_month` therefore has no default.

**A schedule shorter than one regular period is one short period, whatever the stub.** The FpML 5.14 schema, type `StubPeriodTypeEnum`, describes a short stub as the irregular period that is left, and a long one as that period combined with the regular one next to it. It does not say what a long stub is when there is no regular period to combine with. The registry then keeps what is left as it is. QuantLib gives the same dates.

FpML does not say what to do when a schedule does not divide evenly and no stub is given either. The engine refuses it, because any answer would be a guess.
