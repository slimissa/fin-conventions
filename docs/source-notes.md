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

Two sources agree, and one of them is ISDA itself. **The record `BUS/252` cites (x).** It holds the formula, and the contract says which calendar to count with. The engine counts business days, but does not use them in a day count yet, so it refuses this record. It will compute it in phase F5.

## ACT/365L

The numerator is not in doubt: the actual number of days. The sources differ on when the year has 366 days.

| Rule | A year of 366 days when | Where |
| --- | --- | --- |
| ISDA | The calculation period ends in a leap year | CDE guidance, row A009, pages 174-175, FpML column. The FIX column says the same. So does [ISDA's response](https://www.isda.org/a/HAxgE/ISDA-Response-to-ROC-CDEv3-Consultation-103122.pdf), read on 2026-12-24 |
| ISO 20022 | The coupon is paid in a leap year | The same row, ISO 20022 column |
| ICMA, as reported | Annual coupons: the period contains a 29 February. Other frequencies: the period ends in a leap year | Secondary sources only, such as the [OpenGamma Strata documentation](https://strata.opengamma.io/day_counts/), read on 2026-12-24 |

- **End of the period or payment date.** The first two rules differ when a period ends on 31 December and its coupon is paid in January, and one of the two years is a leap year.
- **The ICMA rule.** This project has not found it in a text that ICMA publishes. The difference shows on annual coupons that fall in January or February. From 1 February 2023 to 1 February 2024, the year has 366 days under the ISDA rule and 365 under the reported ICMA rule. From 1 February 2024 to 1 February 2025, it is the other way round.

**The record `ACT/365L` holds the ISDA rule**, because its `id` is the FpML code, which FpML defines by the ISDA text. It needs `period_end`: interest that accrues inside a period ends before the period does, and the end of the accrual could fall in another year.

**The ICMA rule has no record.** This page once promised one for phase F2, and that promise is withdrawn. No text that ICMA publishes was found that states the rule, and secondary sources are not enough for a record (D9 in [ADR 0001](decisions/0001-registry-charter.md)). The schema keeps the denominator `leap_day_dependent` for it, and no record may use that one.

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

## ACT/ACT ICMA

The days are divided by the length of the regular coupon period they fall in, and by the number of such periods in a year. The question is what an odd period, at the start or the end of a bond, is divided by. Four public texts answer it:

| Text | What it states |
| --- | --- |
| [ICMA Primary Market Handbook, Appendix A5](https://www.icmagroup.org/assets/documents/ICMA-PMH-Appendix-A5-March-2022.pdf), March 2022, sections 1.2 and 1.3, pages A5-2 and A5-3, read on 2026-12-27 | Days are measured in periods that run between the days and months on which interest is normally paid. An accrual longer than one such period is split between the two it touches. A note says that the wording can be extended to longer accruals |
| CDE guidance, row A006, page 170 | An odd first or last coupon period is extended or split into periods of the regular length, and the results are added up. There is no limit to their number. The FIX column adds that regular coupons fall on the same day of the month where possible |
| ISDA memo, section 4, pages 4 to 9 | A short period is measured in one regular period that ends, or starts, with it. A long one is split, counting back from its last day at the start of the transaction, and forward from its first day at the end |
| SIX, [guide to accrued interest](https://www.six-group.com/dam/download/the-swiss-stock-exchange/trading/trading-provisions/clearing-and-settlement/guide-to-calculation-of-accrued-interest-on-swxess.pdf), version 5.0.1, sections 2.4, 3.1 and 3.2, pages 5 to 9, read on 2026-12-27 | The same split, with the dates counted in multiples of months from an anchor. The anchor is the next coupon date for an odd first period, and the date from which interest accrues for an odd last one |

### Which anchor

The regular periods behind an odd one are not in the schedule, so they have to be counted from somewhere. The texts do not agree on where.

| Counted from | Who |
| --- | --- |
| The anchor of the schedule, like every other coupon date | This registry, by inference. No text states it. ICMA's text and the CDE guidance name no anchor |
| The inner end of the odd period, where it meets the regular ones | SIX, page 6. The ISDA memo for long periods, pages 5 and 8. QuantLib 1.44.1, when its day counter is given a whole schedule that has a regular period |

Take a bond from 3 January 2019 to 31 October 2019 that pays every 4 months, with the odd period at the start. Its coupon dates are 28 February, 30 June and 31 October. The odd period runs from 3 January to 28 February, which is 56 days:

| Counted from | The regular period around it | Year fraction |
| --- | --- | --- |
| 31 October 2019, the anchor of the schedule | 31 October 2018 to 28 February 2019 | 56 / (3 × 120) = 7/45 |
| 28 February 2019, the inner end | 28 October 2018 to 28 February 2019 | 56 / (3 × 123) = 56/369 |

**The registry counts from the anchor of the schedule.** ICMA's periods run between the days on which interest is normally paid, and those are the same every year. For this bond they are the ends of February, June and October. 28 October is not one of them.

**This is an inference, and not something that ICMA's text says.** The text does not state where to count from before the first payment. The registry infers it from the sentence about the days on which interest is normally paid, and starts from ICMA because the convention is ICMA's own. The ISDA memo, for long periods, and SIX's guide do state a rule, and theirs is the inner end. The CTO accepted the registry's reading on 2026-12-27, on the condition that this page and the record say what it is.

**If you follow SIX's text, your accrued interest can differ from the registry's.** It does so only in one situation: a short month cut the inner end of the odd period short, and the schedule does not keep the end of the month. With `end_of_month=True` the two readings are the same. A measurement on 2026-12-27 shows how often they differ. It took random schedules that start between 1990 and 2039 and last 40 to 2,500 days, with periods of 1, 2, 3, 4, 6 or 12 months, each of the four stubs, and `end_of_month=False`. Each line has 40,000 odd periods:

| Day the schedule is counted from | The two readings differ | Largest difference |
| --- | --- | --- |
| Any day | 0.92% | 0.0082 of a year |
| The 28th to the 31st | 6.71% | 0.0082 of a year |

No published example found so far separates the readings. Both give all the amounts that the ISDA memo prints for this method, and all the fractions in SIX's figures 2 to 6. The memo's example 5 and SIX's figure 5 keep their dates at the end of the month.

QuantLib confirms the arithmetic, and not the choice of the anchor. `tools/quantlib_oracle.py` gives it one regular period at a time, which QuantLib counts from the anchor that the tool names. When it is given a whole schedule instead, QuantLib returns 56/369 for the bond above, as SIX's text would. That is another reading and not an error. For a schedule shorter than one regular period, that form mostly follows neither reading, so the registry does not compare with it.

### What the record covers

- **One record for two FpML codes.** `ACT/ACT.ICMA` is for the 2021 ISDA Definitions and `ACT/ACT.ISMA` for those of 2000 (CDE guidance, rows A006 and A015, pages 170-171 and 181-182). FpML sends both to Rule 251 of the same association, under its new name and its old one, so the formula is the same.
- **"ICMA Ultimo" is not another formula.** The ISO 20022 and FIX columns of row A015 describe it as the same method with coupons on the last day of the month, and the ISO 20022 one equates it with `ACT/ACT.ISMA`. FpML's own text in that row has no such rule. In this registry, `end_of_month=True` in the schedule says it. For coupons at the end of the month, set it with either code.
- **The number of regular periods in a year must be whole.** The formula multiplies by it, so the engine takes periods of 1, 2, 3, 4, 6 and 12 months and refuses any other. For those others, SIX (page 6) uses regular periods of one year, as in its figure 7 with a coupon every two years. The registry does not cover them.
- **Use unadjusted dates.** ICMA's appendix (page A5-2) says that the fraction was not designed for periods that move with business days. The CDE guidance (pages 170-171) says that the 2021 ISDA Definitions leave the ends of the periods unadjusted for it. Give the function the schedule as `schedule` returns it, also when the coupons are paid on [adjusted dates](#adjusted-schedules).
- **SIX's figure 5** has a caption that says "short" and "semi-annual", while its drawing and its formula are long and quarterly. `tests/fixtures/engine/icma.json` follows the formula.

## An apparent error in the ISDA memo

On page 6, the memo's third example has a second period from 15 July 2003 to 15 January 2004. For the ISDA method it divides all 184 days by 365 and prints £504.11. The period runs into 2004, a leap year, and the memo's own description of the method on page 3 splits it: 170 days in 2003 and 14 in 2004. That gives 170/365 + 14/366, or £504.00. The fourth example, on page 7, splits such a period correctly.

The registry follows the description, and `tests/fixtures/engine/published.json` leaves this amount out. The engine reproduces every other amount in the memo's section 4, for all three methods.

## Frequencies

FpML and the CDE guidance both write a frequency as a unit and a number: every 3 months is the unit month with a multiplier of 3. **The registry has one record for each unit**, and the caller gives the number. The units are the types `PeriodEnum` and `PeriodExtendedEnum` of the FpML 5.14 schema, read on 2026-12-26 in the archive that ISDA distributes after a sign-in.

The CDE guidance, pages 49-50, has two values that no record holds, because neither gives a schedule:

- `ADHO` is for irregular payments. No rule can produce their dates.
- `DAIL` with a multiplier of 0 is for payments within one day. The guidance is about reporting, and a schedule of dates has nothing shorter than a day.

## Schedules

**Every date is counted from one anchor, never from the date before it.** One month after 31 August is 30 September. Two months after it is 31 October when counted from 31 August, and 30 October when counted on from 30 September. A schedule made step by step loses the end of the month and never gets it back.

SIX states this rule in public, for accrued interest on bonds: *Guide to the Calculation of Accrued Interest on SWXess*, version 5.0.1 of 21 January 2025, section 3.1, page 6 ([PDF](https://www.six-group.com/dam/download/the-swiss-stock-exchange/trading/trading-provisions/clearing-and-settlement/guide-to-calculation-of-accrued-interest-on-swxess.pdf), read on 2026-12-26). It counts multiples of months from an anchor date, warns against counting from the previous date, and takes the last day of a month that is too short. For the regular periods behind an odd one, SIX names another anchor than this registry: see [ACT/ACT ICMA](#actact-icma).

**The user of the engine always says on which day of a month the dates fall**, either with `end_of_month` or with a [roll](#rolls). The dates alone do not tell. A schedule that starts on 30 November 2023 with periods of 3 months can continue in two ways:

| Dates stay at the end of the month | Second date | Third date |
| --- | --- | --- |
| Yes | 29 February 2024 | 31 May 2024 |
| No | 29 February 2024 | 30 May 2024 |

The two agree on the second date, so nobody would notice a wrong guess before the third. Neither answer is therefore a default, and giving none is refused.

**A schedule shorter than one regular period is one short period, whatever the stub.** The FpML 5.14 schema, type `StubPeriodTypeEnum`, describes a short stub as the irregular period that is left, and a long one as that period combined with the regular one next to it. It does not say what a long stub is when there is no regular period to combine with. The registry then keeps what is left as it is. QuantLib gives the same dates.

FpML does not say what to do when a schedule does not divide evenly and no stub is given either. The engine refuses it, because any answer would be a guess.

## Calendars

The engine knows no holiday itself. It reads the calendars of [settlement-calendar](https://github.com/slimissa/settlement-calendar), release v0.5.0, whose built file is copied here byte for byte as `tools/settlement_calendar_snapshot.json`. That registry names the authority behind each date. Its page [Query semantics](https://github.com/slimissa/settlement-calendar/blob/v0.5.0/docs/query_semantics.md) says what each question means, and the engine was written from that page and not from its code. The questions and answers that settlement-calendar publishes for its own programs are copied here too, and the engine gives the same ones. The questions about cut-off times are left out, because the engine does not answer them.

**What the engine reads** in a calendar: its range, its weekends, how well each stretch of days is known, and the date, status and evidence of its closures, ad hoc closures and special openings. A day on which a system opens late or closes early is a business day.

**How evidence travels.** Each date is `published`, `rule_derived`, `tentative`, `predicted` or `unconfirmed`, from the strongest to the weakest.

| Answer | Its evidence |
| --- | --- |
| A closed day | The strongest reason to close it, because one is enough |
| An open day | That of the stretch of days around it. An open day in a predicted stretch is a prediction too: a holiday can still be created |
| Several calendars, all of which must be open | The weakest of all for an open day, and the strongest of the closed ones for a closed day |
| Several calendars, one of which must be open | The strongest of the open ones for an open day, and the weakest of all for a closed day |
| A step, a count or an adjusted date | The weakest of the days that were looked at |

A result that rests on a `tentative`, `predicted` or `unconfirmed` day is marked as doubtful.

**A date outside the range of a calendar fails**, and so does a step that would leave it. With several calendars, the range is the one they share. Nothing is extrapolated. A day about which the authority has published nothing fails too.

## Business days

Six of the conventions come from the type `BusinessDayConventionEnum` of the FpML 5.14 schema, read on 2026-12-28 in the archive that ISDA distributes after a sign-in. They only concern a date that is not a business day:

| Convention | Where the date goes |
| --- | --- |
| `FOLLOWING` | To the first business day after it |
| `PRECEDING` | To the first business day before it |
| `MODFOLLOWING` | As `FOLLOWING`, but when that lands in the next month, to the first business day before it |
| `MODPRECEDING` | As `PRECEDING`, but when that lands in the previous month, to the first business day after it |
| `NEAREST` | From a Sunday or a Monday as `FOLLOWING`, from any other day as `PRECEDING` |
| `NONE` | Nowhere |

**`NEAREST` is not the closest business day.** FpML's text opens with the word nearest, and then gives a rule that goes by the weekday. The registry follows the rule, and holds its two weekdays as data. QuantLib 1.44.1 has a convention named `Nearest` that goes by the distance. They differ on the calendar `EUTA` for Saturday 27 December 2025, where the 25th and the 26th are closed too:

| Rule | Result | Distance |
| --- | --- | --- |
| This registry, from FpML's text | Wednesday 24 December 2025 | 3 days |
| QuantLib's `Nearest` | Monday 29 December 2025 | 2 days |

So the record names no QuantLib counterpart, and nothing independent confirms it beyond the reference values.

**A modified convention stops looking at the end of the month.** Once the last day of the month is closed, the date turns back, whatever the next month holds. The engine therefore does not look there. This decides two things:

- **Evidence:** a doubtful day in the next month does not make the result doubtful.
- **Range:** the calendar `US-SIFMA-SETTLEMENT` ends on 31 December 2028, a Sunday. `MODFOLLOWING` gives 29 December. `FOLLOWING` fails, because the next business day is not known.

When no day of the month is a business day, FpML's text sends the date to the first business day the other way, in the neighbouring month. The engine does the same.

**One code has no record.** `NotApplicable` says that the convention is written somewhere else, so there is nothing to describe. `FRN` is a rule for a whole schedule and not for one date, as FpML's own text remarks. It has [a section of its own](#frn).

**What is compared with QuantLib.** `tools/quantlib_oracle.py` gives QuantLib the weekends and closing days of the vendored file, and compares the dates that both reach by `FOLLOWING`, `MODFOLLOWING`, `PRECEDING`, `MODPRECEDING` and by steps, on one calendar and on several. They are the same. This confirms neither the evidence, which QuantLib does not know, nor that the calendars are right, because both sides read the same file. settlement-calendar compares its dates with reference libraries itself, and [reports the result](https://github.com/slimissa/settlement-calendar/blob/v0.5.0/docs/DIVERGENCE.md).

## Rolls

A roll says on which day of a month, or on which day of the week, the periods of a schedule end. The codes come from the type `RollConventionEnum` of the FpML 5.14 schema, read on 2026-12-28 in the archive that ISDA distributes after a sign-in.

| Code | What FpML states | In the registry |
| --- | --- | --- |
| `1` to `30` | That day of the month | The same. A shorter month gives its last day |
| `EOM` | The end of the month, however long the month is | The same |
| `IMM` | The third Wednesday | The same |
| `SFE` | The second Friday | The same |
| `IMMNZD` | The first Wednesday after the ninth day | The same, so from the 10th to the 16th |
| `MON` to `SUN` | Every week on that day | The same |
| `NONE` | No roll is needed, for example with daily periods | The same |
| `FRN` | A reference to the ISDA Definitions of 2000 | See [FRN](#frn) |

**A roll is a rule for every month, and not a date.** FpML says that a roll goes together with a frequency and the start of the regular periods. The engine applies the rule to each month that the schedule reaches, counted from the month of its anchor. So a schedule of 3 months that rolls on the 30th goes from 28 February 2027 to 30 May. The dates alone cannot say this: from 28 February, `end_of_month` leads to 28 May or to 31 May.

**The anchor must lie on the roll, and the engine never moves it there.** When it does not, the schedule has an odd period, and `first_regular_start` or `last_regular_end` says where the regular ones begin or end.

**FpML does not say what the 29th or the 30th become in February.** The registry takes the last day of the month. This is the rule that SIX states for schedules in section 3.1 of its guide: see [Schedules](#schedules). The records `29` and `30` say that it does not come from FpML.

**The description of the code `5` looks like a misprint.** It says the 4th day of the month, word for word like that of the code `4`. Every other number has its own day, so the record `5` holds the 5th. No other text was compared.

**`NONE` needs days, weeks or the whole term.** With months or years, it would leave open what a short month does, so the engine asks for `end_of_month` instead.

**Three codes have no record yet**, because their dates depend on holidays. They are due in phase F5.

| Code | What FpML states | What is missing |
| --- | --- | --- |
| `IMMCAD` | The second London banking day before the third Wednesday, or the bank business day before that when it is a holiday in Montreal or Toronto | Calendars of Montreal and Toronto |
| `IMMAUD` | One Sydney business day before the second Friday | A calendar of Sydney |
| `TBILL` | Each Monday, or the Tuesday when that is a holiday in the United States, with New York in brackets | A calendar that is known to be the one of these auctions. FpML names none |

**What is compared with QuantLib.** Its functions for IMM dates and for the dates of the Australian exchange give the same days as `IMM` and `SFE`, for every month from 1902 to 2198. The committed file holds 2000 to 2099. QuantLib has no counterpart of `IMMNZD` that is known, so only the reference values confirm it.

## FRN

This is the convention of floating-rate notes. Bond terms also call it the Floating Rate Convention or the Eurodollar Convention. FpML has the code twice, as a business-day convention and as a roll. Both times it only refers to the ISDA Definitions of 2000, the business-day one to section 4.11. **That text is licensed, and nobody on this project has read it.** FpML does not reprint the rule.

**Public bond terms have two rules under this name.** They count in the same way and differ at the end of a month. All four documents were filed with the US Securities and Exchange Commission and read on 2026-12-28.

**The record holds the rule of PACCAR and Deere:**

- [Terms and Conditions of the Notes, PACCAR Financial Europe B.V., Exhibit 4(h)](https://www.sec.gov/Archives/edgar/data/75362/000156459018019160/pcar-ex4h_438.htm), which the record cites
- [Terms and Conditions of the Notes, Deere & Company and others, Exhibit 4.3](https://www.sec.gov/Archives/edgar/data/27673/000110465912084562/a12-24291_1ex4d3.htm), which confirms it

**The registry has no record yet for the rule of Autoliv and Vodafone:**

- [Agency Agreement, Autoliv, Inc., 11 April 2019, Exhibit 4.9](https://www.sec.gov/Archives/edgar/data/1034670/000156459019013244/alv-ex49_336.htm), Schedule 2, Condition 5.2(a)
- [Twelfth Supplemental Trust Deed, Vodafone Group Plc, 4 August 2014, Exhibit 2.3](https://www.sec.gov/Archives/edgar/data/839923/000110465915043811/a15-12993_1ex2d3.htm), First Schedule, Condition 4(b)(i), printed pages 46 and 47

**These are two witnesses and not four.** The paragraphs of PACCAR and Deere are the same but for one term. Those of Autoliv and Vodafone are nearly the same, and both documents name the same law firm on the cover.

### The rule of the record

In both PACCAR and Deere, the rule is in Condition 2(a), paragraph (iv) of the definition of "Business Day Convention", and the two paragraphs say the same. In our own words:

| Step | The next date |
| --- | --- |
| Main rule | Has the day number of the date before it, the agreed number of months later |
| (A) That month has no such day | Is the last business day of that month |
| (B) That day is not a business day | Is the next business day, or the one before it when the next is in another month |
| (C) The date before was the last business day of its month | Is the last business day of its month, and so is every date after it |

**That each date is counted from the one before it after its adjustment is a reading.** Paragraph (iv) speaks of the date before and does not say "adjusted". The reading rests on two places in the same terms:

- **The definition of "Interest Payment Date"**, also in Condition 2(a). Under this convention the dates follow each other at the agreed distance from "the previous Interest Payment Date (in any other case)", as the PACCAR terms put it. That is the date on which interest is paid, so it already is a business day. The first one is counted from the day on which interest starts.
- **Step (C)**, which asks whether the date before was the last business day of its month. The question fits a date that is a business day itself.

One thing could be held against it. For the other conventions, the same definition does use the word "adjusted", and for this one it does not. That can also mean what the registry reads: here there is no unadjusted date to start from. No word in these two documents says that the count goes back to an unadjusted date.

**The other two programmes support the reading.** There, a new date lies the agreed number of months after the preceding Interest Payment Date, and it is the Interest Payment Date itself that a closed day postpones. So the next date is counted from the postponed one. Neither text sets an unadjusted date apart.

A smaller reading of the PACCAR and Deere terms concerns the start: step (C) also looks at the day on which interest starts, although that is not a payment date. The first date is counted from it, so it takes the place of the date before.

**The difference shows after the first date that moved.** On the calendar `EUTA`, with one month between dates, from Friday 15 January 2027:

| Rule | Dates |
| --- | --- |
| `FRN` | 15 February, 15 March, 15 April, 17 May, 17 June, 19 July |
| `MODFOLLOWING`, counted from the start | 15 February, 15 March, 15 April, 17 May, 15 June, 15 July |

15 May is a Saturday, so the date moves to Monday the 17th. The next date of `FRN` is then the 17th of June.

### Two rules for the end of a month

| | PACCAR and Deere, the record `FRN` | Autoliv and Vodafone, no record yet |
| --- | --- | --- |
| Names | FRN Convention, Floating Rate Convention, Eurodollar Convention | Floating Rate Convention |
| Counted from | The date before, after its adjustment. This is a reading | The preceding Interest Payment Date, which is the date after its postponement |
| A month has no such day | Its last business day | The same |
| The day is not a business day | The next business day, or the one before when the next is in another month | The same |
| Every later date is the last business day of its month | Once a date **was the last business day of its month** | Once a month **had no such day**, or a date **was brought back** into its month |

So a date that falls on the last business day by itself binds all later dates under the first rule, and changes nothing under the second. On the calendar `EUTA`, with one month between dates, from Tuesday 28 March 2028:

| Rule | Dates |
| --- | --- |
| PACCAR and Deere, the record `FRN` | 28 April, 31 May, 30 June, 31 July |
| Autoliv and Vodafone | 28 April, 29 May, 29 June, 31 July |

28 April is a Friday, and the last business day of its month. The first rule stays at the end of the month from there on. The second goes on from the 28th: 28 May is a Sunday, so the date moves to the 29th, and that number stays until 29 July, a Saturday.

**How often it matters.** The planner of this project measured it on `EUTA`, over five years from 6,000 random starts. The two rules differ in 0.8% of the dates with one month between them, in 2.6% with 3 months and in 1.7% with 6 months, and by 5 days at most. The gate does not repeat this measurement.

**Which of the two rules the ISDA Definitions have is unknown**, because nobody on this project has read them. A contract that names the convention by its ISDA section can mean either.

**Nothing independent confirms the rule for the end of the month.** QuantLib has no counterpart of `FRN` that is known, and the other terms disagree here. For the counting, Autoliv and Vodafone are a second witness. A contract that counts from unadjusted dates needs `MODFOLLOWING` on a schedule.

The terms of PACCAR and Deere do not say what happens in a month without any business day. The engine refuses it.

## Adjusted schedules

**The unadjusted schedule comes first, and then each date is adjusted once, alone.** A date that moves never shifts the next one. `FRN` is the exception, and the engine has another function for it, `chained_dates`.

**The caller names three conventions**: one for the first date, one for the last, and one for those in between. FpML keeps these apart too: the adjustments of the effective date, of the termination date and of the period dates are separate elements. None of the three has a default.

**When two dates land on the same day, the engine refuses the schedule.** A short odd period can start on a Saturday and end on the Sunday after it, and `FOLLOWING` moves both to Monday. The period would have no days, and the engine neither returns such a period nor drops it without a word.

**Which dates a day count takes** is not for the convention to decide:

- `ACT/ACT.ICMA` takes the unadjusted schedule. See [what the record covers](#what-the-record-covers).
- For the other day counts, the contract says whether interest runs between adjusted or unadjusted dates. Each adjusted period also holds its unadjusted one, and the caller chooses.

**What is compared with QuantLib.** `tools/quantlib_oracle.py` compares schedules of 1, 3, 6 and 12 months on one calendar and on several, with the same convention for every date. The dates are the same. Where two of them land on one day, QuantLib drops one, and the engine refuses at exactly these places.

**With another convention for the last date, QuantLib can drop a date that stays apart**, so this is not compared. A case, run with QuantLib 1.44.1 on 2026-12-28: `EUTA`, 30 December 2026 to 31 March 2030, monthly, with a short period at the end, `ModifiedFollowing`, and `Following` for the last date.

| Unadjusted | Engine | QuantLib |
| --- | --- | --- |
| 28 February 2030 | 28 February 2030 | 28 February 2030 |
| 30 March 2030, a Saturday | 29 March 2030 | Not in the list |
| 31 March 2030, a Sunday | 1 April 2030 | 1 April 2030 |

The last period of the engine runs from 29 March to 1 April. QuantLib's runs from 28 February to 1 April.
