# rexy

Runs other coding agents in [Rex](https://www.superlogical.com/rex) panes and collects their reports.
A calling agent, or you, starts a worker with one command. The worker is the Claude Code, Codex,
OpenCode or Pi CLI you already have, on its existing sign-in.

This is a small rewrite in [Blood](https://github.com/anomalyco/blood) of the core of
[rexy](https://github.com/jschll/rexy), itself a fork of
[rex-pack](https://github.com/boundsj/rex-pack) by Jesse Bounds. It covers launching, waiting,
approvals, follow-up messages, resuming after a crash, worktrees and playbooks. It has no board, MCP
server, stacked pull requests or fleet updates.

## Install

Needs Blood 0.0.24 to build, and Rex and git to run.

```sh
blood build -o bin/rexy
ln -s "$PWD/bin/rexy" ~/.local/bin/rexy
rexy doctor
rexy install-skill      # links the skill for Claude Code and Codex
```

On a CPU without AVX2, build with `BLOOD_CPU=generic`.

## Use

```sh
rexy run -w codex -t "Find out why the parser test is flaky"
```

`rexy help` lists all commands. [The skill](skills/rexy/SKILL.md) explains them for agents.

A worker's pane shows what it does. Type there to send it a message, `y` or `n` to answer a
permission request, or a number to pick an answer.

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

A message is marked as sent before it goes out. After a crash the worker is therefore asked to
continue, and never gets the same task twice.

Set `REXY_HOME` to keep state and settings elsewhere. Settings and playbooks are in
`~/.config/rexy-blood`.

## Test

```sh
blood check && blood test      # protocols and rules, no processes
test/e2e.py                    # the built binary with a fake rex and fake workers; needs Python 3
```

Neither uses quota.

## License

MIT. Based on rex-pack, copyright Jesse Bounds. See [LICENSE](LICENSE).
