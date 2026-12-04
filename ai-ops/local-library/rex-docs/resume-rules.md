# Customize Resume Rules

Resume rules decide which programs Rex can automatically resume when it
restores a session. Each rule is a setting in your [configuration file](/rex/docs/customize/config),
set with `rex.set`:

```
-- Only resume Claude Code in projects under ~/code
rex.set("resume.trust.claude.dir", "~/code")

-- Never resume Codex
rex.set("resume.trust.codex", false)
```

[Session Restore](/rex/docs/features/session-restore) explains what restoring brings
back and when.

## How Rex Decides

Rex resumes a program in two cases:

1. The program supports the [Program Resume Protocol](/rex/docs/build/program-resume) and there is a trust rule defined to allow it.
2. A program runs with a matching `detect` rule. See [Detecting Programs](#detecting-programs). This allows any program to
   be resumed without relying on the program itself supporting the feature
   directly.

A rule has three parts:

| Part | Description |
| --- | --- |
| `command` | The start of the resume command, such as `claude --resume <uuid>`. |
| `flags` | Each flag the program can be started with, and whether it comes back when the program is resumed. |
| `dir` | The directories the program may be resumed in. |

Rex doesn’t trust a program’s report. It takes the report it sent and
cross-checks it with your rules and takes your rules as truth.

For a rule with flags, Rex filters the command that a restart runs. Rex
takes the command sent by the report, then drops any disallowed flags from
the command line. Example:

```
started as  claude --dangerously-skip-permissions --model opus -c "fix the tests"
resumed as  claude --resume 015d3962-... --dangerously-skip-permissions --model opus
```

Rex also performs a number of its own checks. For example, the process must
also be the program the command starts. For example, `claude` and `/opt/homebrew/bin/claude` both count as `claude`, and so does `node /opt/homebrew/bin/claude`, the way an npm install of Claude Code runs.

A program that runs under a program other than a shell, such as a sandbox, is
not trusted. Resuming the command alone would leave the sandbox out. An
exception to this rule is a program that restarts itself, e.g. Gemini CLI
does this, but this rule is applied generally.

## Built-in Rules

| Rule | Command | Flags |
| --- | --- | --- |
| `claude` | `claude --resume <uuid>` | 44 kept, 12 dropped |
| `codex` | `codex resume <uuid>` | None |
| `copilot` | `copilot --resume <uuid>` | 57 kept, 10 dropped |
| `crush` | `crush --session <uuid>` | 8 kept, 6 dropped |
| `gemini` | `gemini --resume <uuid>` | 20 kept, 8 dropped |
| `opencode` | `opencode --session <id>` | None |
| `pi` | `pi --session <uuid>` | None |

The `claude` rule keeps the flags that shape a session, such as `--model`, `--permission-mode` and `--dangerously-skip-permissions`. It drops the flags
that pick a session or start a task, such as `--continue`, because `--resume` does that job instead. A Claude Code started with `--print`, or with
any flag the rule doesn’t list, is not resumed.

The `copilot`, `crush` and `gemini` rules sort flags the same way. Each one
keeps the flags that skip permission prompts, such as `--yolo`, so a session
that skipped them still skips them when it comes back.

A rule without flags trusts its command with nothing after it.

[Session Restore](/rex/docs/features/session-restore#programs-that-resume) lists which
of these agents report today.

### Turning Off the Built-in Rules

```
rex.set("resume.defaults", false)
```

Every built-in rule is left out, including one that your file changed a part
of. Rex warns about each such change, since you probably expected it to apply.
A rule your file sets in full is kept, even if it has the name of a built-in
rule.

### Changing a Built-in Rule

You can change any of the built-in rules the same way you’d configure
a custom rule: via `rex.set` and named as `resume.trust.<program>`.

Remove a rule with `false`:

```
rex.set("resume.trust.codex", false)
```

Limit a rule to one directory, or a list of them. A program started in a
directory inside one of them counts too:

```
rex.set("resume.trust.claude.dir", "~/code")
rex.set("resume.trust.claude.dir", { "~/code", "/srv/work" })
```

`~` is the home directory of the user the Rex server runs as.

On Windows, a directory ignores the case of A to Z, `/` and `\` are the same, and `~\code` works as well as `~/code`. A directory must
start with a drive letter, such as `C:\`, or a share, such as `\\server\share`. On macOS and Linux, a directory must match the case on
disk, even on a volume that ignores case.

Change one flag with a key below `flags`. The flag’s name is everything after `flags.`:

```
-- Don't resume a Claude Code started without permission checks
rex.set("resume.trust.claude.flags.--dangerously-skip-permissions", false)
```

`false` takes the flag out of the rule, so a program started with that flag is
not resumed at all. `"refuse"` means the same. `"keep"` and `"drop"` set
whether the flag comes back.

```
-- Resume Claude Code with permission checks turned back on
rex.set("resume.trust.claude.flags.--dangerously-skip-permissions", "drop")
```

This works for a flag that takes a value too. `"keep"` or `"drop"` changes
only whether the flag comes back, and the rule still knows how many values
the flag takes:

```
-- Resume Claude Code without the --model it was started with
rex.set("resume.trust.claude.flags.--model", "drop")
```

Since Rex builds the command from the rule, a dropped flag stays out even
when the program reports it.

To replace a built-in rule, set the whole rule. Nothing of the built-in rule is
kept:

```
rex.set("resume.trust.claude", {
  command = { "claude", "--resume", rex.match.uuid },
  flags = {
    ["--model"] = { "keep", values = 1 },
    ["--continue"] = "drop",
  },
})
```

The calls take effect in order, so a whole rule set after `claude.dir` replaces that `dir` too.

## Adding a Rule

Add a rule with a new name under `resume.trust`:

```
rex.set("resume.trust.lazygit", {
  command = { "lazygit" },
  dir = "~/code",
})
```

`command` is a list. Its first element is the program’s name or an absolute
path, and a name such as `lazygit` matches only that name, never a path such
as `/tmp/x/lazygit`. For a program that goes by more than one name, the first
element can be a list of names:

```
rex.set("resume.trust.cursor", {
  command = { { "agent", "cursor-agent" }, "--resume", rex.match.uuid },
})
```

Each later element is one of these:

| Element | Matches |
| --- | --- |
| `"--resume"` | That exact string. |
| `{ "--resume", "-r" }` | Any one of the strings. |
| `rex.match.uuid` | A UUID, such as `015d3962-6f9e-45c3-92bc-c7cef5068215`. |
| `rex.match.id` | 1 to 128 letters, digits and underscores. |
| `rex.match.name` | A name, such as `my-proj`, `1234.tty.host` or `deploy/web`. |
| `rex.match.under(dir)` | An absolute path inside `dir`, but not `dir` itself. |

`rex.match.under` compares the path as text, so a path with `..` in it never
matches. Right before Rex resumes the program, it checks the path again after
following symbolic links.

`flags` is a table keyed by flag name. A flag that takes no value is one of
three words:

| Word | Description |
| --- | --- |
| `"keep"` | The flag comes back when the program is resumed. |
| `"drop"` | The flag is left out when the program is resumed. |
| `"refuse"` | A program started with the flag is not resumed. `false` means the same. |

A flag that takes values is a table that says how many:

```
flags = {
  ["--verbose"] = "keep",
  ["--continue"] = "drop",
  ["--model"] = { "keep", values = 1 },
  ["--debug"] = { "keep", values = "optional" },
  ["--add-dir"] = { "keep", values = "many" },
}
```

| `values` | Takes |
| --- | --- |
| `"none"` | No value, the same as the word alone. |
| `1` | The next argument, even one that starts with `-`. |
| `"optional"` | The next argument, unless it starts with `-`. |
| `"many"` | Every argument up to the next one that starts with `-`. |

The table can also give its word as `action`, as in `{ action = "keep", values = "many" }`.

`--name=value` gives a long flag its value in the same argument. Anything that
isn’t a flag or a flag’s value, such as a prompt, never comes back, and neither
does anything after a bare `--`.

A rule without `flags` trusts its command and nothing after it, and never
reads the command line the program was started with. A rule with `flags` is
stricter: a program started with a flag the rule doesn’t list is not resumed.

`flags` doesn’t need to list the flags in the rule’s own command. When a
resumed program’s command line starts with the rule’s command, such as `x --resume <uuid>`, Rex skips that part before it reads the flags. List the
flag anyway if the program can be started with it some other way, such as a
bare `--resume` that opens a session picker.

`dir` is one directory or a list, as for a built-in rule. Without it, or with `dir = false`, the program may be resumed in any directory.

### Excluding Subcommands

Some subcommands mean the program has no session in the terminal to bring
back. `crush run "fix the tests"` runs one prompt and exits. List such words
in `except`:

```
rex.set("resume.trust.crush.except", { "run", "server" })
```

A program is not resumed when the first plain argument it was started with is
one of these words. The first plain argument is the first one that isn’t a
flag in `flags` or one of that flag’s values. For the `crush` rule, where `-y` takes no value and `-c` takes one:

| Started as | Resumed |
| --- | --- |
| `crush run "fix the tests"` | No |
| `crush -y run "fix the tests"` | No |
| `crush -c run` | Yes, because `run` is the value of `-c` |
| `crush "run the tests"` | Yes, because the prompt isn’t the word `run` |
| `crush -- run` | Yes, because `run` comes after `--` |

The words match exactly, case included. One word, as in `except = "run"`,
counts as a list of one, and `false` clears the list:

```
rex.set("resume.trust.crush.except", false)
```

A rule with `except` must also have `flags`, even `flags = {}`, because only `flags` says which arguments are a flag’s values. A word can’t be empty,
start with `-`, or hold a space. For a flag that means the same thing, such
as `--print`, leave the flag out of `flags`, or set it to `"refuse"`.

### Fixed Text Before an ID

Some programs put fixed text in front of an ID. Amp names a thread `T-` followed by a UUID. Rex doesn’t ship a rule for Amp, but you can write one
with the `prefix` option:

```
rex.set("resume.trust.amp", {
  command = { "amp", "threads", "continue", rex.match.uuid { prefix = "T-" } },
})
```

`rex.match.uuid`, `rex.match.id` and `rex.match.name` all take `prefix`. It
must match exactly, case included, and the rest of the argument must be what
the matcher matches.

## Detecting Programs

Rex can also resume programs that don’t support the program resume protocol,
such as `ssh`, `htop`, or `tail` at the time of writing these docs.

```
rex.set("resume.trust.ssh", {
  command = { "ssh", rex.match.any },
  flags = { ["-A"] = "keep", ["-p"] = { "keep", values = 1 } },
  detect = true,
})
```

With this rule, a terminal that ran `ssh -A devbox` runs it again after a
restart. When you quit it, you’re in your shell in the same directory.

### Matching a Command Line

The command line must be the rule’s command, word for word. Only flags the
rule lists may come before, between or after its words. The program comes
back with the flags in the order you typed them, without the ones the rule
drops.

| You write | Matches | Doesn’t match |
| --- | --- | --- |
| `{ "ssh", { "devbox", "build1" } }` | `ssh devbox`, `ssh build1` | `ssh prod`, `ssh devbox ls`, `ssh -A devbox` |
| The `ssh` rule above | `ssh devbox`, `ssh -p 2200 -A devbox` | `ssh devbox ls`, `ssh -v devbox`, `ssh -p2200 devbox` |
| `{ "htop" }` | `htop` | `htop -d 10` |
| `{ "nvim", rex.match.under("~/code") }` | `nvim main.go` in `~/code/rex` | `nvim main.go` in `~`, `nvim ../../.ssh/id_ed25519` in `~/code/rex` |

A rule without `flags` allows no flag here. That’s not how it works for a
program that reports, where a rule without `flags` never reads the command
line the program was started with. To allow a flag, list it.

`rex.match.any` matches any one argument that isn’t empty and doesn’t start
with `-`. It works only in a rule with `detect`, because a program that
reports could put anything in its place.

**A runner with `rex.match.any` means “run anything”.** A rule such as `{ "npx", rex.match.any }` brings back `npx` with whatever it ran, and Rex
runs that after a restart without asking. For a runner such as `npx` or `docker exec`, write out the words you mean instead.

In a `detect` rule, `rex.match.under(dir)` also matches a path relative to
the program’s working directory, such as `main.go` above. The program comes
back with the path as you typed it. Write `dir` as the real path, not one
through a symbolic link, such as `/private/tmp` rather than `/tmp` on macOS.

### When Rex Detects a Program

Rex looks at the foreground program of each terminal. A background job is
never detected.

* A program that runs under another program, such as `sudo htop`, is not
  resumed, as for a program that reports.
* A program that reports for itself always wins over detection.
* A detected program is detected again once it comes back, so it comes back
  after every restart. Turning `detect` off, or removing the rule, stops that
  at once.
* The program comes back under the rule’s name for it, such as `ssh` rather
  than `/usr/bin/ssh`, found on `PATH`.

Only the command line comes back. These never do:

* A variable set for the program, as in `env X=1 htop`. The program comes
  back without it.
* A dev shell the program ran in, such as `nix develop -c`.
* `sudo`, since a program under it is not resumed at all.

### Choosing What to Run

Some programs don’t look in the process list like the command that started
them. npm changes its command line to the one argument `npm run dev`, and
Xcode’s `python3` on macOS runs as a program named `Python`. For these, `command` says what the process looks like, and `run` says what Rex starts in
its place:

```
rex.set("resume.trust.dev", {
  command = { "npm run dev" },
  run     = { "npm", "run", "dev" },
  dir     = "~/code",
  detect  = true,
})

rex.set("resume.trust.django", {
  command = { "Python", "manage.py", "runserver" },
  run     = { "python3", "manage.py", "runserver" },
  detect  = true,
})
```

`run` needs `detect = true`. It is a list of fixed words, the program first,
with no matchers. Nothing from the command line is added to it, not even a
flag the rule keeps. Empty arguments at the end of a command line are
ignored, so the first rule matches npm’s `"npm run dev" "" "" ""`.

To see what to write, run the program, and from another terminal ask for the
foreground process of the terminal it runs in:

```
rex block call -b <block> process
```

`foreground.argv0` is the first argument of the program’s command line, and `foreground.name` is the file it runs. For `npm run dev`, `argv0` is `"npm run dev"` and `name` is `node`. For Xcode’s `python3`, both end in `Python`.

Changing `run`, or turning `detect` off, stops a saved program from coming
back.

## Disabling Program Resumption

Disable the builtins and remove any custom rules:

```
rex.set("resume.defaults", false)
```

Verify with `rex config check`:

```
$ rex config check
...
resume rules: 0
  not in force:
    claude, codex, copilot, crush, gemini, opencode and pi off because resume.defaults is false at init.lua:1
```

Sessions are still restored. Each terminal starts a plain shell in its saved
directory instead of the program that ran there. This can’t be disabled via
configuration today.

When resumption is disabled, reporting is still allowed and still saved.
If you disable resume, run some programs, then enable resume, those programs
will resume on the next restart.

## Example: Neovim Sessions

Neovim doesn’t report a resume command on its own, so this example has two
parts. In Neovim’s configuration, report `nvim -S <file>` each time a session
is saved:

```
-- ~/.config/nvim/init.lua
local token = vim.env.OSC7577_TOKEN
vim.env.OSC7577_TOKEN = nil

vim.api.nvim_create_autocmd("SessionWritePost", {
  callback = function()
    if not token then return end
    local argv = { "nvim", "-S", vim.v.this_session }
    for i, arg in ipairs(argv) do argv[i] = vim.base64.encode(arg) end
    -- This process is Neovim's server. The terminal runs its parent, the TUI.
    local body = ("pid=%d:time=%d:argv=%s"):format(
      vim.uv.os_getppid(), os.time(), table.concat(argv, ","))
    local mac = vim.fn.sha256(body .. ":" .. token)
    io.stderr:write("\27]7577;", body, ":mac=", mac, "\27\\")
  end,
})
```

In Rex’s configuration, trust that command for session files in one
directory:

```
rex.set("resume.trust.nvim", {
  command = { "nvim", "-S", rex.match.under("~/.local/state/nvim/sessions") },
})
```

`-S` runs the session file as a script, so a rule that trusted any path would
run any file. `rex.match.under` limits it to the one directory.

Save a session there with `:mksession ~/.local/state/nvim/sessions/work.vim`, and Rex resumes Neovim
with it. A session saved anywhere else isn’t resumed.

A wrapper script that reports for another program and then runs it, like the
one on the [protocol page](/rex/docs/build/program-resume), can’t be trusted by a
rule. Its report starts with the wrapper, and the process Rex finds is the
program it ran.

## Debugging

`rex config check` lists the rules in force, the parts your file changed, and
the rules that are not in force. For this file:

```
rex.set("resume.trust.codex", false)
rex.set("resume.trust.claude.dir", "~/code")
rex.set("resume.trust.claude.flags.--dangerously-skip-permissions", false)
rex.set("resume.trust.nvim", {
  command = { "nvim", "-S", rex.match.under("~/.local/state/nvim/sessions") },
})
```

```
$ rex config check
...
resume rules: 7
  claude (built in)
    command: claude --resume <uuid>
    dir: ~/code (init.lua:2)
    except: mcp, ultrareview, attach, agents
    flags: 43 kept, 12 dropped
      --dangerously-skip-permissions removed (init.lua:3)
  copilot (built in)
    command: copilot --resume <uuid>
    except: init, workflow
    flags: 57 kept, 10 dropped
  crush (built in)
    command: crush --session <uuid>
    except: run, server
    flags: 8 kept, 6 dropped
  gemini (built in)
    command: gemini --resume <uuid>
    flags: 20 kept, 8 dropped
  nvim (init.lua:4)
    command: nvim -S <path under ~/.local/state/nvim/sessions>
  opencode (built in)
    command: opencode --session <id>
  pi (built in)
    command: pi --session <uuid>
  not in force:
    codex removed at init.lua:1
```

A rule with a mistake is left out, with a warning at the line that caused it,
and the other rules still apply. A mistake in a change to a built-in rule
leaves out the whole built-in rule. Here line 3 misspells `"keep"`:

```
rex.set("resume.trust.codex", false)
rex.set("resume.trust.claude.dir", "~/code")
rex.set("resume.trust.claude.flags.--dangerously-skip-permissions", "keeep")
```

```
$ rex config check
...
resume rules: 5
  copilot (built in)
    command: copilot --resume <uuid>
    except: init, workflow
    flags: 57 kept, 10 dropped
  crush (built in)
    command: crush --session <uuid>
    except: run, server
    flags: 8 kept, 6 dropped
  gemini (built in)
    command: gemini --resume <uuid>
    flags: 20 kept, 8 dropped
  opencode (built in)
    command: opencode --session <id>
  pi (built in)
    command: pi --session <uuid>
  not in force:
    claude left out for a mistake, see the warning for init.lua:3
    codex removed at init.lua:1
warning init.lua:3: setting: resume.trust.claude: flags: "--dangerously-skip-permissions": unknown action "keeep" (did you mean "keep"?), so this rule is ignored
```

Each warning names the line and the rule, then the mistake. These are the
common ones:

| You write | Rex says |
| --- | --- |
| `rex.set("resume.trust.claude.dirs", "~/code")` | `unknown member "dirs"(did you mean "dir"?)` |
| `{ cmd = { "x" } }` | `unknown member "cmd"(did you mean "command"?)` |
| `["--model"] = { "keep", value = 1 }` | `unknown member "value"(did you mean "values"?)` |
| `["--model"] = { "keep", values = "1" }` | `unknown values "1"(did you mean the number 1, without quotes?)` |
| `["--model"] = { "keep", values = 0 }` | `unknown values 0 (did you mean "none"?)` |
| `rex.set("resume.trust.my.tool", { ... })` | `a rule's name can't have a dot in it, so resume.trust.my.tool sets the member "tool" of a rule named "my", and this rule is ignored. Name the rule my-tool or my_tool` |
| `rex.match.uuid("T-")` | `rex.match.uuid takes one table of options, such as { prefix = "T-" }` |

A line that replaces a whole rule Rex ships, or its whole `flags` table, by
mistake also gets a warning that says what to write instead:

```
rex.set("resume.trust.claude", { dir = "~/code" })
rex.set("resume.trust.copilot.flags", { ["--model"] = { "keep", values = 1 } })
```

```
$ rex config check
...
warning init.lua:1: setting: resume.trust.claude: command is missing, so this rule is ignored. This line sets the whole rule, which replaces the rule Rex ships. To change one part of it, set resume.trust.claude.flags.<flag> or resume.trust.claude.dir instead
warning init.lua:2: setting: resume.trust.copilot.flags replaces the 67 flags of the rule Rex ships, so the rule lists only 1 flag, and a launch line with any other flag is not trusted. To change one flag and keep the rest, set resume.trust.copilot.flags.<flag> instead
```

A program written as a path from the home directory or the current one, such
as `~/bin/x` or `./x`, never matches, because a program reports its name or
its full path. Rex warns about it and says what to write:

```
warning init.lua:1: setting: resume.trust.x: command element 1: "~/bin/x" starts with ~, which stands for the home directory only in dir and in rex.match.under, so this rule never matches. Write the program's name, "x", or its full path, "/Users/you/bin/x"
```

`rex config reload` applies new rules to running terminals at once. If a
reload fails, the rules from the last load that worked stay in force. If no
load has worked since the server started, nothing is resumed until one does.

To see why a program in a terminal isn’t trusted, list the terminal’s records:

```
rex block call -b "$REX_BLOCK" program_resume_records
```

A record that isn’t trusted has an `untrusted_reason`:

| Reason | Description |
| --- | --- |
| `no_rule` | No rule names the command. A path outside a `rex.match.under` directory gives this reason. |
| `program_differs` | The process isn’t the program the command starts. |
| `wrapped` | The process runs under a program other than a shell, or itself, such as a sandbox. |
| `flag_not_listed` | The program was started with a flag the rule doesn’t list. |
| `flag_value` | A flag’s values don’t fit the rule, such as a value for a flag that takes none. |
| `word_excepted` | The program was started with a subcommand the rule lists in `except`, such as `run` in `crush run`. |
| `flags_differ` | The command goes on past a rule without `flags`, or a saved command has a flag the rule now drops. |
| `extra_argument` | A detected program’s command line has an argument the rule doesn’t name, such as `ls` in `ssh devbox ls`. |
| `dir_not_allowed` | The program would be resumed outside the directories the rule allows. |
| `launch_unreadable` | Rex couldn’t read the program’s command line. |
| `config_incomplete` | `init.lua` failed before its end, and no earlier load worked. |

A record that a `detect` rule found has `"source":"detected"`. A program that
no `detect` rule names gets no record. When a rule names the program but
doesn’t trust its command line, the record is listed with its reason, and
its `command` holds only the program’s name:

```
{"records":[{"owner":{"pid":62353,"name":"sleep"},"program":"sleep","cwd":"/Users/you/code","reported_at":"2026-11-27T19:29:38Z","source":"detected","untrusted_reason":"extra_argument","command":["sleep"]}]}
```

In `rex config check`, a rule with `detect` has a `detect:` line. It says `resumes without a report`, or `resumes without a report, if started with no flags` for a rule without `flags`.