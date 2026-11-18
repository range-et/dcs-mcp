# Binding plans

The CLI accepts two strict formats. Both require existing UTF-8 `.diff.lua` files
under the selected profile's `Config/Input`, exact current SHA-256 hashes, and
bounded plans. Preview performs no writes; apply uses backups, a journal and the
shared configuration lock with DCS closed. Restore recovers the exact original bytes.

## Version 1: existing scalar values

Version 1 remains compatible: each file has `relative_path`, `sha256`, and `changes`
with `path` and `value`. Only an existing scalar node can be replaced. It does not
validate effective aircraft commands or defaults. Prefer version 2 for binding edits.

## Version 2: reference-bound binding tables

Version 2 requires a nonempty `provenance` description. Each file also has
`reference_sha256`, the hash of its native DCS Controls → Make HTML export:

```text
Config/Input/<profile>/joystick/<device>.diff.lua
InputLayoutsTxt/<profile>/<device>.html
```

Keyboard files use the same mapping with `keyboard` in place of `joystick`. Other
path shapes and linked files/directories are refused. Reference rows supply command
hashes, including unassigned commands. Command hashes must match the key/axis group.
Regenerate the export after changes: a matching hash only proves which snapshot was
used, not that it still represents the current game build or effective defaults.

Version 2 changes can use the scalar form or the table form:

```json
{
  "path": ["keyDiffs", "d100pnilu1627cdnilvdnilvpnilvunil", "removed"],
  "operation": "insert",
  "literal": "{[1]={key=\"JOY_BTN3\"}}"
}
```

This illustrates suppressing a default assignment; it is not a complete ready-to-apply
plan. The command must exist in the matching reference, and `removed` must not already
exist. Use `replace` to replace an existing list. All table literals are parsed as
bounded data, never evaluated as Lua.

- `insert`: a missing group, command table, or `added`/`removed`/`changed` list.
- `replace`: an existing table at one of those locations.
- `remove`: delete the explicit member; omit `literal`.

**Removing an override restores the installed default; it does not unbind that default.**
Use a command's explicit `removed` list to suppress defaults. Changing a list means
providing its complete desired contents, so preview the diff before applying it.

The writer preserves all bytes outside replaced/deleted member spans and insertion
points, including unrelated entries, comments and CRLF line endings. Insertions use
explicit keys. Member insertion/removal in implicit arrays is refused to avoid silently
renumbering entries. Parent/child edits in one plan are also refused; provide the
complete parent table instead. Reapplying a nontrivial plan fails its original hash.

## Semantic checks and limits

Touched command lists must use contiguous integer indices from 1. Combinations need
nonempty string keys and optional nonempty string reformers. Duplicate or contradictory
combinations are refused. Axis filter numeric bounds and boolean fields are checked;
these checks do not claim a verified physical response curve or recommend new tuning.
Filters on key commands are rejected.

A newly assigned combination cannot belong to another explicit command or another
owner in the native reference unless that other assignment is explicitly removed.
Modifier chords are distinguished from plain keys. Existing conflicts outside the edit
are not silently repaired. This comparison is limited to the supplied device snapshot:
it does not cover TrackIR, Touch Portal, other devices, or inherited helper semantics.

New device files, stable controller identity, automatic profile migration, a complete
offline defaults resolver, and physical acceptance remain separate roadmap work.
Version 2 operates on existing files and does not claim those gates are complete.
