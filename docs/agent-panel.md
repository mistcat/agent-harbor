# agent-panel

A live, read-only terminal panel for a Rex pane. It follows a Claude Code session and shows its agents twice. Beside
an `agent-session` controller it shows the whole fleet: every other worktree's session sails in the same harbor as a
ship of its own, with its own flotilla.

- **Top, the tree:** one row per agent, nested by parent, with model, effort, token burn and status.
- **Bottom, the harbor:** the same agents as boats on the water. Running boats sail with a wake, idle ships anchor and snooze (see "Running and idle" below), finished subagents moor at a pier, and children sail behind their parent as a flotilla. An advisor call makes the main ship fire a cannon, with a sound.
- **The captain:** a small pirate in a white tricorn with a yellow skull stands on the main ship's deck, at any size of boat. Arms down while idle (with `zzz` when the whole flotilla is anchored), an arm raised while any subagent runs, and a "Fire!" call-out during the cannon flash. Subagent boats have no captain. It is dropped, not clipped, when it doesn't fit; `--no-captain` turns it off.
- **Blocked ships:** when a ship's Claude waits on you in Rex (a permission prompt, a question, a login), its row ends in a red signal flag and the kind, `⚑ permission`, and its boat anchors flying `⚑permission` where an idle boat shows `zzz` (the captain calls it on the main ship, as the flag alone where anything is in the way of the whole call-out: the harbor's edge, a galleon's mast, another boat). The panel reads this from Rex through `agent-session __ships --json` every 2 seconds on the controller's panel (every 10 on a panel beside an agent, which plays no fleet sounds), matching ships by path, and never starts a Rex server for it. Rex's `blocked` shows when the record is Claude's: its app is `claude-code`, whatever program reported it. Only a record with no app falls back to its owner, the program in the foreground when it was reported, which must be `claude` (a record with neither is taken as Claude's). A blocked record another program left in the block raises no flag here, though the controller's inbox still reports it. Running and idle come from Rex too while its read is fresh (16 seconds on the controller's panel, 24 on an agent's, so one failed read doesn't matter): `working` runs, and `done`, `idle` or `error` stop the ship. Older than that, or without such a record, they come from the transcript (see "Running and idle" below). Subagents always take their status from their transcripts. It runs the `agent-session` from its own install first, and the one on PATH only when there is none there, so a panel and a launcher from two installs never disagree. An `agent-session` too old for `--wide` (below) is asked once more without it, and from then on. Without Rex or `agent-session`, the panel shows the transcripts alone. Ships from `--also-repo` get their Rex status from their own repo's `agent-session __ships --json`, run in that repo's main checkout. To jump to a blocked agent from Rex's command palette, see the opt-in action in [examples/rex/README.md](../examples/rex/README.md).
- **Weather:** when the harbor has 10 rows or more, the sky says something. A storm cloud hangs around each blocked ship's flag, with a small yellow bolt in its underside. Where there's room, the flag flies one row higher so the whole cloud sits above the mast; where there isn't, the cloud wraps the mast tip, and a ship with no room even for that keeps its flag alone. When a ship blocks while the panel watches, its cloud flashes white with lightning, and again every 15 seconds for as long as it stays blocked, in case you weren't looking the first time; a ship already blocked when the panel starts doesn't flash. Every panel shows it, an agent's too. Fog drifts across the top two rows while the header says `rex stale`, and lifts at `no rex`. A sun or a moon by the local clock (sun 07:00 to 19:00) sits in the top-right corner. Weather draws only on empty sky, never over a boat, flag, label, dock or shot, and it is the first thing to go: below 10 rows the harbor shows none of it.
- **Gulls:** on a controller's panel, when a ship checks in, a gull takes off from beside its mast, climbs over the boats between and drops onto the flagship's mast. It perches there for a second and then goes. Up to three fly at once, each perching over the mast or beside it, clear of the captain and his flag. A check-in past three waits for one to go. A gull flies behind boats, flags, clouds and fog, never over them, so up in the fog it is mostly hidden. A ship with no boat on screen sends none. Gulls come from the same check-ins as the ship's log, so a turn already over when the panel starts sends none. While a gull is in the air, the panel runs at full speed.
- **Rank pennants:** on a controller's panel, the ships working on Up next's top three items fly a small pennant, two triangles trailing just behind the stern, one row above the hull (above the wake): gold for 1, silver for 2, bronze for 3, the numbers Up next's rows show. It flutters, quickly while the ship sails and slowly at anchor, and when a ship enters the top three or changes rank its pennant is hoisted, growing into place over a few frames. Their labels, and their subagents' labels, take the same colour; a subagent flies no pennant. A pennant only uses empty water behind the boat: it never moves a boat or covers a flag, cloud, wake, label or gull, and it hides while anything else is there. Every boat but the flagship keeps two columns from each wall, so a stern there still has room. A ranked ship in `+N more` flies none. While the queue can't be read, or its source is stale, no ship flies one.
- **A lighthouse:** on a controller's panel, a lighthouse stands on its own rock at the right, four rows above the tallest coal pile. While the inbox follower watches, it is lit and its beam turns once every 3 seconds; on a fallback detector (`poll`, `once`, `bash`) the beam is dimmer, with no flash; when nothing watches it goes dark. It shows exactly when the header shows the inbox mark. The lane beside it stops short of the wall so no boat sails under it, which can push one more ship into `+N more` on narrower panels. It needs a harbor of 15 rows (16 with labels) and 40 columns; below that it drops out before the weather does. It draws only on empty cells; a blocked ship's long flag with no room elsewhere may cover a few of its cells.
- **The attention call:** when the main session ends a turn and is waiting on you, a deeper, longer cannon booms once. Only the main session ending a turn arms it, at most one call per turn. It waits until nothing else has run for 6 seconds (no subagent, no other worktree's session), so a controller that is about to carry on by itself stays quiet; a new turn cancels it. Calls are at least 30 seconds apart, and at least 30 seconds after a blocked ship's thunder; a call that comes sooner is delayed, not dropped. It never sounds on the first look at a session that is already idle. A turn that ends without `end_turn`, such as one you interrupt, doesn't call.
- **Fleet sounds:** only a panel whose main session is the controller (in the repo's main checkout) plays them; a panel beside an agent keeps to its own session's cannon and attention call.
  - **Blocked, thunder:** any ship turns blocked in Rex, the controller included, once each time Claude reports it's blocked (a new Rex `updated_at`). A high crack, then a rolling rumble, to match the ship's storm cloud; it sounds once when the block begins, never on the lightning's 15-second repeats. A ship blocked in Rex no longer holds the controller's own turn-end call (its open prompt used to read as running); it sounds its own thunder instead.
  - **Checking in, the cannon:** another ship's session ends a turn: its transcript's turn end or Rex's `done` for it, whichever comes first. These are the same check-ins as the ship's log and the gulls, so each check-in gets one line, one cannon and one gull.
  - **Task complete, "Ahoy, matey":** an agent's worktree leaves `git worktree list` with its work merged into base (origin's default branch, else `master`), as `agent-session done` does after a merge. Tearing down unmerged work with `done --force` stays silent.

  A ship already blocked, or with its turn already ended, when the panel starts stays silent: the panel's first Rex read, a moment after it opens, is its baseline. An `--also-repo`'s ships are read in their own repo, so a ship there that was on screen before its own first Rex read takes that read as its baseline. A ship that joins later in either state sounds once: thunder when it is blocked, the cannon when its turn has ended. That includes a new agent stuck at Claude's trust prompt before it has a transcript. The cannon and "Ahoy, matey" each have a minimum gap (2 s and 10 s), so a burst plays once. Thunder never waits on the deep cannon: it rings with the ship's first lightning flash, even right after the cannon. Thunders don't stack, though: ships that block within about 4 seconds of a clap get no clap of their own, and their lightning still marks them. The attention call waits 30 seconds after the last loud call, its own or a thunder, so a turn that ends just after a ship blocks still gets its call once the 30 seconds pass; it is delayed, never dropped. `--no-sound` silences everything; `--attention-sound` is gone.

## See the harbor in action

`agent-panel`'s harbor in four made-up scenarios. The panel plays sounds; here a caption says what you would hear.

**Busy morning:** the main session's ship (the captain on its stern) sails out, subagents put out after it, and
each one moors at the pier when it finishes.

![Busy morning: subagents sail out and moor at the pier](../media/busy-morning.gif)

**Crowded harbor:** three worktree agents, each labeled with its ticket id; the main session's ship reads
Captain and its own subagents read their roles.

![Crowded harbor: worktree ships labeled def-127, def-128 and feat-255, the Captain's ship, and its test and docs boats](../media/crowded-harbor.gif)

**Advisor call:** the captain fires the cannon.

![Advisor call: the captain fires the cannon](../media/advisor-call.gif)

**Your turn:** the main session's turn ends, the ship stops and the captain dozes, and the attention call sounds.

![Your turn: the ship stops, the captain dozes and the attention call sounds](../media/attention-call.gif)


## Launch beside a Claude session

```bash
rex split -s "$REX_SESSION" -b "$REX_BLOCK" --split=right --ratio 35 --label Agents --focus=false -- agent-panel
```

Run it from the project directory you are working in, or pass `--cwd`.

**The fleet.** That directory's session is the flagship (the one with the captain). If it is in a git repo,
agent-panel also runs `git worktree list` every few seconds and follows the newest session in each other worktree
of the repo, the main checkout included: beside the controller you see every agent, beside an agent you see the
controller and the other agents. Worktrees appear and leave as `agent-session new` and `done` add and remove them;
a worktree with no Claude session yet adds nothing. Outside a git repo, or in a repo with no other worktrees (a
`--solo` session, say), it shows the one session exactly as before. Reading the worktree list changes nothing; the
read-only promise is unchanged.

A controller working across two repos adds the other with `--also-repo PATH` (repeatable; any folder in that repo
will do). Each of that repo's worktrees adds a ship labelled `<repo>:<worktree>`, for example `agent-harbor:harbor-prune`,
so a worktree name both repos use stays unambiguous. Its main checkout is left out, since that is usually the
other repo's own controller. A path that is not a git repo, or can't be read, adds nothing.

Rex split panes do not inherit `CLAUDE_CONFIG_DIR`. When it is unset, agent-panel looks in `~/.claude` and every `~/.claude-*` folder and follows the one whose copy of the project has the most recently written transcript. Pin one with `--config-dir PATH`; an explicit `--config-dir` beats the environment variable, which beats the search.

## Options

| Flag | Meaning |
| --- | --- |
| `--cwd PATH` | project directory to follow (default: current directory) |
| `--session ID` | pin one session instead of following the newest |
| `--also-repo PATH` | also show the worktree sessions of another git repo (repeatable) |
| `--config-dir PATH` | Claude config dir to read |
| `--no-sound` | no sound at all |
| `--no-captain` | no pirate captain on the main ship |
| `--keep-done SECONDS` | how long a finished subagent stays on screen (default 180) |

Without `--session` it follows the transcript the checkout's own Claude last ended a turn in. `agent-stop-hook` saves that path at every turn end, in the checkout's git dir (`agent-session-claude`), so the panel doesn't have to guess among profiles. While that transcript exists, it is the one shown, however new another transcript in the folder is: a second Claude in the worktree (in the Tests tab, or a `claude -p`) never takes the ship's row. After a `/clear` or a new session, the panel keeps showing the old transcript until that Claude's next turn ends and the hook moves the pin. Before any pin, it follows the newest session in the project and only switches away from one that has been quiet for 60 seconds. With `--config-dir`, a pin to a transcript in another profile is ignored. A pinned session never switches; while its transcript doesn't exist the panel says so and names the session, instead of waiting. `--session` and `--config-dir` apply to the flagship; each other ship follows its worktree's newest session, in the config dir found the same way (the flag, then `CLAUDE_CONFIG_DIR`, then the newest of `~/.claude*`).

## Reading the display

Works at 50 columns. With a fleet the tree has one top-level row per ship: the flagship first as `main`, then each
other ship labelled with its worktree folder name, each followed by its own subagents, and the header adds
`· N ships`. A worktree folder named `main` is labelled `main-2`, and two folders with the same name get `-2`, `-3`
in worktree-list order. Other ships are plain boats (no captain, no Jolly Roger), and their sessions don't raise
the captain's arm. Only the flagship fires the cannon; its advisor line closes the flagship's rows, before the
other ships. Boats never overlap: one that meets another boat in its lane turns around (a follower holds
its place instead; a child that shares its leader's lane, as in the top lane, sails on its own), and every lane keeps a row of clear water above its tallest boat. The bottom lane is the
flagship's own, so nothing sails over the captain or into the cannon's arc; other boats use it only when the
harbor has a single lane. When space runs out the label is cut first (`…`), then the effort, then the burn bar; model and burn always stay. The harbor hides when it would get fewer than 8 rows. More sailing boats than fit show as `+N more` (top right); the flagship is placed first, then every running agent and its leaders, then the rest in tree order. That order holds on every frame: a boat keeps its place from the last frame only while no higher-priority boat needs the water.

Finished subagents (ones not leading a running one) stop sailing and moor at a pier at the right end of the bottom lane, fanned like a deck of cards with the most recently finished on top: each boat under another shows a small closed hull, `\_/`, and the top one its whole hull. The pile shows 5 boats at 80 columns and up, 3 from 40 columns, and the rest as `+N` over the pier. Below 40 columns there is no pier, only `+N docked` at the top left (shortened to `+N`, or left out, when `+N more` needs the row). So there are three counts: `+N more` for sailing boats with no room, `+N` at the pier for finished boats under the pile, and `· N done` in the header for retired ones.

With more than one ship on screen, every boat carries a dim label under its hull saying who it is. The controller, the session in the repo's main checkout, reads `Captain`; so does the flagship when it runs there or outside any worktree. Every other ship's own session reads the ticket id its worktree name starts with, `def-<digits>` or `feat-<digits>` in any case, kept whole (`def-127-grading` becomes `def-127`, `feat-255-wizard` becomes `feat-255`), or else the name up to its first `-` when that is 8 characters or fewer (`harbor-ahoy` becomes `harbor`), or else the fixed label `agent`; a label is never cut short with `…`. A subagent reads its role, from the first fitting word of its description, then its agent type: `review` ("Opus review of the diff", a code-reviewer agent), `plan`, `fix`, `test`, `explore` ("Find the callers", an Explore agent), `docs` or `build`, and `crew` when nothing fits. So an agent and its reviewer read `def-197` and `review`. When two or more ships would share that label, ignoring case, or it would read `Captain`, `crew` or a role, the ship adds the next word of its worktree name, and the next, until no other ship shares it, cut to fit 11 characters, so the label reads like the Rex session name: `deps-gems`, `deps-playwright` and `deps-rails` read `deps-gems`, `deps-playwr` and `deps-rails`, `def-127-a` beside `def-127-b` read just that, and a lone `review-fixes` reads `review-fixe`. Only the last word is cut, and only when 3 of its letters fit; a first word too long for the short label reads whole when it fits (`monitoring-queries` beside `analytics-docs` reads `monitoring`). A ship whose name clashes with no other keeps its short label, so a label can widen or shorten as ships join and leave. Ships that still can't be told apart (the same worktree name in two repos) add a number to that label without cutting it further, so a numbered label may run past 11 characters: `harbor-prun-1` and `harbor-prun-2`. When only one of them reads its worktree name uncut, that one keeps the label and only the others are numbered: `deps-playwr` beside `deps-playwright` reads `deps-playwr`, and `deps-playwright` reads `deps-playwr-1`; a worktree named `agent` reads `agent`, and a one-word name too long for 11 characters beside it reads `agent-1`. No two ships share a label, and a number never makes another worktree's name. A label counts as part of its boat, so labels never touch another boat or label: a clashing ship's wider label makes its boat wider, and a boat whose label widens past its neighbour is placed again like a new boat. The pile's roles are named once under it when they fit. Labels are the first thing to go: none below 50 columns, and none when their extra row per lane would cost the harbor one of its first two lanes. With a single ship nothing changes.

**Running and idle.** When Rex has a fresh record from a ship's Claude, it decides: Claude reports `working` for its whole turn, through a foreground subagent, a long tool call and a Monitor wait, and `done` once the turn is over. A ship that only keeps watch (a live Monitor after its turn) still runs under `done`. A `working` record more than 10 seconds old can't keep a ship running once its transcript says the turn is over and nothing is open, unless a background subagent or Monitor still reports `working`: a Claude killed mid-turn may leave one behind. Without such a record, the transcript decides. A session is running while it is busy, however quiet its transcript is: a tool call is open (a long test run, a long shell command, a foreground subagent), the model owes a reply (a tool result or a prompt came in and it is thinking), or a watch it started is live (a Monitor or a background command it will be woken by, as a controller waiting on its inbox is). It also runs for 10 seconds after any write. It is idle, and its boat anchors and snoozes, when its turn has ended (or you interrupted it) and nothing it started is still live. Each busy state has a bound so a crash or a killed tool can't keep a boat sailing forever: an open tool call or a background command counts for 30 minutes with no write and no result, a reply owed for 5 minutes, and a Monitor until its own timeout, at most 30 minutes. A subagent follows the same rule; the `finished` mark in its meta file stays authoritative, and without one it is done once it is busy with nothing and its file has been quiet 30 seconds. A main session whose foreground subagent is still running runs too, past any bound. A controller ship that only keeps watch doesn't hold the attention call. The transcript can't show a permission prompt; Rex can, so a session waiting on one shows blocked (see "Blocked ships" above). Without Rex it shows running until you answer it, or for 30 minutes.

A finished subagent leaves both the tree and the harbor 180 seconds after its last transcript entry (`--keep-done` changes this), and the header counts them, e.g. `· 20 done`. Ships never leave, and neither does a subagent that is running, leads a running one, or has a finished subagent of its own still on screen.

Model colors: **opus** purple, **sonnet** orange, **haiku** blue, everything else (fable, unknown) green. Yellow is reserved for the captain's skull. The main ship's sail carries a white Jolly Roger (crossed bones, plus a skull on the bigger sails).

Boat size follows token burn (input + cache creation + output, counted once per message). Cache reads are collected but not shown or counted in the burn:

| Burn | Boat |
| --- | --- |
| under 50k | rowboat |
| 50k to 300k | sloop |
| 300k and up | galleon |

Row marks: `✓` done, a spinner for running, `·` idle, `⚑ <kind>` blocked (just `⚑` when the row is too narrow), `✗` a ship whose Claude reported an error (its second line says `error: <message>`). A ship's row can have a dim second line under it, `↳`, saying what Rex knows of that ship: `session closed`, a blocked ship's question and how long it has waited (`Which branch? · waited 3m`), what a working Claude reports it is doing (`Writing …/probe.txt`), `Claude exited` when its session is still open but Claude's block has gone (at once when the event stream saw the exit, then with its exit code, `Claude exited (0)`; else after two reads in a row), the Tests tab (`tests running` while a command runs in it, `tests shell exited (N)` once its shell has gone), the Server tab (`server :3001`, its first port, or `server exited (N)`), the setup values `LS_VALUES` names, as `ls` shows them (`port 3001`), and for an agent's ship: when it last checked in (`checked in 12m ago`, its newest report in the inbox, read or not; left out when the row already says `idle` from about the same moment) its git progress (`+3 · 2 dirty · 12m`: commits ahead of base, changed files, the last commit's age), and last its context size, `ctx 84k`: the prompt size of the last message in its transcript, as a token count (the transcript doesn't say how big the window is). When Rex has no activity line for a running ship, the line names the tool call its transcript has open instead (`Bash pytest -q`). A running subagent's row shows its open tool call after its label (`[Read fleet.py]`), only when that fits beside the whole label. An Agent call never counts: its subagent has a row of its own. A repo with the Tests tab off, or no server, shows nothing for that tab. Second lines go first when space is short: none below 40 columns, and when they would push the tree past its share of the pane, or leave the harbor fewer than its 8 rows where the rows alone would leave them, the lowest ones go until it fits. Every ship `agent-session __ships` lists gets a row, also before its Claude has written a transcript; such a row shows `?` for the model and takes its status from Rex alone. The header ends in `rex stale 40s` once the last good Rex read is no longer fresh (as above), and in `no rex` when the panel runs inside Rex (or has read it before) and has no read from the last minute. When a ship's transcript stops looking like the format the panel reads (prompts and tool results keep coming but no assistant message folds, replies lose their usage, model, stop reason or timestamp, entries fail to fold, or tool calls never get a result, each well past anything a real transcript does), the header warns in yellow, `transcript format not recognised (<version>)`, instead of showing a frozen fleet; an entry the panel can't read is skipped and the rest still folds. Fixtures of each Claude Code version's format are in `tests/fixtures/transcripts/`; that folder's README says how to add the next version. A `?` after a label means the subagent could not be matched to a parent call and is shown under main; so is one of two subagents whose transcripts each name the other as parent.

A controller's panel also shows whether its inbox follower (`agent-session inbox --follow`) is running, last in the header: `inbox ● watching` (green dot) or `inbox ○ not watching` (all in red). An agent's panel never shows it, and neither does a panel that can't find `agent-session`. The mark comes from the heartbeat file the follower writes at the start of each pass. The follower counts as watching while its process is alive and its last beat is at most 30 seconds old, or 5 times its `--interval` plus 15 seconds when that is longer, but never more than 10 minutes. A follower that exits or is killed usually reads as not watching at the next refresh, a few seconds later. One that has exited but whose process isn't reaped yet still counts as alive, so it can take up to the whole freshness window (30 seconds at the default interval). A header too narrow for everything drops whole parts, in this order: the session id, `K done`, `N ships`, the word `agent-panel`. Then the healthy mark shortens to `inbox ●`, the repo name is cut with `…` and then goes, and the healthy mark becomes the dot alone, then goes too. Warnings never drop: `rex stale` or `no rex`, `inbox ○ not watching`, and the queue's cues below. When the warnings alone don't fit, `inbox ○ not watching` shortens to `inbox ○`, then `○`, and the line is cut at the right with `…`. A header with no marks narrows the same way. The panel asks `agent-session` where the file is, in the panel's own environment, and counts the follower as watching only when the inbox named in the file is the panel's own. A follower started with an `AGENT_SESSION_INBOX` the panel doesn't share watches another inbox, so it reads as `not watching`. So does one under a different `XDG_STATE_HOME`, which writes its file somewhere the panel doesn't look.

**Idle time.** An idle agent ship's row ends with how long it has been idle, `idle 12m`. The time runs from the
newer of its transcript's last entry and, when Rex decides the row, the time of Rex's record. The flagship, the
controller's row and subagents never show it, and a row with neither time doesn't either. It is the first thing a short
row drops: it goes before the label is cut, and before the effort and the burn bar.

**The band and Your turn.** A controller's panel has a band between the table and the harbor. In it, the Your turn
box lists what waits on you, oldest first, each with its age on the right. A blocked agent ship shows as
`⚑ answer <ship>: <question>`, until it is no longer blocked. The controller's asks, from `agent-session todo`
(see [agent-session.md](agent-session.md)), show as `▸ <line>`. The controller's own blocked state is not on the
list, since its pane is beside the panel. With nothing on the list, the box says `nothing waits on you`. Until the panel
has read the controller's list (it needs `agent-session` and one good `__ships` read), it says `todo list not read`
instead, and shows that in its title when blocked ships are listed. When a read of the list fails after a good one
(the file was cut short or isn't valid JSON), the box keeps the last list and its title says `stale`. It shows up to
6 items. When more wait than fit,
the oldest show and the last row says `+3 more · agent-session todo`. When a hidden item is an `--also-repo` ship,
which that command doesn't list, the row says only `+3 more`. When something waits, the box's title row is a solid
red bar in bold white, `⚑ YOUR TURN · 2 waiting`, counting every item, hidden ones too. Each item's text is bold and
its age is yellow, turning bold red once it has waited an hour. When nothing waits, or the list hasn't been read, the
title stays a calm dim rule, `─ Your turn ───`. A `stale` or `todo list not read` note shows in either title. An
agent's panel has no band.

Your turn also lists each agent worktree to clean up: one that no queue item links or matches (see Up next below)
and that has been idle for more than 5 days reads `▸ review & delete: deps-gems (idle 6d)`. It has no age column,
since the idle time is in its text, and it sorts after the dated items. Idle runs from the newer of the ship's
transcript's last entry and, when Rex decides its row, Rex's record time; a ship with neither is never listed. These
need a good queue read, since only the queue knows which ships have an item.

The band takes the rows left once the header, the table and the harbor's 8 rows have theirs. It needs room for its
title and 2 items. When that room isn't there and the box has items, the table's second lines go first. When the band
and the harbor still don't both fit, Your turn wins only when it has items: the band gets every row below the table
and the harbor hides. An empty box hides instead and the harbor keeps its 8 rows, so an empty box never hides the
boats. In a pane too short for the harbor anyway, an empty box takes the rows below the table. An empty box never
costs the table its second lines either, though the harbor's 8 rows still come before them. The table's rows never
give way to the band.

**Up next.** On a controller's panel, once the queue has been read, a full-width row sits directly above the band.
Its title says where the order comes from and how old it is: `─ Up next · from ROADMAP.md · edited 2h ago`,
`from GitHub Project acme/7 · synced 3m ago`, or `from agent-session queue`. A stale or broken source says so instead
(`stale 12m`, `no table under Roadmap`), and waiting suggestions add `· 2 suggestions`. Below it, up to 8 lines:

```text
1 feat-23: CSV export ◐ feat-23                 2 def-41: Login redirect loop ⚑ def-41
3 feat-27: Dark mode · after feat-23            +2 more
off-list: label-clash ◐ · deps-gems review & delete
```

Each open item shows its rank, its id, its title cut to 30 characters, and the linked ship's mark and label, or
nothing when no ship is on it, `2 ships` (two agents match and neither is linked) or `· after <id>` (it waits for
that item). Two items share a line from 100 columns; narrower, one each. Past the last line, `+k more` takes the last item's place. A
merged, deployed, done or finished item leaves Up next; the plain `agent-session queue` list keeps it. On a line of
its own an item also shows its epic and details (`[bug] PR #12 checks passing, approved`) when they fit. The
`off-list` line lists the agent worktrees no item links or matches, each with its mark; one idle for more than 5
days says `review & delete` instead. When agents sit idle while Up next is empty or down to `QUEUE_LOW` unstarted
items, a yellow line says so and how to feed it: `Up next is empty while 2 agents are idle · add a row near the top
of ROADMAP.md's table`. A spare line then explains why. With nothing set up, Up next says `Feed Up next: a GitHub
Project, ROADMAP.md, or queue add · agent-session queue setup`. When no queue read has worked for a minute, the title
says `queue not read` and every ship is on the off-list line, with no `review & delete`.

Up next takes its rows only from what the band may have, after Your turn's title and 2 items and the log's
minimum. It never takes the harbor's 8 rows, so an empty Your turn that hides keeps Up next hidden too. It needs its
title and one line, and shrinks to that before the band loses anything. While it is hidden, the header carries its
cues instead, in yellow: `coal: empty` or `coal: low` when the nudge holds, and `acme/7 stale 12m` for a stale GitHub
Project.

**The coal pile.** On a controller's panel with a queue, a small heap of coal in four greys sits on the quay at the
harbor's right edge. It has three sizes: 1 or 2 unstarted items, 3 to 5, and 6 or more. It never covers a boat or the
pier, and it isn't drawn below 50 columns.

**The ship's log.** The band's right half lists the last fleet events, newest first, each with its time:

| Event | Line |
| --- | --- |
| A ship's turn ended | `14:44 ✓ feat-23 checked in: <first line of its last message, as plain text>` |
| A ship turned blocked | `14:46 ⚑ def-41 blocked: <question>`, red while that same question waits |
| An agent's merged worktree went away | `14:31 ⚓ feat-19 merged` |
| A worktree appeared | `14:02 ⛵ feat-27 launched` |
| The flagship called its advisor | `14:20 ◆ advisor call` (`×3` when several came at once) |

A turn end can come from Rex (`done`) or from the transcript; either way it is one line. When Rex is first, the
line gains the message's first line once the transcript catches up. That line is cut to 200 characters. The
flagship's own turn ends and blocks are not listed: its pane is beside the panel. The log keeps the last 50 events
in memory and shows up to 6. When the panel starts, the log lists only the ships blocked at that moment, timed from
when they blocked; nothing else from before the start is rebuilt. Like the sounds, it treats what the panel finds at the start,
and with its first Rex read, as no news.

The log shows only once it has an event. From 90 columns it sits beside Your turn, the two halves split evenly with a
column between them; until its first event, Your turn keeps the whole width. Narrower, it stacks below Your turn.
Its rows come after Your turn's title and 2 items and after the table's second lines: it needs its title and 2
events (fewer when it has fewer), then any rows left go first to Your turn and then to the log. It never takes the
harbor's rows, with events or without, so it never hides the boats. When stacked rows are short, the log gives way
before Your turn does.

Quit with ctrl+q.

## Read-only promise

agent-panel only reads transcript files under the Claude config dir and, on a controller's panel, the inbox follower's heartbeat file and the controller's `todo.json`. It never writes there, installs hooks, edits settings or sends input to a session. It makes no network call itself; one command below may start a background `gh` read, as it says. It runs these commands:

- `git worktree list`, read-only, every few seconds to find the fleet. A controller's panel also reads each worktree's branch and commit from it, and when one leaves, checks with read-only git (`symbolic-ref`, `rev-parse --verify`, `merge-base --is-ancestor`) whether its work was merged.
- One Rex event stream per panel: a child `rex --autostart=false do --all <agent_panel/lua/watch.lua>` that only listens to Rex's status, session and process events and prints them as lines for the panel. It never attaches to a session or writes to Rex, but Rex lists it as a connected `cli` client of every session while it runs. It is the panel's child, so it ends with the panel (or at its next heartbeat, within 5 seconds, if the panel dies). While it runs, the panel calls `agent-session __ships` only at the stream's start, when the fleet changes (a session opens, closes or is renamed, a Claude exits, a Tests or Server tab's process changes; at most every 2 seconds on a controller's panel and every 10 on an agent's), and once a minute. When the stream can't start, goes quiet for 15 seconds or ends (a Rex restart ends it at once), the panel polls as below and tries the stream again after 1, 2, 4, 8, 15, then every 30 seconds, keeping what it last showed until a newer read lands.
- `rex --autostart=false whoami --json`, inside a Rex pane only, on a background thread with a 3-second limit, to learn which session the panel's pane is in: until it knows (every 5 seconds, and when the stream starts), every 10 seconds while no stream runs, and every 5 seconds while the panel's session is closed. Rex keeps a session closed by hand running, hidden, for up to 10 minutes so the close can be undone. While it does, the panel goes dormant: it stops its stream, reads and drawing until an undo brings the session back, and Rex ends it when the hold runs out (the panel ends itself 11 minutes in, if Rex hasn't).
- `agent-session __ships --json`, one per repo (the flagship's and each `--also-repo`, run in that repo's main checkout), as above while the stream runs and otherwise at most every 2 seconds on a controller's panel and every 10 on an agent's, never on the drawing thread, with `AGENT_SESSION_NO_AUTOSTART=1` so it never starts a Rex server, a 2-second limit and its errors discarded. It is called with `--wide`. It only lists Rex sessions and reads their views, program status, and the Tests and Server tabs' processes and listening ports (read-only Rex API calls), through one `session.attach_all` that Rex lists as no client of any session. When that call is missing, or Rex refuses a read, it attaches to that one session (`session.attach`) and reads it again. It also reads each agent's setup values file in its git dir. It creates, closes, focuses and types into nothing. The launcher makes and removes its own temp files.
- Read-only git in each agent's worktree, at most every 5 seconds, on a background thread, each command limited to 2 seconds: `git --no-optional-locks status --porcelain` (it never takes the index lock), `git rev-list --count HEAD ^refs/heads/<base> ^refs/remotes/origin/<base>` (commits on neither copy of the base, so an agent started from a newer `origin/<base>` doesn't count origin's commits) and `git log -1 --format=%ct`. The base is found as above (`symbolic-ref`, `rev-parse --verify`), once per repo in the same pass. The same pass lists the names of the files in the inbox that `__ships` names and in its `read/` folder, once per inbox however many ships share it, and opens none of them.
- `agent-session queue --json`, on a controller's panel only, in its repo's main checkout, at most every 10 seconds, on the same background refresh as `__ships` and after it, never on the drawing thread, with `AGENT_SESSION_NO_AUTOSTART=1`, a 5-second limit and its errors discarded. It lists Rex sessions and reads each open agent's view and program status (read-only Rex API calls), through one `session.attach_all` that Rex lists as no client of any session. When that call is missing, or Rex refuses a read, it attaches to that one session (`session.attach`) and reads it again. It creates, closes, focuses and types into nothing. It does write in the repo's agent-session state directory: it records branch tips in `queue-seen.json`. And when the repo sets `QUEUE_SOURCE=gh-project ...`, `MERGE_CHECK=gh` or `QUEUE_META`, it starts at most one background `gh` read a minute (each `gh` call limited to 4 seconds), which writes its results there too. It never writes the repo, a roadmap file or GitHub.
- `afplay` to play the bundled WAVs (`--no-sound` turns all sound off).
- No command, one file: on a controller's panel, each `__ships` refresh also reads the inbox follower's heartbeat, the file that `__ships` names (`<state>/inbox.heartbeat`), on the same background thread and never on the drawing thread. It checks the pid in that file with signal 0, which sends nothing. The panel never writes, moves or removes that file.
- No command, one more file: on a controller's panel, the same refresh reads the controller's asks, `todo.json` in the state directory that `__ships` names, at most 1 MiB of it. A missing file is an empty list, and a file it can't read keeps the last list it read. The panel never writes, moves or removes that file; only `agent-session todo` writes it.

Besides drawing, its side effects are the sounds and what `agent-session queue --json` records in the state directory, above.
