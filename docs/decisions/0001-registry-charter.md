# ADR 0001: registry charter

- **Status:** Accepted
- **Date:** 2026-12-23
- **Decided by:** Le P'tit
- **Source:** `docs/ROADMAP.md`, section 2, and control directives DIR-001-A, B and C

## Context

fin-conventions holds the conventions that turn dates into money: day counts, business-day
adjustments, rolls, frequencies, stubs and compounding (Layer A), dated market facts (Layer B) and
fixing definitions (Layer C). This record sets the choices that every later session builds on. All
eleven decisions are **Accepted**.

## Decisions

### D1: settlement calendars live in `settlement-calendar`

fin-conventions uses them from phase F3, through a vendored snapshot.

**Why:** calendars and conventions change at different speeds and come from different sources. One
registry per scope keeps each one checkable on its own, and a snapshot lets fin-conventions build
without the other repository.

### D2: one generic engine in four languages, with exact rational output

The engine reads the data and has no convention of its own. Year fractions are returned as integers,
numerator and denominator, with a float for convenience.

**Why:** four hand-written engines would drift apart. Integers can be compared for equality across
languages, and floats would need a tolerance, which hides errors.

### D3: QLF inclusion, amended by DIR-001-A

QLF inclusion is decided later. The registry satisfies qlf-sentinel's client contract (CC-1 to CC-4) from its first release. `health.json` is withdrawn.

CC-2 (vendoring metadata) is met in session F0a. CC-1, CC-3 and CC-4 come in F0b. A QLF manifest
waits for a written spec.

**Why:** the client contract is written down and qlf-sentinel detects it, so meeting it can be
checked. `health.json` had no such definition.

### D4: the name is `fin-conventions` everywhere

Repository, PyPI, npm and crates.io. The Python import is `fin_conventions`.

**Why:** one name to search for and to cite.

### D5: formulas are data

Each convention is a set of parameters: a numerator kind, rules by name, a denominator kind. It is
neither prose nor code. Rule names are an enum in `schema.json`, so an unknown rule fails validation.

**Why:** parameters can be validated, compared and run by every engine. Prose cannot be run, and code
would have to be written four times.

### D6: identifiers are FpML values where they exist

- An id equals the FpML value where there is one.
- A convention without an FpML code gets an id in the same style and `fpml_status: not_in_scheme`.
- For concepts whose codes come from an XSD enumeration, "in scheme" means "in that enumeration".
- Aliases carry the FpML values, the QuantLib names and the names the defining document uses. Each is
  a list, because one convention can have several codes.

**Why:** FpML values are public, stable and already used in trade messages.

### D7: licensed texts are cited, never copied

ISDA and ICMA texts are cited by document, version and section. The FpML code lists in `tools/fpml/`
hold codes and provenance only, without the descriptions, which paraphrase ISDA texts. `NOTICE`
states the terms for the codes.

**Why:** the registry has no right to republish licensed text, and a precise citation is enough to
check a value.

### D8: full coverage is measured against vendored universes

Every value of a universe has a record or a verdict once its phase is reached.
`tools/check_coverage.py` counts them, and `tools/coverage_gates.json` holds the phases.

**Why:** "full" becomes a number a script computes. An absent universe is printed as absent, so an
unmeasured concept never looks complete.

Two FpML types are left out of the universes on purpose:

- `PeriodTimeEnum`: its own values are hours, minutes and seconds, which are intraday and out of scope.
- `WeeklyRollConventionEnum`: its own value, `TBILL`, is already in `RollConventionEnum`.

### D9: traceability to real-world texts decides (Le P'tit, 2026-12-22)

A data decision is accepted only if it keeps traceability to real-world texts as high as possible and
preserves trust in them.

**Why:** a value nobody can trace to its source cannot be checked, however plausible it is.

### D10: Rust dependencies, from phase F4b

The Rust wrapper commits its `Cargo.lock`, and a daily scheduled job runs `cargo audit`.

**Why:** an advisory can appear on a day when nobody pushes. The lock file makes the audited versions
the ones that were tested.

### D11: Layer B is keyed by the ACTIVE ISO 10383 MIC (DIR-001-B). Amended by [ADR 0002](0002-current-mics.md)

`tools/validate.py` refuses a Layer B MIC that is not ACTIVE. Some keys in exchange-calendar are
EXPIRED MICs. `tools/mic_aliases.json` maps each one to an ACTIVE MIC, with the evidence read in
iso10383:

| exchange-calendar | ACTIVE MIC | Why they differ |
| --- | --- | --- |
| `XBSP` | `BVMF` | The same venue. `XBSP` expired in 2010, after the merger that formed what is now B3. |
| `XJKT` | `XIDX` | The same venue. `XJKT` expired in 2008, and iso10383's note names `XIDX`. |
| `XTAD` | `XADS` | A wrong identifier, not a predecessor. `XTAD` was TAISDAQ in Taipei. exchange-calendar uses it for the Abu Dhabi Securities Exchange. |

The vendored snapshot keeps exchange-calendar's keys as they are. When exchange-calendar fixes a key,
the entry here must be deleted: validation fails on an entry that is no longer used, and on an expired
MIC without an entry.

**Why:** a settlement cycle is a fact about a market that exists, so its key must identify that market
today. The table keeps the correction visible until it is made upstream.

## Consequences

- A new day count is data and, at most, one new rule name.
- A session that cannot trace a value records it as `unconfirmed` with a recheck date, or as a verdict
  with a reason. It does not guess.
- A change to any decision above needs a new ADR that names the one it replaces.
