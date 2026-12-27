#!/usr/bin/env python3
"""Tests against a real Rex server: the board, hidden workers, status and restarts.

  test/native.py [NAME...]    needs `rex` 1.1; uses fake workers, no quota

Each case starts its own server with its own socket, home and config, and stops it afterwards. The
Rex you work in is never contacted."""
import concurrent.futures, json, os, shutil, signal, subprocess, sys, tempfile, time, traceback

HERE = os.path.dirname(os.path.abspath(__file__))
TOP = os.path.dirname(HERE)
REXY = os.environ.get("REXY_BIN", os.path.join(TOP, "bin", "rexy"))
BOARD = "dev.rexy.board"
CASES = []


def case(fn):
    CASES.append(fn)
    return fn


# A restored terminal runs the account's login shell first. Its startup files can take their time, for
# example while pyenv waits up to a minute for its lock.
RESTART = 75


def until(what, check, seconds=15):
    end = time.time() + seconds
    while time.time() < end:
        found = check()
        if found:
            return found
        time.sleep(0.1)
    raise AssertionError(f"timed out waiting until {what}")


class Rex:
    def __init__(self):
        # Short, because a socket's path may have about 100 bytes.
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="rexy-n-", dir="/tmp"))
        self.home = os.path.join(self.root, "h")
        self.repo = os.path.join(self.root, "repo")
        for d in ("h/.config/rex", "repo", "app/bin", "w"):
            os.makedirs(os.path.join(self.root, d))
        with open(os.path.join(self.home, ".config/rex/init.lua"), "w") as f:
            f.write("-- mine\n")
        self.bin = os.path.join(self.root, "app/bin/rexy")
        shutil.copy2(REXY, self.bin)
        os.symlink(os.path.join(TOP, "rex"), os.path.join(self.root, "app/rex"))
        self.server = f"unix://{self.root}/s"
        self.env = {
            "PATH": os.environ["PATH"], "HOME": self.home, "LANG": "C.UTF-8", "SHELL": "/bin/sh", "TERM": "xterm-256color",
            "REX_SERVER": self.server, "FAKE_DIR": self.root,
        }
        self.start()
        self.main = json.loads(self.rex("new", "t", "--cwd", self.repo, "--json"))["initial_windows"][0]["block_ids"][0]
        self.env["REX_BLOCK"] = self.main

    def wrap(self, path):
        """Stands in for rexy where Rex starts it without this test's home and server."""
        with open(path, "w") as f:
            f.write(f'#!/bin/sh\nHOME="{self.home}" REX_SERVER="{self.server}" exec "{self.bin}" "$@"\n')
        os.chmod(path, 0o755)

    def start(self):
        env = {k: v for k, v in self.env.items() if k not in ("REX_SERVER", "REX_BLOCK")}
        self.log = open(os.path.join(self.root, "server.log"), "ab")
        self.proc = subprocess.Popen(["rex", "server", "run", "--listen", self.server, "--state-dir", os.path.join(self.root, "st")],
                                     env=env, stdout=self.log, stderr=self.log, stdin=subprocess.DEVNULL, start_new_session=True)
        until("the server answers", lambda: subprocess.run(["rex", "--autostart=false", "server", "status"], env=self.env, capture_output=True).returncode == 0)

    def stop(self):
        self.proc.terminate()
        self.proc.wait(20)

    def run(self, argv, code=0):
        r = subprocess.run(argv, cwd=self.repo, env=self.env, capture_output=True, text=True, timeout=60)
        assert code is None or r.returncode == code, f"{argv}: exit {r.returncode}\n{r.stdout}{r.stderr}"
        self.err = r.stderr
        return r.stdout

    def rex(self, *args, **kw):
        return self.run(["rex", "--autostart=false", *args], **kw)

    def rexy(self, *args, **kw):
        return self.run([self.bin, *args], **kw)

    def worker(self, name, scenario):
        """A worker with a behaviour of its own; Rex does not pass on this test's environment."""
        path = os.path.join(self.root, "w", name)
        with open(path, "w") as f:
            f.write(f'#!/bin/sh\nFAKE_DIR="{self.root}" FAKE_SCENARIO={scenario} exec "{sys.executable}" "{HERE}/bin/worker" "$@"\n')
        os.chmod(path, 0o755)
        self.rexy("config", "set", f"{name}.use", "claude")
        self.rexy("config", "set", f"{name}.command", path)

    def launch(self, name, scenario, *more):
        self.worker(name, scenario)
        return json.loads(self.rexy("launch", "-w", name, "-l", f"Label {name}", "-t", "Do it", "--trust", *more))["id"]

    def status(self, job):
        return json.loads(self.rexy("status", job))

    def reach(self, job, status, seconds=30):
        return until(f"{job} is {status}", lambda: (lambda v: v if v["status"] == status else None)(self.status(job)), seconds)

    def blocks(self):
        return json.loads(self.rex("api", "call", "-s", "t", "session.list_blocks"))["blocks"]

    def board(self):
        found = [b for b in self.blocks() if b["flavor"] == BOARD]
        return found[0]["block_id"] if found else None

    def screen(self):
        # No app is connected here, so nothing else gives the block a size.
        self.rex("block", "call", "-s", "t", "-b", self.board(), "resize", '{"columns":80,"rows":24}')
        return self.rex("capture", "-s", "t", "-b", self.board())

    def key(self, *keys):
        self.rex("send-key", "-s", "t", "-b", self.board(), *keys)

    def sees(self, text):
        try:
            until("", lambda: text in self.screen(), 8)
        except AssertionError:
            raise AssertionError(f"the board does not show {text!r}:\n{self.screen()}\n" + self.rex("block", "call", "-s", "t", "-b", self.board(), "jobs")) from None

    def got(self):
        try:
            with open(os.path.join(self.root, "worker.log")) as f:
                return f.read()
        except OSError:
            return ""

    def close(self):
        if self.proc.poll() is None:
            self.stop()
        self.log.close()
        for line in self.got().splitlines():
            try:
                os.kill(json.loads(line)["pid"], signal.SIGKILL)
            except OSError:
                pass
        shutil.rmtree(self.root, ignore_errors=True)


@case
def install_and_uninstall(t):
    path = os.path.join(t.home, ".config/rex/init.lua")
    assert BOARD not in t.rex("block", "types")
    t.rexy("board", code=2)
    assert "rexy rex install" in t.err, t.err
    t.rexy("rex", "install")
    t.rexy("rex", "install")
    text = open(path).read()
    assert text.startswith("-- mine\n") and text.count(">>> rexy >>>") == 1, text
    until("the board type is there", lambda: BOARD in t.rex("block", "types"))
    assert "rexy_workers" in t.rex("actions") and "rexy_board" in t.rex("actions")
    assert "resume" in t.rex("config", "check", path)
    t.rexy("rex", "uninstall")
    assert open(path).read() == "-- mine\n"
    assert not os.path.lexists(os.path.join(t.home, ".config/rex/rexy"))


@case
def the_users_config_is_never_lost(t):
    path = os.path.join(t.home, ".config/rex/init.lua")
    link = os.path.join(t.home, ".config/rex/rexy")
    latin = "-- f\xfcr mich\n".encode("latin-1")
    with open(path, "wb") as f:
        f.write(latin)
    for what in ("install", "uninstall"):
        t.rexy("rex", what, code=2)
        assert open(path, "rb").read() == latin and "stays as it is" in t.err
    with open(path, "w") as f:
        f.write("-- mine\n")
    t.rexy("rex", "install")
    assert open(path + ".before-rexy").read() == "-- mine\n"
    # A failed check leaves both the file and the link.
    both = open(path).read()
    env, t.env = t.env, {**t.env, "PATH": "/nowhere"}
    t.rexy("rex", "uninstall", code=2)
    t.env = env
    assert open(path).read() == both and os.path.islink(link)
    # Without rexy's folder the user's own lines after it still count.
    with open(path, "a") as f:
        f.write('rex.action({ name = "mine", title = "Mine", run = function() end })\n')
    os.unlink(link)
    t.rex("config", "reload")
    assert "mine" in t.rex("actions")


def ready(t):
    t.rexy("rex", "install")
    until("the board type is there", lambda: BOARD in t.rex("block", "types"))
    t.rexy("config", "set", "layout", "board")


@case
def workers_out_of_sight_share_one_board(t):
    ready(t)
    a = t.launch("one", "listen")
    b = t.launch("two", "ok")
    t.reach(b, "done")
    kinds = {x["block_id"]: x for x in t.blocks()}
    assert sum(x["flavor"] == BOARD for x in kinds.values()) == 1, kinds
    assert kinds[t.status(a)["block"]]["placement"] == "detached", kinds
    t.sees("Label one")
    t.sees("done")
    assert "Report: turn 1" in t.rexy("result", b)
    t.rexy("show", a)
    assert {x["block_id"]: x for x in t.blocks()}[t.status(a)["block"]]["placement"] != "detached"
    t.rexy("hide", a)
    assert {x["block_id"]: x for x in t.blocks()}[t.status(a)["block"]]["placement"] == "detached"
    t.rexy("cancel", a)
    assert t.status(a)["status"] == "cancelled"


@case
def decide_on_the_board(t):
    ready(t)
    job = t.launch("asks", "ask")
    t.reach(job, "blocked")
    t.sees("needs you")
    # Rex's own notifications go by this report, also while the terminal is out of sight.
    said = json.loads(t.rex("api", "call", "-s", "t", "block.method", json.dumps({"block_id": t.status(job)["block"], "method": "program_status"})))["records"][0]
    assert said["state"] == "blocked" and said["kind"] == "permission" and "Label asks" in said["msg"], said
    t.key("y")
    time.sleep(1.5)
    assert t.status(job)["status"] == "blocked", "a key in the list decides nothing"
    t.key("enter")
    t.sees("make install")
    t.sees("allow once")
    time.sleep(0.8)
    t.key("y")
    t.reach(job, "done")
    # Back in the list, the board goes on following the workers.
    t.key("escape")
    t.sees("choose")
    t.launch("late", "ok")
    t.sees("Label late")
    assert "rex.exec" not in t.screen(), t.screen()
    assert "Report: allowed" in t.rexy("result", job)


@case
def a_long_request_must_be_read_to_its_end(t):
    ready(t)
    job = t.launch("asks", "longask")
    t.reach(job, "blocked")
    t.sees("needs you")
    t.key("enter")
    t.sees("read on")
    time.sleep(0.8)
    t.key("y")
    t.sees("Scroll down to the end")
    assert t.status(job)["status"] == "blocked"
    for _ in range(5):
        t.key("pagedown")
    t.sees("last step")
    t.key("n")
    t.reach(job, "done")
    assert "Report: refused" in t.rexy("result", job)

@case
def palette_commands(t):
    ready(t)
    config = os.path.join(t.home, ".config/rex/init.lua")
    text = open(config).read()
    with open(config, "w") as f:
        f.write(text.replace(f'setup("{t.bin}")', f'setup("{t.root}/w/rexy")'))
    t.wrap(os.path.join(t.root, "w/rexy"))
    t.rex("config", "reload")
    job = t.launch("one", "listen")
    t.rex("block", "close", "-s", "t", t.board())
    t.rex("do", "rexy_board", "-s", "t", "-b", t.main)
    assert t.board()
    # Without an app there is nobody to ask. The command must get that far and end quietly.
    t.rex("do", "rexy_workers", "-s", "t", "-b", t.main)  # With no app there is nobody to ask.
    t.sees("Label one")
    t.rexy("cancel", job)


def palette(t, *answers):
    path = os.path.join(t.root, "palette.json")
    with open(path, "w") as f:
        json.dump({"palette": f"{TOP}/rex/palette.lua", "bin": t.bin, "block": t.main, "answers": answers}, f)
    t.env["PALETTE_TEST"] = path
    return json.loads(t.rex("do", f"{HERE}/palette.lua", "-s", "t"))["offered"]


@case
def decide_in_the_palette(t):
    ready(t)
    long = t.launch("long", "longask")
    t.reach(long, "blocked")
    offered = palette(t, long, None)[1]["items"]
    assert not any(i.startswith(("approve", "deny")) for i in offered) and "whole request" in offered[0], offered
    palette(t, long, "cancel", "no")
    assert t.status(long)["status"] == "blocked"
    palette(t, long, "cancel", "yes")
    t.reach(long, "cancelled")
    yes = t.launch("yes", "ask")
    t.reach(yes, "blocked")
    palette(t, yes, "row0")
    assert t.status(yes)["status"] == "blocked"
    offered = palette(t, yes, "approve")[1]["items"]
    assert "make install" in json.dumps(offered[:3]) and any(i.startswith("approve") for i in offered), offered
    t.reach(yes, "done")
    assert "Report: allowed" in t.rexy("result", yes, "--keep")
    q = t.launch("quiz", "question")
    t.reach(q, "blocked")
    palette(t, q, "first")
    t.reach(q, "done")
    assert "chose" in t.rexy("result", q)


@case
def write_on_the_board(t):
    ready(t)
    job = t.launch("quiz", "question")
    v = t.reach(job, "blocked")
    options = v["asks"][0]["questions"][0]["options"]
    t.sees("needs you")
    t.key("enter")
    t.sees("answer")
    time.sleep(0.8)
    t.key("r")
    time.sleep(0.5)
    t.key("2", "enter")
    t.reach(job, "done")
    assert f"chose {options[1]}" in t.rexy("result", job, "--keep")
    t.key("m")
    time.sleep(0.5)
    t.key("h", "i", "enter")
    until("the message arrived", lambda: '"content": "hi' in t.got() or '"hi"' in t.got())
    other = t.reach(job, "blocked")
    assert other["turn"] == 2, other
    t.key("x")
    time.sleep(0.5)
    t.key("n", "o", "enter")
    time.sleep(1)
    assert t.status(job)["status"] == "blocked"
    t.key("x")
    time.sleep(0.5)
    t.key(*"cancel", "enter")
    t.reach(job, "cancelled")


@case
def status_and_restart(t):
    ready(t)
    job = t.launch("slow", "slow")
    t.reach(job, "working")
    block = t.status(job)["block"]
    until("the worker has its task", lambda: "Do it" in t.got())
    record = t.rex("api", "call", "-s", "t", "block.method", json.dumps({"block_id": block, "method": "program_status"}))
    assert '"working"' in record and "rexy" in record, record
    resume = t.rex("api", "call", "-s", "t", "block.method", json.dumps({"block_id": block, "method": "program_resume_records"}))
    assert job in resume, resume
    t.stop()
    # A restored terminal starts from the account's real home. Only this test needs another one.
    program, t.bin = t.bin, t.bin + "-real"
    os.rename(program, t.bin)
    t.wrap(program)
    open(os.path.join(t.root, "go"), "w").close()
    t.start()
    v = t.reach(job, "done", RESTART)
    assert v["block"] == block and v["turn"] == 2, v
    assert "interrupted" in t.got(), "the worker continues instead of starting over"
    t.sees("Label slow")


@case
def restart_with_an_open_request(t):
    ready(t)
    job = t.launch("asks", "ask")
    old = t.reach(job, "blocked")["asks"][0]["id"]
    inbox = os.path.join(t.home, ".local/state/rexy-blood/jobs", job, "inbox")
    t.stop()
    with open(os.path.join(inbox, "1-lost.json"), "w") as f:
        json.dump({"op": "send", "ask": "", "text": "never confirmed", "values": []}, f)
    program, t.bin = t.bin, t.bin + "-real"
    os.rename(program, t.bin)
    t.wrap(program)
    t.start()
    # Until the new host is up, the old state is still there.
    new = until("the request has a new ID", lambda: next((a["id"] for a in t.status(job)["asks"] if a["id"] != old), None), RESTART)
    t.rexy("approve", job, old, code=None)
    assert "no open request" in t.err and t.status(job)["status"] == "blocked", t.err
    t.rexy("approve", job, new)
    t.reach(job, "done")
    time.sleep(1)
    assert t.status(job)["status"] == "done" and "never confirmed" not in t.got()


def one(fn):
    t = None
    start = time.time()
    try:
        t = Rex()
        fn(t)
        return fn.__name__, time.time() - start, ""
    except Exception:
        tail = ""
        if t:
            t.log.flush()
            lines = open(os.path.join(t.root, "server.log"), errors="replace").read().splitlines()
            tail = "\n".join(l[:400] for l in lines if "WARN" in l or "ERROR" in l)[-3000:]
        return fn.__name__, time.time() - start, traceback.format_exc() + tail
    finally:
        if t:
            t.close()


def main():
    names = sys.argv[1:]
    picked = [c for c in CASES if not names or any(n in c.__name__ for n in names)]
    with concurrent.futures.ThreadPoolExecutor(4) as pool:
        bad = 0
        for name, seconds, why in pool.map(one, picked):
            print(f"{'FAIL' if why else 'ok  '}  {name}  {seconds:.1f}s\n{why}", end="" if not why else "\n", flush=True)
            bad += bool(why)
    print(f"{len(picked) - bad} of {len(picked)} passed")
    sys.exit(bool(bad))


main()
