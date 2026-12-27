# rexy

Runs other coding agents in [Rex](https://www.superlogical.com/rex) panes and collects their reports.
A calling agent, or you, starts a worker with one command. The worker is the Claude Code, Codex,
OpenCode or Pi CLI you already have, on its existing sign-in.

This is a small rewrite in [Blood](https://github.com/anomalyco/blood) of the core of
[rexy](https://github.com/jschll/rexy), itself a fork of
[rex-pack](https://github.com/boundsj/rex-pack) by Jesse Bounds. It covers launching, waiting,
approvals, follow-up messages, resuming after a crash, worktrees, playbooks, a board and an MCP
server. It has no stacked pull requests or fleet updates.

## Install

Needs Blood 0.0.24 to build, and Rex and git to run.

```sh
blood build -o bin/rexy
ln -s "$PWD/bin/rexy" ~/.local/bin/rexy
rexy doctor
rexy install-skill      # links the skill for Claude Code and Codex
```

On a CPU without AVX2, build with `BLOOD_CPU=generic`.

Two parts are optional:

```sh
rexy rex install                      # the board, two palette commands and the resume rule, for Rex
claude mcp add rexy -- rexy mcp       # rexy's commands as MCP tools
codex mcp add rexy -- rexy mcp
```

`rexy rex install` adds a few marked lines to Rex's `init.lua` and links this folder's `rex/` beside
it. The file as it was is kept as `init.lua.before-rexy`, and
put back if Rex rejects the result. `rexy rex uninstall` removes both. The board
needs Rex 1.1 and its experimental Lua blocks.

Codex passes only some variables to MCP servers. Add `env_vars = ["REX_BLOCK", "REX_SERVER", "REXY_WORKER"]` under
`[mcp_servers.rexy]` in its `config.toml`, or the server offers no tools.

## Use

```sh
rexy run -w codex -t "Find out why the parser test is flaky"
```

`rexy help` lists all commands. [The skill](skills/rexy/SKILL.md) explains them for agents.

A worker's pane shows what it does. Type there to send it a message, `y` or `n` to answer a
permission request, or a number to pick an answer.

### Board

With many workers, keep their panes out of sight and watch one board:

```sh
rexy config set layout board          # or --layout board for one launch
rexy board                            # opens it by hand; shows all jobs of this pane, in either layout
```

Workers that need you come first. Enter opens one: read its request, then `y`, `n` or `r` to decide,
`m` to send a message, `t` to bring its terminal into view or put it away, `x` to end it. A request
can be allowed only after its last line was on the screen.

"rexy: Workers…" in Rex's command palette lists the workers of all panes, on any connected Rex app.
Short requests can be decided there. Longer ones have to be read on the board or in the terminal.

## Safety

- Claude and Codex only start in a folder that their own CLI was told to trust, unless you pass
  `--trust`, and never with project hooks unless you pass `--trust-hooks`.
- OpenCode and Pi start in any folder. Their project plugins stay off without `--trust-hooks`.
- Claude only runs on a plan sign-in. API keys are removed from its environment.
- Codex must confirm its workspace sandbox before it gets the task.
- Claude and Codex review risky actions automatically, or ask you with `--approvals ask`. OpenCode
  follows its own permission rules. Pi acts with your full permissions.

## How it works

Each job is a folder in `~/.local/state/rexy-blood/jobs`. The pane runs `rexy host JOB`, one process
that speaks the CLI's own protocol. The command line and the host share no memory or socket:

| File | Written by | Purpose |
|---|---|---|
| `job.json`, `task.md` | command | what was asked for |
| `state.json` | host, or the command while no host lives | status, session, open requests, queued messages |
| `inbox/`, `done/` | command, host | orders and replies |
| `host.lock` | host | held while the host lives |
| `worker.pid` | host | lets the next host end a worker that a killed one left |
| `work/result.md` | worker | the report |
| `transcript.txt`, `provider.log` | host | what the pane showed, and the CLI's error output |

rexy leaves to Rex what Rex can do:

| Rex feature | Used for |
|---|---|
| detached blocks | workers out of sight, which still are normal terminals |
| Lua block type (`rex/init.lua`) | the board; it runs `rexy` commands and decides nothing itself |
| program status, OSC 7501 | state and open question in tabs, activity view and notifications |
| program resume, OSC 7577 | a job that was running continues after Rex restarts |
| palette actions (`rex/palette.lua`) | seeing workers and deciding from another device |

Program resume needs the rule that `rexy rex install` adds, and does not cover jobs under a
`REXY_HOME` of their own.

The MCP server speaks the protocol versions up to 2025-11-25 and 2026-07-28 over stdio. It offers no
tools outside a Rex pane or inside a worker, so a worker cannot start more workers through it.

A message is marked as sent before it goes out. After a crash the worker is therefore asked to
continue, and never gets the same task twice.

Set `REXY_HOME` to keep state and settings elsewhere. Settings and playbooks are in
`~/.config/rexy-blood`.

## Test

```sh
blood check && blood test      # protocols and rules, no processes
test/e2e.py                    # the built binary with a fake rex and fake workers; needs Python 3
test/native.py                 # board, palette and restarts on Rex servers of their own; needs Rex 1.1
```

None of them uses quota or touches the Rex you work in.

## License

MIT. Based on rex-pack, copyright Jesse Bounds. See [LICENSE](LICENSE).
