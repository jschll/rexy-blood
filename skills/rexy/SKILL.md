---
name: rexy
description: Delegate a bounded task to another coding agent (Claude Code, Codex, OpenCode or Pi) in its own Rex pane, on that CLI's existing sign-in, and bring its report back into this conversation. Use when the user asks for a worker or subagent from another agent or model, wants tasks run in parallel across agents, starts a request with "rexy", or asks to list or follow a rexy playbook.
---

# Delegate with rexy

`rexy` opens a worker in a Rex pane beside yours, gives it a written task, and returns the report
file it writes. You interpret the request, write the brief and judge the result.

If your own task says you are a worker launched through rexy, do that task yourself and do not
launch further workers.

If you have rexy's MCP tools (`launch`, `wait`, `result` and so on), use them instead of the shell
commands below. The rules are the same, and `wait` gives an `outcome` in place of an exit code.

## Run a task

```sh
rexy run -w codex -l "Audit parser" --brief brief.md    # launch, wait and print the report
```

For parallel work, launch each worker and then wait for all of them:

```sh
rexy launch -w claude -l "API" --brief api.md           # prints the job as JSON, with its id
rexy launch -w codex -l "UI" --brief ui.md
rexy wait JOB1 JOB2 --timeout 540
rexy result JOB1                                        # prints the report and closes the pane
```

Keep `--timeout` below the time limit of your own shell tool and call `wait` again on exit 124. For
`run` use the tool's background mode, or `launch` and `wait`.

| `wait` exit | Meaning | Do |
|---|---|---|
| 0 | all done | `rexy result JOB` for each |
| 10 | a worker needs a decision | see below |
| 11 | failed, interrupted or cancelled | read `detail`; `rexy resume JOB` if it was interrupted. After a restart of Rex, wait a minute first: the job may continue by itself |
| 12 | usage limit | tell the user; offer another worker |
| 124 | still working | wait again |

## The brief

A worker sees only its brief, not this conversation. State the goal, the files or area, what is out
of scope, and how to check the result. rexy adds the working folder, the report path and the rules.
Workers in one folder share it, so give each its own files, or pass `--worktree`. Such a worker
commits on its own branch `rexy/JOB`. You review and merge that branch, then run
`rexy wt cleanup rexy/JOB`.

## Decisions belong to the user

On exit 10 the job's `asks` say what the worker wants. Show it to the user and pass on the answer.
Approve on your own only what the user has already allowed.

```sh
rexy approve JOB REQUEST        # REQUEST is the id in asks, such as r1-1
rexy deny JOB REQUEST
rexy answer JOB REQUEST "Blue"  # one value per question, in order
```

The same applies to refused launches:

- *no saved trust*: use `--trust` only for the user's own project.
- *can run project code*: read the named file first. Use `--trust-hooks` only if the user agrees.

Claude and Codex workers review risky actions with their own automatic mode. `--approvals ask` asks
the user instead. OpenCode follows its own permission rules and Pi never asks. Both refuse `ask`.

## Follow up, stop, continue

- `rexy send JOB -t "..."` adds a message. A busy worker gets it after its current turn.
- `rexy result JOB --keep` leaves the worker open for more messages.
- `rexy resume JOB` continues a job whose pane or host stopped. After `result` closed a finished job,
  `rexy resume JOB -t "..."` reopens the same session.
- `rexy cancel JOB` ends it for good.
- `rexy ls` lists the jobs this pane started, `rexy ls --all` every job.

With `--layout board` a worker starts out of sight and the user follows it on the board (`rexy board`).
Use it when the user asks for it or for four or more workers. `rexy show JOB` and `rexy hide JOB` move
a worker's terminal. If rexy says that Rex does not know the board, tell the user about
`rexy rex install`. It changes their Rex config, so do not run it yourself without a yes.

Cancel or collect every job you started before you finish.

## Workers and models

`rexy workers --check` shows which CLIs are signed in. Pass `-m MODEL` or `-e EFFORT` only when the
user or a playbook names one. Save a default only on request: `rexy config set claude.model MODEL`. A
second setup of the same CLI is a named worker: `rexy config set opus.use claude`, then
`rexy config set opus.model MODEL`, then `-w opus`.

## Playbooks

A playbook is the user's saved way to delegate. Run `rexy playbooks` before you delegate and look only
at entries with `here: true`. If the user names one, follow it. Otherwise follow `default` if it
exists. Read it with `rexy playbook NAME`. The current request wins over the playbook.

## Reports

A worker's report is a claim, not proof. Check what matters before you pass it on, and say which
worker and model it came from. If rexy says the worker wrote no report, you see its last message
instead. Say so.
