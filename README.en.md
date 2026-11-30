# agent-hub

[한국어](README.md) | English

A tmux-based hub for running several Claude Code / Codex CLI sessions on one screen.
Pick a session in the left sidebar and it opens on the right; state, tokens and plan usage are visible at a glance.

> **Note**: This is an experimental project. Behavior and features may change without notice, and it is provided as is, with no warranty. Any problem that comes from using it (data loss, token or cost usage, closed sessions and so on) is the user's responsibility.

The interface itself is in Korean. Keys work the same whichever input language is active.

<p>
  <img src="docs/sidebar.svg" alt="Sidebar" height="520">
  <img src="docs/usage.svg" alt="Usage dashboard" height="520">
</p>

Every screenshot is rendered from made-up demo data (`scripts/screenshots.py`).

## Install

Requirements:

- macOS or Linux
- `tmux` 3.2 or later (needed for the popups)
- Python 3.10 or later (tested on 3.14). The `python3` that ships with macOS is 3.9 and will not work; check with `python3 --version`.
- The `claude` or `codex` CLI
- `zsh` is optional. When present, profiles are detected from your shell aliases (see [Profiles](#profiles)).

```
git clone https://github.com/sarcio/agent-hub.git
cd agent-hub
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

To run it from anywhere, link `bin/agent-hub` into a folder on your PATH.

```
mkdir -p ~/.local/bin
ln -s "$PWD/bin/agent-hub" ~/.local/bin/agent-hub
```

If `agent-hub --version` is not found, `~/.local/bin` is not on your PATH: add `export PATH="$HOME/.local/bin:$PATH"` to your shell config, or just run `bin/agent-hub` directly.

To update, run `git pull` and then `.venv/bin/pip install -r requirements.txt`. Starting the hub again swaps in the new sidebar code and keeps your sessions running.

## Run

    agent-hub                # open the hub (re-attaches if it is already running)
    agent-hub new            # register the current directory as a claude session
    agent-hub new codex ~/proj
    agent-hub new claude . -- --chrome   # extra CLI options go after --
    agent-hub profiles       # list detected profiles
    agent-hub stop           # stop the hub and every session
    agent-hub --version

## Sidebar keys

| Key | Action |
|---|---|
| `↑` `↓` / `k` `j` | Move |
| `⏎` / double click | Open a session; resume a past conversation |
| `n` | New session |
| `x` | Close a session (the conversation stays under past conversations) |
| `r` | Rename |
| `a` | Open the admin (AI) session |
| `o` / `F4` | Overview |
| `t` / `F3` | Activity timeline |
| `v` / `F5` | Live feed |
| `u` / `F6` | Usage dashboard |
| `q` | Detach (sessions keep running) |
| `Q` / `Ctrl+Q` | Quit the hub |
| `F2` / `Ctrl+\` | Jump back from a session to the sidebar |

## Screens

### Sidebar
- **Running**: for each session, its name and state, directory, profile and model, cumulative tokens, context usage and age.
- **Past conversations**: the first prompt and directory of closed conversations. `⏎` resumes one.
- **Plan usage**: the 5-hour and weekly limit usage per profile, with reset times. `~` means the figure is more than 30 minutes old.

There are four states: `●` working, `◆` waiting for input, `✓` done/idle, `✗` exited.

### New session (`n`)
Choose the profile, directory, model, CLI options and name.
Type the directory or pick it with the **folder browser** (`Ctrl+O`).

| Key | Folder browser action |
|---|---|
| `⏎` / `→` | Enter the folder |
| `←` / `⌫` | Go up |
| `s` | Select the current folder |
| `~` | Home |
| `h` | Show or hide hidden folders |
| `/` | Search by name (`⏎` moves to the list, `Esc` clears the search) |
| `Esc` | Cancel |

### Overview (`o` / `F4`)
Every session, grouped as waiting for input → working → done/idle.
Each one shows a bar of recent output activity and the last two lines of its terminal, updated live. `⏎` opens that session.

![Overview](docs/overview.svg)

### Activity timeline (`t` / `F3`)
Working, waiting and idle time per session over time. `1` `2` `3` switch between 1, 6 and 24 hours. History is kept for 48 hours.

![Activity timeline](docs/timeline.svg)

### Live feed (`v` / `F5`)
New output lines from every session scroll by full screen, with an activity bar per session underneath.

![Live feed](docs/live.svg)

### Usage dashboard (`u` / `F6`)
Token usage over the last 14 days: per day (colored by model), share per model, top projects (7 days), today by hour, and the sessions working right now.
Tokens are input + output + cache writes. `r` recounts.

**Cost** is an estimate: token counts multiplied by API list prices. Subscription plans are not billed per token, so it will not match an invoice.

- Claude prices live in `hub/prices.py` (Anthropic API list prices as of 2026-11, including cache reads and writes).
- Models without a known price (Codex and others) are left out of the cost and listed on screen as unpriced.
- To add or change prices, create `~/.agent-hub/prices.json`. Values are USD per million tokens; keys are model ID prefixes.

```json
{"gpt-5": {"in": 1.25, "out": 10, "cache_read": 0.125}}
```

## Profiles

A profile is "which CLI to run, in which environment". `claude` and `codex` exist by default.

With zsh installed, the hub reads your shell aliases with `zsh -ic alias` and adds any alias that runs `claude` or `codex` as a profile. For example `alias work='CLAUDE_CONFIG_DIR=~/.claude-work claude'` becomes a `work` profile. The result is stored only in `~/.agent-hub/profiles.json`. Without zsh you get the default profiles, and can add your own under `"custom"` in that file.

## Automation commands

For the admin session or scripts that manage other sessions.

    agent-hub list                       # sessions and their state
    agent-hub tail <session> [lines]     # recent output of a session
    agent-hub send <session> <text>      # type into a session
    agent-hub spawn [--profile P] [--name N] [--cwd D] [-- options]
    agent-hub history [hours]            # text timeline
    agent-hub close <session>
    agent-hub rename <session> <name>
    agent-hub show <session>
    agent-hub admin-profile [profile]    # show or change the profile the admin uses

## How it works

- **State**: Claude reports it through hooks, injected with `--settings`, so your global settings are untouched. Codex state is inferred from screen changes.
- **Tokens**: read from `~/.claude/projects/**/<uuid>.jsonl` and `~/.codex/sessions/**/rollout-*.jsonl`.
- **Plan usage**: Claude's comes from a statusLine hook the hub injects (your own status line still runs); Codex's comes from `rate_limits` in its conversation files.
- **Data**: everything is stored under `~/.agent-hub/` (change it with `AGENT_HUB_HOME`). A dedicated tmux socket, `agenthub`, keeps it apart from your own tmux.
- Conversation logs are only read, and credentials are never read or stored.

## Development

```
PYTHONPATH=. .venv/bin/python -m unittest discover -s tests -t .   # tests
PYTHONPATH=. .venv/bin/python scripts/screenshots.py               # regenerate the README screenshots
```

Tests run against a throwaway data folder and never touch the real `~/.agent-hub`.

Versions are `0.x.y`. While at 0.x, behavior and commands may change without notice. The version lives in `hub/__init__.py`, and each release is tagged `v0.x.y`.

## License

[MIT](LICENSE)
