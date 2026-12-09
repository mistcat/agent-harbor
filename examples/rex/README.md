# Rex actions for agent-harbor (opt-in)

`harbor-actions.lua` adds one command-palette action to the Rex app:
**Agents: Jump to Blocked Agent…** (`harbor_jump_blocked`). It lists every session whose
Claude is blocked and waiting on you, and switches the app to the one you choose.

Nothing is installed for you. Rex only loads it if your own config asks for it.

## Install

Add one line to your Rex config, `~/.config/rex/init.lua` (or `$REX_CONFIG`), pointing at
this file in your agent-harbor checkout:

```lua
dofile(os.getenv("HOME") .. "/Code/claude_tools/agent-harbor/examples/rex/harbor-actions.lua")
```

Then run `rex config reload`. `rex actions` should now list `harbor_jump_blocked`.

Keep the file inside the agent-harbor checkout, and point `dofile` at it there. It loads
`agent_panel/lua/agent_session/claudeblock.lua` from the same checkout, so the palette finds
Claude's block by the same rule as `agent-session`. A copy on its own fails at load with
`harbor-actions.lua: can't find claudeblock.lua (keep this file inside the agent-harbor checkout)`.

To give it a key, bind it in the same file after the `dofile` line. Pick a key you don't use
already:

```lua
rex.bind("alt+cmd+j", "harbor_jump_blocked")
```

## Use

Open the command palette and search for "Jump to Blocked Agent", or press your key. Each row
is a session whose Claude is blocked. The title is the session's label and the second line
says why, as `kind: message` (for example `question: Which branch should I use?`). Long
messages are cut short. Choose a row and the action asks the app to switch to that session
(see "Check once" below). With no agent blocked, the list holds one row, "No agent is blocked",
and choosing it does nothing.

Rex shows the list in every connected Rex app, including on your other devices, and the first
answer wins. Whichever app answers, the switch goes to the app that ran the action.

It looks at every session on the server, not only one repo's. In each session, Claude's block
is the one labelled `Claude` in the window labelled `Agent`. In sessions made before that
label existed, it is the first block in that window not labelled `Agents` (the panel).
`agent-session` also checks the block ID it saved for each checkout first, but the palette
scans every session and knows no checkout, so it uses the labels only. A
session counts as blocked when that block's root program status (OSC 7501) has the state
`blocked`. Sessions without an `Agent` window are never listed.

The lookup only reads. A session the app's connection can't read yet is attached for the read
and detached again afterwards, so the app's connection ends up on the same sessions as before.

## From the CLI

`rex do harbor_jump_blocked` shows the same list in the connected Rex apps and waits for an
answer. When no app can show it, the action prints the rows it would have shown, as JSON:

```json
{"unanswered": "no_client", "items": [{"id": "session:…", "title": "proj-a2", "subtitle": "question: Which branch?", "icon": "terminal"}]}
```

A script can also load the file and call the lookup itself:

```lua
local harbor = dofile("/path/to/agent-harbor/examples/rex/harbor-actions.lua")
return harbor.blocked()  -- { { session_id, label, kind, msg }, ... }
```

## Check once

The switch has not been tried in the real app yet: the tests run without one. It asks the app
to perform `session.select` with the chosen `session_id`, the same action `agent-session` uses
to show a session. To see that the app offers it, find the app's client ID with
`rex client ls --json`, then list the app's actions:

```sh
rex api call client.inspect '{"client_id":"<app id>"}'
```

`session.select` should be among them, taking `session_id`. Then run the action from the
palette with an agent blocked and check that the app switches to that session, and that your
other sessions look the same as before.

## Limits

- Switching sessions asks the app that ran the action to perform `session.select`. Run the
  action from the palette or a key. Run from `rex do` without `-C <app>`, the pick can still
  be answered in the app, but the switch fails with an error because no app is targeted.
- The automated tests (`tests/test_harbor_actions.py`) run against a private Rex server with
  no app connected. They cover loading, the lookup, the list and the attachments it leaves.
  The palette itself and the switch to the chosen session have not been checked in the real
  app yet (see "Check once").
