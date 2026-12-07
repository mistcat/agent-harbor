# Rex server API, from the live server

Refreshed 2026-12-07 from the server in use: Rex 1.0.2-preview.1, API revision 37 (`rex version`). The first capture,
2026-12-03 from 0.1.0-preview.25 (API 24), is what the rewrite was built against. Nine methods were added since
(`server.pairing.*`, `com.superlogical.fs`, `session.transfer_window`, `client.undo_close`, `focus_history.reverse`)
and none were removed.

- `api-list.json`: `rex api list --json`: every method with `input_schema`, `output_schema`, and, where the
  server has them, `request_example`, `response_example`, `validation_notes`. Also `block_types` (creators,
  flavors, block methods). **Read this before calling a method: it is the exact contract.**
- `api-list.txt`: `rex api list` (names + one-line descriptions).
- Prose docs: `../rex-docs/server-api.md` (calling methods, errors, block methods, `rex.call` from Lua).

Refresh with `rex api list --json > api-list.json && rex api list > api-list.txt` after a Rex upgrade, and
diff to see what changed.

## Findings that answer the plan's open questions

- **Create a labeled session with its first window in one call:** `session.create` takes `label` and
  `initial_windows: [{window_label, layout}]`. The window's label key is **`window_label`**, not `label`
  (a Lua `new_window{label=…}` was silently ignored in a probe for this reason).
- **Layouts are all-or-nothing:** "Either the whole layout is created or none of it is. If a block fails to
  start, the server closes the blocks it already started, and the call fails" (`session.new_window`
  validation notes). Useful for `new`'s rollback.
- **Splits:** a layout `split` node has `direction` (`horizontal` = `before` left of `after`), `ratio` (the
  share `before` gets, 0 < r < 1, default 0.5), `before`, `after`. In `session.new_split`/the CLI, check
  the schema for side/focus fields.
- **Labels:** `session.set_label`, `session.set_window_label`, `session.set_block_label`.
- **Switching the app to a session:** `client.perform` / `client.action` (ask a client to perform an
  action) vs today's `rex -C <client> do session.select` (`bin/agent-session-lib.sh:32-36`); check
  `client.list` and the action names a client offers (`client.inspect`).
- **Status and screen:** block methods `com.superlogical.terminal.program_status` (OSC 7501 records),
  `.format` (screen text, for `peek`), `.title`, `.ports`.
- **Not in the schema:** terminal block `options` (`command`, `cwd`, `exit.on_completion`, `env`?) are
  opaque to the API listing. Known from docs (`../rex-docs/lua-scripts.md`): `command` (argv list),
  `exit = { on_completion = false }` keeps the output. A probe with `options.env` did **not** set the
  variable, so pass env as `env K=V …` argv. Verify `cwd` on the private server before relying on it.
