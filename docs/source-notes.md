# Source notes

Some sources disagree with each other, or leave a question open. This page says what each one states, where to read it, and what the registry does about it. It describes the texts and does not reprint them.

**The CDE guidance** below is *Harmonisation of critical OTC derivatives data elements (other than UTI and UPI): Revised CDE Technical Guidance – version 4*, published by the Regulatory Oversight Committee in December 2025 (ROC/2025/31): [public PDF](https://www.leiroc.org/publications/gls/Final_ROC202531-Revised-CDE-Technical-Guidance-Version-4.pdf), read on 2026-12-24. Its Table 4 sets the names that ISO 20022, FIX and FpML give to a day count side by side. Page numbers are the printed ones. "Section 4.6.1" is the one in the 2021 ISDA Definitions, a licensed text that this project has not read.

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

The engine supports the formula as `actual_days_excluding_feb_29`. It leaves out each 29 February that falls after the start date and up to the end date included:

| Period | Days counted |
| --- | --- |
| 28 February to 29 February 2024 | 0 |
| 29 February to 1 March 2024 | 1 |

QuantLib is reported to do the same. **There is no record yet.** It waits until the comparison with QuantLib is in this repository.

## ACT/365.25

**There is no record, because no public standard was found that defines it.** These were searched:

- the [FpML day count scheme, version 2-3](https://www.fpml.org/coding-scheme/day-count-fraction-2-3.xml), whose codes are in `tools/fpml/day_count_fraction.json`, read on 2026-12-24
- the CDE guidance, Table 4, read on 2026-12-24
- the [FIX code set for day counts](https://orchimate.org/fixtrading/fix-latest/codeSets/CouponDayCountCodeSet), read on 2026-12-24

Software libraries do offer it. The [OpenGamma Strata documentation](https://strata.opengamma.io/day_counts/), read on 2026-12-24, lists it without naming a source. The registry records a convention only when a real text defines it (D9 in [ADR 0001](decisions/0001-registry-charter.md)). The value will be ruled `out_of_scope` when the list of QuantLib day counters is vendored.
