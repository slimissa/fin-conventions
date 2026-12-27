# ADR 0002: Layer B accepts every MIC in use

- Status: Accepted, 2026-12-23. Control approved the amended D11 on 2026-12-25
- Amends: D11 of [ADR 0001](0001-registry-charter.md)

## Context

D11 keys Layer B by the `ACTIVE` ISO 10383 MIC. ISO 10383 has a third status besides `ACTIVE` and
`EXPIRED`: `UPDATED`, which means "changed since the last publication". The MIC is still in use, and
its status goes back to `ACTIVE` at the next publication if nothing else changes (iso10383 v1.1.10,
`docs/action_types.md`).

Under D11 as written, a new website or a new name for a large exchange would have made its settlement
cycles invalid at the next refresh of the snapshot, and valid again a month later.

## Decision

A MIC is in use when its status is `ACTIVE` or `UPDATED`. `tools/validate.py` holds that closed list,
and applies it in three places:

- the MIC of every Layer B entry;
- the target of every entry in `tools/mic_aliases.json`;
- whether a MIC of exchange-calendar needs an entry there.

`EXPIRED` is refused, and so is any status that is not in the list.

The key `iso10383_active_mic` of the alias table is now `iso10383_current_mic`.

## Consequences

- A routine change to an entry in ISO 10383 no longer breaks validation.
- If ISO 10383 introduces another status, validation fails until someone decides what it means.
- The three aliases of D11 stay as they are, because their sources are `EXPIRED`.
