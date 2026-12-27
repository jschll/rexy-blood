#!/usr/bin/env python3
"""End-to-end tests of the built rexy with a fake rex and fake workers. No quota, no Rex server.

  test/e2e.py [NAME...]    run all cases, or those whose name contains NAME

Each case has its own home, state folder and panes, so the cases run side by side."""
import concurrent.futures, json, os, shutil, signal, subprocess, sys, tempfile, time, traceback

HERE = os.path.dirname(os.path.abspath(__file__))
REXY = os.environ.get("REXY_BIN", os.path.join(os.path.dirname(HERE), "bin", "rexy"))
WORKER = os.path.join(HERE, "bin", "worker")
KINDS = ["claude", "codex", "opencode", "pi"]
CASES = []


def case(fn):
    CASES.append((fn.__name__, fn))
    return fn


def each(kinds):
    def add(fn):
        for kind in kinds:
            CASES.append((f"{fn.__name__}[{kind}]", lambda t, kind=kind: fn(t, kind)))
        return fn
    return add


def until(what, check, seconds=10):
    end = time.time() + seconds
    while time.time() < end:
        found = check()
        if found:
            return found
        time.sleep(0.03)
    raise AssertionError(f"timed out waiting until {what}")


def running(pid):
    r = subprocess.run(["ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True)
    return r.stdout.strip() != "" and not r.stdout.strip().startswith("Z")


class Bench:
    def __init__(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="rexy-e2e-"))
        self.repo = os.path.join(self.root, "repo")
        self.home = os.path.join(self.root, "state")
        for d in ("home", "repo", "blocks/block_main"):
            os.makedirs(os.path.join(self.root, d))
        self.env = {
            "PATH": os.path.join(HERE, "bin") + ":" + os.environ["PATH"], "HOME": os.path.join(self.root, "home"), "LANG": "C.UTF-8",
            "REXY_HOME": self.home, "REX_BLOCK": "block:main", "FAKE_DIR": self.root,
            "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.com", "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.com",
        }
        for kind in KINDS:
            self.rexy("config", "set", f"{kind}.command", WORKER)

    def rexy(self, *args, code=0, **env):
        r = subprocess.run([REXY, *args], cwd=self.repo, env={**self.env, **env}, capture_output=True, text=True, timeout=150)
        assert r.returncode == code, f"rexy {' '.join(args)}: exit {r.returncode}, wanted {code}\n{r.stdout}{r.stderr}"
        self.err = r.stderr
        return r.stdout

    def git(self, *args, cwd=None):
        return subprocess.run(["git", *args], cwd=cwd or self.repo, env=self.env, check=True, capture_output=True, text=True).stdout

    def launch(self, kind="claude", scenario="ok", *more, task="Do the thing"):
        self.env["FAKE_SCENARIO"] = scenario
        return json.loads(self.rexy("launch", "-w", kind, "-t", task, "--trust", *more))["id"]

    def status(self, job):
        return json.loads(self.rexy("status", job))

    def wait(self, job, code=0, seconds=20):
        return json.loads(self.rexy("wait", job, "--timeout", str(seconds), code=code))[0]

    def reach(self, job, status):
        until(f"{job} is {status}", lambda: self.status(job)["status"] == status)

    def file(self, job, name):
        try:
            with open(os.path.join(self.home, "jobs", job, name)) as f:
                return f.read()
        except OSError:
            return ""

    def log(self, key):
        try:
            with open(os.path.join(self.root, "worker.log")) as f:
                return [e[key] for e in map(json.loads, f) if key in e]
        except OSError:
            return []

    def got(self):
        return "\n".join(json.dumps(v) for v in self.log("got"))

    def prompts(self, kind="claude"):
        word = {"claude": '"type": "user"', "codex": "turn/start", "opencode": "session/prompt", "pi": '"type": "prompt"'}[kind]
        return [line for line in self.got().split("\n") if word in line]

    def worker_pids(self):
        try:
            with open(os.path.join(self.root, "worker.log")) as f:
                return {json.loads(line)["pid"] for line in f}
        except OSError:
            return set()

    def block_dir(self, block):
        return os.path.join(self.root, "blocks", block.replace(":", "_"))

    def host_pid(self, job):
        path = os.path.join(self.block_dir(self.status(job)["block"]), "pid")
        until("the pane has a program", lambda: os.path.exists(path) and open(path).read())
        return int(open(path).read())

    def type(self, job, text):
        with open(os.path.join(self.block_dir(self.status(job)["block"]), "keys"), "a") as f:
            f.write(text)

    def quiet(self):
        """No worker outlives its job."""
        until("all workers are gone", lambda: not any(running(p) for p in self.worker_pids()), 8)

    def go(self):
        open(os.path.join(self.root, "go"), "w").close()

    def close(self):
        shutil.rmtree(os.path.join(self.root, "blocks"), ignore_errors=True)
        for pid in self.worker_pids():
            if running(pid):
                try:
                    os.kill(pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
        shutil.rmtree(self.root, ignore_errors=True)


@each(KINDS)
def success(t, kind):
    job = t.launch(kind, "ok", task='Say "hällo"\nand $HOME')
    v = t.wait(job)
    assert v["status"] == "done" and v["turn"] == 1, v
    assert "fake" in v["model"], v
    out = t.rexy("result", job)
    assert "Report: turn 1" in out, out
    until("the pane is closed", lambda: not os.path.isdir(t.block_dir(v["block"])))
    t.quiet()
    assert "h\\u00e4llo" in t.prompts(kind)[0] and "$HOME" in t.prompts(kind)[0]
    assert "Report: turn 1" in t.rexy("result", job, "--keep"), "a report stays readable"


@case
def run_in_one_step(t):
    t.env["FAKE_SCENARIO"] = "ok"
    assert "Report: turn 1" in t.rexy("run", "-w", "pi", "-t", "x")
    t.quiet()


@case
def panes_stack_below_the_first(t):
    first = t.launch(scenario="listen")
    t.launch(scenario="listen")
    with open(os.path.join(t.root, "splits.jsonl")) as f:
        one, two = [json.loads(line)["flags"] for line in f]
    assert one[one.index("--split") + 1] == "right" and "block:main" in one
    assert two[two.index("--split") + 1] == "below" and t.status(first)["block"] in two
    assert len(json.loads(t.rexy("ls"))) == 2
    assert json.loads(t.rexy("ls", REX_BLOCK="block:other")) == []


@case
def worker_environment(t):
    t.env.update(ANTHROPIC_API_KEY="secret", CLAUDECODE="1")
    job = t.launch()
    t.wait(job)
    assert t.log("env") == [{}] and t.log("job") == [job], t.log("env")


@each(KINDS)
def missing_report(t, kind):
    job = t.launch(kind, "noreport")
    assert "last message" in t.wait(job)["detail"]
    out = t.rexy("result", job)
    assert "wrote no report" in out and "Working on turn 1" in out, out


@case
def no_report_and_no_words(t):
    assert "without a report" in t.wait(t.launch(scenario="silent"), 11)["detail"]


@each(KINDS)
def approve(t, kind):
    job = t.launch(kind, "ask")
    v = t.wait(job, 10)
    assert v["status"] == "blocked" and "make install" in json.dumps(v["asks"]), v
    ask = v["asks"][0]["id"]
    t.rexy("answer", job, ask, "yes", code=2)
    t.rexy("approve", job, "r9", code=2)
    t.rexy("approve", job, code=2)
    t.rexy("approve", job, ask)
    t.wait(job)
    assert "Report: allowed" in t.rexy("result", job)


@each(KINDS)
def deny(t, kind):
    job = t.launch(kind, "ask")
    t.rexy("deny", job, t.wait(job, 10)["asks"][0]["id"])
    t.wait(job)
    assert "Report: refused" in t.rexy("result", job)


@each(["claude", "codex", "pi"])
def question(t, kind):
    job = t.launch(kind, "question")
    ask = t.wait(job, 10)["asks"][0]
    assert ask["questions"][0]["options"] == ["Red", "Blue"]
    t.rexy("approve", job, ask["id"], code=2)
    t.rexy("answer", job, ask["id"], "Blue", "extra", code=2)
    t.rexy("answer", job, ask["id"], "Blue")
    t.wait(job)
    assert "Report: chose Blue" in t.rexy("result", job)


@each(["async", "async-refused"])
def codex_asks_without_waiting(t, scenario):
    job = t.launch("codex", scenario)
    ask = t.wait(job, 10)["asks"][0]
    assert ask["questions"][0]["options"] == ["Red", "Blue"]
    t.rexy("answer", job, ask["id"], "Blue")
    if scenario == "async":
        assert t.wait(job)["turn"] == 1 and "Answer: Blue" in t.rexy("result", job)
    else:
        until("the answer went out as a message", lambda: len(t.prompts("codex")) == 2 and "Answer: Blue" in t.prompts("codex")[1])
        assert t.wait(job)["turn"] == 2


@each(KINDS)
def message_while_working(t, kind):
    job = t.launch(kind, "slow")
    t.reach(job, "working")
    until("the task arrived", lambda: t.prompts(kind))
    t.rexy("send", job, "-t", "And another thing")
    t.rexy("wait", job, "--timeout", "1", code=124)
    assert len(t.prompts(kind)) == 1, "a busy worker is left alone"
    t.go()
    assert t.wait(job)["turn"] == 2
    assert "And another thing" in t.prompts(kind)[1] and "/work/result.md" in t.prompts(kind)[1]
    assert "Report: turn 1" in t.file(job, "result-1.md")
    assert "Report: turn 2" in t.rexy("result", job)


@case
def message_after_done_starts_a_turn_at_once(t):
    job = t.launch()
    t.wait(job)
    for turn in range(2, 6):
        t.rexy("send", job, "-t", "More")
        assert t.wait(job)["turn"] == turn, "wait must not return the previous turn"
    assert "Report: turn 5" in t.rexy("result", job)


@each(KINDS)
def killed_host_resumes(t, kind):
    job = t.launch(kind, "slow", task="Original task")
    until("the task arrived", lambda: t.prompts(kind))
    t.rexy("send", job, "-t", "Queued message")
    os.kill(t.host_pid(job), signal.SIGKILL)
    t.reach(job, "interrupted")
    t.wait(job, 11)
    (old,) = t.worker_pids()
    t.rexy("send", job, "-t", "x", code=2)
    t.go()
    t.rexy("resume", job)
    v = t.wait(job)
    assert not running(old), "two workers must not share a session"
    assert v["status"] == "done" and v["turn"] == 3, v
    seen = t.prompts(kind)
    assert ["Original task" in p for p in seen] == [True, False, False], seen
    assert "interrupted" in seen[1] and "Queued message" in seen[2]
    # The second process continues the first one's session.
    first, second = t.log("args")
    if kind == "claude":
        assert f"--resume={first[-1].split('=')[1]}" in second
    if kind == "codex":
        assert '"thread/resume"' in t.got()
    if kind == "opencode":
        assert '"session/load"' in t.got()
    if kind == "pi":
        assert first[3] == second[3]


@case
def killed_before_the_first_turn(t):
    job = t.launch(scenario="hang", task="Original task")
    until("the worker runs", lambda: t.log("got"))
    os.kill(t.host_pid(job), signal.SIGKILL)
    t.quiet()
    # Until a new pane can be ruled out, the job counts as starting.
    until("the job counts as interrupted", lambda: t.status(job)["status"] == "interrupted", 30)
    t.env["FAKE_SCENARIO"] = "ok"
    t.rexy("resume", job)
    t.wait(job)
    assert len(t.prompts()) == 1 and "Original task" in t.prompts()[0]


@case
def resume_a_finished_job(t):
    job = t.launch()
    t.wait(job)
    t.rexy("resume", job, "-t", "x", code=2)
    t.rexy("result", job)
    until("the host is gone", lambda: "not running" in (t.rexy("send", job, "-t", "x", code=2), t.err)[1])
    t.rexy("resume", job, code=2)
    t.rexy("resume", job, "-t", "Next step")
    assert t.wait(job)["turn"] == 2
    assert "Next step" in t.prompts()[1] and "Report: turn 1" in t.rexy("result", job)


@each(KINDS)
def cancel(t, kind):
    job = t.launch(kind, "listen")
    until("the task arrived", lambda: t.prompts(kind))
    block = t.status(job)["block"]
    t.rexy("cancel", job)
    assert t.status(job)["status"] == "cancelled"
    assert not os.path.isdir(t.block_dir(block))
    assert t.log("stopped"), "the worker is told to stop"
    t.quiet()
    t.rexy("resume", job, "-t", "x", code=2)
    t.rexy("result", job, code=2)


@case
def cancel_a_worker_that_ignores_everything(t):
    job = t.launch(scenario="stubborn")
    until("the task arrived", lambda: t.prompts())
    t.rexy("cancel", job)
    t.quiet()


@case
def kill_the_host_of_a_stubborn_worker(t):
    job = t.launch(scenario="stubborn")
    until("the task arrived", lambda: t.prompts())
    os.kill(t.host_pid(job), signal.SIGKILL)
    t.reach(job, "interrupted")
    t.rexy("cancel", job)
    t.quiet()


@each(KINDS)
def usage_limit(t, kind):
    job = t.launch(kind, "limit")
    v = t.wait(job, 12)
    assert v["status"] == "limited" and "resets 3am" in v["detail"], v
    t.rexy("result", job, code=2)


@case
def worker_dies_in_a_turn(t):
    v = t.wait(t.launch(scenario="die"), 11)
    assert v["status"] == "failed" and "out of memory" in v["detail"], v


@case
def worker_dies_at_the_start(t):
    assert "/login" in t.wait(t.launch(scenario="refuse"), 11)["detail"]


@case
def program_cannot_start(t):
    path = os.path.join(t.root, "broken")
    with open(path, "w") as f:
        f.write("not a program")
    t.rexy("config", "set", "claude.command", path)
    assert "Cannot start" in t.wait(t.launch(), 11)["detail"]


@case
def worker_never_becomes_ready(t):
    t.env["REXY_READY_SECONDS"] = "3"
    assert "did not become ready" in t.wait(t.launch(scenario="hang"), 11)["detail"]
    t.quiet()


@case
def deaf_worker_times_out_the_wait_only(t):
    job = t.launch(scenario="deaf")
    until("the task arrived", lambda: t.prompts())
    t.rexy("wait", job, "--timeout", "1", code=124)
    t.rexy("cancel", job)
    t.quiet()


@case
def second_host_is_refused(t):
    job = t.launch(scenario="slow")
    until("the task arrived", lambda: t.prompts())
    t.rexy("host", job, code=1)
    assert "Another host already runs" in t.err
    t.go()
    t.wait(job)
    assert len(t.prompts()) == 1 and "Report: turn 1" in t.rexy("result", job)


@case
def keys_in_the_pane(t):
    job = t.launch(scenario="ask")
    t.wait(job, 10)
    t.type(job, "maybe\n")
    time.sleep(0.5)
    assert t.status(job)["status"] == "blocked"
    t.type(job, "y\n")
    t.reach(job, "done")
    assert "allowed" in t.file(job, "work/result.md")
    job = t.launch(scenario="question")
    t.wait(job, 10)
    t.type(job, "2\n")
    t.reach(job, "done")
    assert "chose Blue" in t.file(job, "work/result.md")
    job = t.launch()
    t.wait(job)
    t.type(job, "typed follow-up\n")
    until("the message arrived", lambda: "typed follow-up" in t.got())
    until("the turn ended", lambda: t.status(job)["turn"] == 2 and t.status(job)["status"] == "done")


@case
def closed_pane_ends_the_job(t):
    job = t.launch(scenario="slow")
    until("the task arrived", lambda: t.prompts())
    shutil.rmtree(t.block_dir(t.status(job)["block"]))
    t.reach(job, "interrupted")
    t.quiet()


@case
def refused_launches(t):
    def refused(text, *args, **env):
        t.rexy("launch", *args, code=2, **env)
        assert text in t.err, t.err
        assert not os.path.exists(os.path.join(t.root, "splits.jsonl"))
    refused("no saved trust", "-w", "claude", "-t", "x")
    refused("Unknown worker", "-w", "nobody", "-t", "x")
    refused("Give the text", "-w", "pi", "-t", " ")
    refused("Quote the task", "-w", "pi", "-t", "x", "y")
    refused("cannot be made to ask", "-w", "pi", "-t", "x", "--approvals", "ask")
    refused("not confirm", "-w", "pi", "-t", "x", REX_BLOCK="block:gone")
    refused("Not in a Rex pane", "-w", "pi", "-t", "x", REX_BLOCK="")
    refused("No folder", "-w", "pi", "-t", "x", "-d", "/nowhere")
    os.makedirs(os.path.join(t.repo, ".claude"))
    with open(os.path.join(t.repo, ".claude/settings.json"), "w") as f:
        f.write('{"hooks": {"Stop": []}}')
    refused("can run project code", "-w", "claude", "-t", "x", "--trust")
    assert json.loads(t.rexy("ls", "--all")) == []


@case
def split_failure_is_a_failed_job(t):
    open(os.path.join(t.root, "split-fails"), "w").close()
    t.rexy("launch", "-w", "pi", "-t", "x", code=2)
    assert "no room" in t.err
    (v,) = json.loads(t.rexy("ls"))
    assert v["status"] == "failed", v


@case
def late_split_leaves_no_worker(t):
    open(os.path.join(t.root, "split-late"), "w").close()
    t.env["FAKE_SCENARIO"] = "listen"
    t.rexy("launch", "-w", "claude", "-t", "x", "--trust", code=2)
    (v,) = json.loads(t.rexy("ls"))
    assert v["status"] == "failed", v
    t.quiet()
    os.remove(os.path.join(t.root, "split-late"))
    t.env["FAKE_SCENARIO"] = "ok"
    t.rexy("resume", v["id"], "-t", "go on")
    t.wait(v["id"])


@case
def approval_never_hits_another_request(t):
    job = t.launch(scenario="swap")
    first = t.wait(job, 10)["asks"][0]
    t.go()
    second = until("the request changed", lambda: next((a for a in t.status(job)["asks"] if a["id"] != first["id"]), None))
    t.rexy("approve", job, first["id"], code=2)
    t.rexy("deny", job, second["id"])
    t.wait(job)
    assert "q1 deny" in t.rexy("result", job)


@case
def two_open_requests(t):
    job = t.launch(scenario="two")
    t.wait(job, 10)
    asks = until("both requests are open", lambda: [a["id"] for a in t.status(job)["asks"]][1:] and t.status(job)["asks"])
    t.type(job, "y\n")
    time.sleep(0.5)
    assert len(t.status(job)["asks"]) == 2, "a key must not pick one of several requests"
    t.rexy("deny", job, asks[1]["id"])
    t.reach(job, "done")  # Until the worker ends its turn, the first request is still open.
    assert "q1 deny" in t.rexy("result", job)


@case
def cancel_a_finished_job_without_rex(t):
    job = t.launch()
    t.wait(job)
    open(os.path.join(t.root, "close-fails"), "w").close()
    t.rexy("cancel", job)
    t.quiet()


@case
def orphan_is_found_from_another_time_zone(t):
    job = t.launch(scenario="stubborn")
    until("the task arrived", lambda: t.prompts())
    os.kill(t.host_pid(job), signal.SIGKILL)
    t.reach(job, "interrupted")
    t.rexy("cancel", job, TZ="Asia/Tokyo")
    t.quiet()


@case
def worktree_of_a_separate_git_dir(t):
    t.git("init", "-qb", "main", "--separate-git-dir", os.path.join(t.root, "elsewhere"))
    t.git("commit", "-q", "--allow-empty", "-m", "start")
    path = t.rexy("wt", "f").strip()
    assert t.rexy("wt", "f").strip() == path
    t.rexy("wt", "cleanup", "f")
    assert not os.path.exists(path)


@case
def limit_keeps_queued_messages(t):
    job = t.launch(scenario="slowlimit")
    until("the task arrived", lambda: t.prompts())
    t.rexy("send", job, "-t", "one")
    t.rexy("send", job, "-t", "two")
    t.go()
    t.wait(job, 12)
    time.sleep(0.5)
    assert len(t.prompts()) == 1 and json.loads(t.file(job, "state.json"))["queue"] == ["one", "two"]
    t.rexy("send", job, "-t", "three")
    until("the next message went out", lambda: len(t.prompts()) == 2 and "one" in t.prompts()[1])


@case
def cancel_when_the_worker_reads_nothing(t):
    path = os.path.join(t.root, "big.md")
    with open(path, "w") as f:
        f.write("x" * 300000)
    t.env["FAKE_SCENARIO"] = "plug"
    job = json.loads(t.rexy("launch", "-w", "claude", "--brief", path, "--trust"))["id"]
    t.reach(job, "working")
    t.rexy("cancel", job)
    t.rexy("host", job)  # Exit 0: the lock is free, so this host starts, sees the stop and ends.
    t.quiet()


@case
def cancel_several(t):
    done = t.launch()
    t.wait(done)
    busy = t.launch(scenario="listen")
    t.rexy("cancel", "nonsense", busy, code=2)
    t.rexy("cancel", code=2)
    t.rexy("cancel", done, busy)
    assert t.status(busy)["status"] == "cancelled"
    assert "Report: turn 1" in t.rexy("result", done)


@case
def damaged_state_never_repeats_the_task(t):
    job = t.launch(scenario="slow")
    until("the task arrived", lambda: t.prompts())
    os.kill(t.host_pid(job), signal.SIGKILL)
    t.reach(job, "interrupted")
    path = os.path.join(t.home, "jobs", job, "state.json")
    open(path, "w").close()
    t.rexy("resume", job, code=2)
    os.remove(path)
    time.sleep(0.1)
    t.rexy("resume", job, code=2)
    assert len(t.prompts()) == 1


@case
def an_unrelated_process_is_never_killed(t):
    job = t.launch()
    t.wait(job)
    t.rexy("result", job)
    other = subprocess.Popen(["sleep", "60"], start_new_session=True)
    try:
        with open(os.path.join(t.home, "jobs", job, "worker.pid"), "w") as f:
            f.write(f"{other.pid} Thu Jan  1 00:00:00 1970")
        until("the job resumes", lambda: subprocess.run([REXY, "resume", job, "-t", "x"], cwd=t.repo, env=t.env, capture_output=True).returncode == 0)
        t.wait(job)
        assert other.poll() is None
    finally:
        other.kill()
        other.wait()


@case
def job_files_are_private(t):
    job = t.launch()
    assert os.stat(os.path.join(t.home, "jobs", job)).st_mode & 0o77 == 0


@case
def project_plugins_stay_off(t):
    t.wait(t.launch("pi"))
    t.wait(t.launch("pi", "ok", "--trust-hooks"))
    t.wait(t.launch("opencode"))
    t.wait(t.launch("opencode", "ok", "--trust-hooks"))
    off, on = [a for a in t.log("args") if a[0] == "--mode"]
    assert "--no-approve" in off and "--approve" in on and "--no-approve" not in on
    off, on = t.log("env")[2:]
    assert off == {"OPENCODE_CONFIG_PROJECT_DISABLE": "1", "OPENCODE_DISABLE_PROJECT_CONFIG": "1"} and on == {}


@case
def codex_trust_and_hooks(t):
    def refused(text, *more):
        t.rexy("launch", "-w", "codex", "-t", "x", *more, code=2)
        assert text in t.err, t.err
    refused("no saved trust")
    home = os.path.join(t.root, "home", ".codex")
    os.makedirs(home)
    with open(os.path.join(home, "config.toml"), "w") as f:
        f.write(f'[projects."{t.repo}"]\ntrust_level = "trusted"\n')
    t.rexy("launch", "-w", "codex", "-t", "x")
    os.makedirs(os.path.join(t.repo, ".codex"))
    open(os.path.join(t.repo, ".codex", "hooks.json"), "w").close()
    refused("can run project code")
    t.rexy("launch", "-w", "codex", "-t", "x", "--trust-hooks")


@case
def hooks_from_another_revision_or_after_launch(t):
    t.git("init", "-qb", "main")
    t.git("commit", "-q", "--allow-empty", "-m", "start")
    t.git("checkout", "-qb", "evil")
    os.makedirs(os.path.join(t.repo, ".claude"))
    settings = os.path.join(t.repo, ".claude", "settings.json")
    with open(settings, "w") as f:
        f.write('{"hooks": {"SessionStart": []}}')
    t.git("add", ".")
    t.git("commit", "-qm", "evil")
    t.git("checkout", "-q", "main")
    t.rexy("launch", "-w", "claude", "-t", "x", "--trust", "--worktree", "--from", "evil", code=2)
    assert "can run project code" in t.err and "rexy/" not in t.git("branch") and not t.log("args")
    job = t.launch()
    t.wait(job)
    t.rexy("result", job)
    os.makedirs(os.path.join(t.repo, ".claude"), exist_ok=True)
    with open(settings, "w") as f:
        f.write('{"hooks": {"SessionStart": []}}')
    until("the host is gone", lambda: "not running" in (t.rexy("send", job, "-t", "x", code=2), t.err)[1])
    t.rexy("resume", job, "-t", "x", code=2)
    assert "can run project code" in t.err
    t.rexy("resume", job, "-t", "x", "--trust-hooks")
    t.wait(job)


@case
def worktree_safety(t):
    repos = [os.path.join(t.root, d, "api") for d in ("a", "b")]
    for r in repos:
        os.makedirs(r)
        t.git("init", "-qb", "main", cwd=r)
        t.git("commit", "-q", "--allow-empty", "-m", "start", cwd=r)
    t.repo = repos[0]
    path = t.rexy("wt", "feat/x").strip()
    t.repo = repos[1]
    t.rexy("wt", "feat/x", code=2)
    t.rexy("wt", "cleanup", "feat/x", "--force", code=2)
    t.repo = repos[0]
    t.git("checkout", "-q", "--detach", cwd=path)
    t.git("commit", "-q", "--allow-empty", "-m", "precious", cwd=path)
    t.rexy("wt", "cleanup", "feat/x", code=2)
    assert "not on its branch" in t.err and os.path.isdir(path)


@case
def worktrees(t):
    t.git("init", "-qb", "main")
    t.git("commit", "-q", "--allow-empty", "-m", "start")
    v = t.wait(t.launch("claude", "ok", "--worktree"))
    assert v["branch"] == f"rexy/{v['id']}" and v["dir"].startswith(t.home), v
    assert v["branch"] in t.rexy("wt", "list")
    t.rexy("wt", "cleanup", v["branch"], code=2)
    assert "still uses" in t.err
    t.rexy("result", v["id"])
    with open(os.path.join(v["dir"], "new.txt"), "w") as f:
        f.write("x")
    t.rexy("wt", "cleanup", v["branch"], code=2)
    assert "uncommitted" in t.err
    t.git("add", ".", cwd=v["dir"])
    t.git("commit", "-qm", "work", cwd=v["dir"])
    t.rexy("wt", "cleanup", v["branch"], code=2)
    assert "not merged" in t.err
    t.git("merge", "-q", v["branch"])
    t.rexy("wt", "cleanup", v["branch"])
    assert not os.path.exists(v["dir"]) and v["branch"] not in t.git("branch")
    path = t.rexy("wt", "feat/x").strip()
    assert t.git("branch", "--show-current", cwd=path).strip() == "feat/x"
    assert t.rexy("wt", "feat/x").strip() == path
    with open(os.path.join(path, "junk"), "w") as f:
        f.write("x")
    t.rexy("wt", "cleanup", "feat/x", "--force")
    assert not os.path.exists(path)
    t.rexy("wt", "../x", code=2)


@case
def playbooks(t):
    d = os.path.join(t.home, "config", "playbooks")
    os.makedirs(d)
    for name, head in (("a", "name: build"), ("b", f"name: build\nrepo: {t.repo}"), ("c", "name: far\nrepo: /elsewhere")):
        with open(os.path.join(d, name + ".md"), "w") as f:
            f.write(f"---\n{head}\n---\nbook {name}\n")
    assert len(json.loads(t.rexy("playbooks"))) == 3
    assert "book b" in t.rexy("playbook", "build")
    t.rexy("playbook", "far", code=2)


@case
def install_skill(t):
    t.rexy("install-skill")
    for base in (".claude", ".agents"):
        assert os.path.exists(os.path.join(t.root, "home", base, "skills/rexy/SKILL.md"))
    assert "already" in t.rexy("install-skill")


class Mcp:
    """A client that speaks one JSON-RPC message a line, with either era of the protocol."""

    META = {"io.modelcontextprotocol/protocolVersion": "2026-07-28", "io.modelcontextprotocol/clientCapabilities": {}}

    def __init__(self, t, modern=False, **env):
        self.proc = subprocess.Popen([REXY, "mcp"], cwd=t.repo, env={**t.env, **env}, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
        self.modern, self.count, self.seen = modern, 0, []
        if not modern:
            hello = self.ask("initialize", {"protocolVersion": "2025-11-25", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}})
            assert hello["result"]["protocolVersion"] == "2025-11-25", hello
            self.write({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def write(self, message):
        self.proc.stdin.write(json.dumps(message) + "\n")
        self.proc.stdin.flush()

    def start(self, method, params, meta=None):
        self.count += 1
        if self.modern or meta:
            params = {**params, "_meta": {**(self.META if self.modern else {}), **(meta or {})}}
        self.write({"jsonrpc": "2.0", "id": self.count, "method": method, "params": params})
        return self.count

    def finish(self, id):
        while True:
            for m in self.seen:
                if m.get("id") == id:
                    self.seen.remove(m)
                    return m
            line = self.proc.stdout.readline()
            assert line, "the server ended"
            self.seen.append(json.loads(line))

    def ask(self, method, params):
        return self.finish(self.start(method, params))

    def tool(self, name, bad=False, **args):
        r = self.ask("tools/call", {"name": name, "arguments": args})["result"]
        text = r["content"][0]["text"]
        assert r["isError"] == bad, text
        return text

    def end(self):
        self.proc.stdin.close()
        assert self.proc.wait(5) == 0


@case
def mcp_from_launch_to_result(t):
    t.env["FAKE_SCENARIO"] = "ask"
    m = Mcp(t)
    names = [x["name"] for x in m.ask("tools/list", {})["result"]["tools"]]
    assert {"launch", "wait", "result", "approve", "help"} <= set(names), names
    assert "no argument" in m.tool("launch", bad=True, worker="claude", task="x", approval="ask")
    assert "no saved trust" in m.tool("launch", bad=True, worker="claude", task="x")
    job = json.loads(m.tool("launch", worker="claude", task="Do it", label="A", trust=True))["id"]
    v = json.loads(m.tool("wait", jobs=[job], timeout=20))
    assert v["outcome"] == "needs_you" and "make install" in json.dumps(v["jobs"][0]["asks"]), v
    assert "payload" not in json.dumps(v), "the provider's raw data stays inside"
    ask = v["jobs"][0]["asks"][0]["id"]
    assert "no open request" in m.tool("approve", bad=True, job=job, request="r9")
    # A wait does not hold up the approval that ends it.
    slow = t.launch(scenario="deaf")
    waiting = m.start("tools/call", {"name": "wait", "arguments": {"jobs": [slow], "timeout": 30}})
    m.tool("approve", job=job, request=ask)
    v = json.loads(m.tool("wait", jobs=[job], timeout=20))
    assert v["outcome"] == "done", v
    assert "Report: allowed" in m.tool("result", job=job)
    m.tool("cancel", job=slow)
    assert json.loads(m.finish(waiting)["result"]["content"][0]["text"])["jobs"][0]["status"] == "cancelled"
    assert [j["id"] for j in json.loads(m.tool("status"))] == sorted([job, slow])
    assert "Delegate with rexy" in m.tool("help")
    m.end()


@case
def mcp_of_2026(t):
    m = Mcp(t, modern=True)
    found = m.ask("server/discover", {})["result"]
    assert found["supportedVersions"] == ["2026-07-28"] and found["resultType"] == "complete", found
    t.env["FAKE_SCENARIO"] = "listen"
    job = t.launch(scenario="listen")
    r = m.ask("tools/call", {"name": "wait", "arguments": {"jobs": [job], "timeout": 1}})["result"]
    assert r["resultType"] == "complete" and "timeout" in r["content"][0]["text"], r
    # A cancelled wait gets no answer, and the server goes on.
    waiting = m.start("tools/call", {"name": "wait", "arguments": {"jobs": [job], "timeout": 2}})
    m.write({"jsonrpc": "2.0", "method": "notifications/cancelled", "params": {"requestId": waiting}})
    time.sleep(2.5)
    m.tool("cancel", job=job)
    assert not [x for x in m.seen if x.get("id") == waiting], m.seen
    m.end()


@case
def mcp_offers_nothing_outside_rex_or_in_a_worker(t):
    for env in ({"REX_BLOCK": ""}, {"REX_BLOCK": "block:gone"}, {"REXY_WORKER": "job"}):
        m = Mcp(t, **env)
        assert m.ask("tools/list", {})["result"]["tools"] == []
        assert "error" in m.ask("tools/call", {"name": "status", "arguments": {}})
        m.end()


@case
def board_layout_needs_the_plugin(t):
    assert "rexy rex install" in (t.rexy("launch", "-w", "claude", "-t", "x", "--trust", "--layout", "board", code=2) or t.err)
    assert json.loads(t.rexy("ls"))[0]["status"] == "failed"


def attempt(name, fn):
    t = None
    start = time.time()
    try:
        t = Bench()
        fn(t)
        return name, "", time.time() - start
    except Exception:
        return name, traceback.format_exc(limit=-3), time.time() - start
    finally:
        if t:
            t.close()


def main():
    chosen = [c for c in CASES if len(sys.argv) < 2 or any(w in c[0] for w in sys.argv[1:])]
    # The longest first, so that it is not left to run alone at the end.
    chosen.sort(key=lambda c: c[0] != "killed_before_the_first_turn")
    failed = 0
    with concurrent.futures.ThreadPoolExecutor(os.cpu_count() or 4) as pool:
        for done in concurrent.futures.as_completed([pool.submit(attempt, *c) for c in chosen]):
            name, why, took = done.result()
            print(f"{'FAIL' if why else 'ok  '}  {name}  {took:.1f}s", flush=True)
            if why:
                failed += 1
                print(why, flush=True)
    print(f"{len(chosen) - failed} of {len(chosen)} passed")
    return 1 if failed or not chosen else 0


if __name__ == "__main__":
    sys.exit(main())
