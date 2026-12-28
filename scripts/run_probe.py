#!/usr/bin/env python3
"""Run a blinded, interleaved routing probe through the Codex CLI.

usage: run_probe.py CONFIG.json OUT_DIR [--dry-run]

CONFIG.json
  {"prompt": "problem/prompt.txt", "n": 6, "parallel": 4, "timeout_s": 5400,
   "arms": [
     {"label": "suspect",   "role": "suspect", "model": "big",   "effort": "high", "provider": "myproxy"},
     {"label": "big-ref",   "role": "big",     "model": "big",   "effort": "high", "provider": "openai"},
     {"label": "small-ref", "role": "small",   "model": "small", "effort": "high", "provider": "myproxy"}]}
  An arm may set its own "n", and "config": {"key": "value"} for further `codex -c` options;
  a value that starts with ~/ is expanded.

OUT_DIR/runs/<random id>/ gets final.md, run.json and live.md (reasoning summaries as they
arrive, for `tail -f`). OUT_DIR/KEY.json maps ids to arms: do not open it before grading.
The trace log is parsed in memory and never written, because it can contain credentials.
"""
import argparse
import concurrent.futures as cf
import json
import os
import random
import re
import secrets
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

START = re.compile(r'\{"type":"(?:response\.|error")')
DECODER = json.JSONDecoder()
TOOL_ITEMS = {"command_execution", "mcp_tool_call", "web_search", "file_change", "collab_tool_call"}
PROCS, LOCK = set(), threading.Lock()
STOP = threading.Event()


def same_model(requested, served):
    """Exact name, or a dated snapshot of it."""
    return bool(served) and re.fullmatch(re.escape(requested) + r"(-\d{4}-\d\d-\d\d)?", served) is not None


class Telemetry:
    """Turns server events into one record per generation attempt."""

    def __init__(self, live, t0):
        self.live, self.t0 = live, t0
        self.attempts, self.errors, self.seen = [], [], set()
        self.last, self.longest_gap = None, 0.0

    def feed(self, line, now):
        for m in START.finditer(line):
            try:
                event, _ = DECODER.raw_decode(line, m.start())
            except ValueError:
                continue
            self.event(event, now)

    def event(self, e, now):
        kind, resp = e["type"], e.get("response") or {}
        # Several log layers can print the same frame.
        ident = (len(self.attempts) if kind != "response.created" else resp.get("id"), kind,
                 e.get("sequence_number"), e.get("item_id"), e.get("summary_index"), resp.get("id"))
        if ident in self.seen:
            return
        self.seen.add(ident)
        t = now - self.t0
        if self.last is not None:
            self.longest_gap = max(self.longest_gap, t - self.last)
        self.last = t
        if kind == "response.created":
            self.attempts.append(dict(served=resp.get("model"), created_s=round(t, 2), completed_s=None,
                                      first_summary_s=None, first_text_s=None, status="cut", usage=None))
            self.write(f"\n\n--- attempt {len(self.attempts)} at {t:.0f}s ---\n")
            return
        if kind in ("error", "response.failed"):
            err = e.get("error") or resp.get("error") or e
            self.errors.append(dict(at_s=round(t, 1), code=str(err.get("code"))[:80]))
            if self.attempts and self.attempts[-1]["status"] == "cut":
                self.attempts[-1]["status"] = "failed"
            return
        if not self.attempts:
            return
        a = self.attempts[-1]
        if kind == "response.reasoning_summary_text.delta":
            a["first_summary_s"] = a["first_summary_s"] or round(t, 2)
            self.write(e.get("delta", "") + "\n")
        elif kind == "response.output_text.delta":
            a["first_text_s"] = a["first_text_s"] or round(t, 2)
        elif kind in ("response.completed", "response.incomplete"):
            u = resp.get("usage") or {}
            a.update(completed_s=round(t, 2), status=kind.split(".")[1], served=resp.get("model") or a["served"],
                     usage=dict(input=u.get("input_tokens"), output=u.get("output_tokens"),
                                reasoning=(u.get("output_tokens_details") or {}).get("reasoning_tokens")))

    def write(self, text):
        self.live.write(text)
        self.live.flush()


def kill(proc):
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass


def command(codex, arm, final):
    opts = {"model_reasoning_effort": arm["effort"], "web_search": "disabled", "approvals_reviewer": "user",
            "model_reasoning_summary": "detailed", **arm.get("config", {})}
    if arm.get("provider"):
        opts["model_provider"] = arm["provider"]
    cmd = [codex, "exec", "--ephemeral", "--skip-git-repo-check", "-s", "read-only", "--json", "--color", "never",
           "-m", arm["model"], "-o", str(final)]
    for k, v in opts.items():
        if isinstance(v, str) and v.startswith("~/"):
            v = os.path.expanduser(v)
        cmd += ["-c", f"{k}={json.dumps(v)}"]
    return cmd + ["-"]


def run_one(codex, arm, rid, prompt, out, timeout):
    if STOP.is_set():
        return rid, "not started"
    d = out / "runs" / rid
    d.mkdir(parents=True)
    tools, timed_out = 0, threading.Event()
    env = {k: v for k, v in os.environ.items() if k != "RUST_LOG_STYLE"}
    env["RUST_LOG"] = "trace"
    with tempfile.TemporaryDirectory(prefix="probe-") as cwd, open(d / "live.md", "w") as live:
        t0 = time.monotonic()
        started = time.time()
        proc = subprocess.Popen(command(codex, arm, d / "final.md"), cwd=cwd, env=env, stdin=subprocess.PIPE,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True)
        with LOCK:
            PROCS.add(proc)
        tel = Telemetry(live, t0)

        def read_trace():
            for raw in proc.stderr:
                tel.feed(raw.decode("utf-8", "replace"), time.monotonic())

        def expire():
            timed_out.set()
            kill(proc)

        reader = threading.Thread(target=read_trace, daemon=True)
        timer = threading.Timer(timeout, expire)
        reader.start()
        timer.start()
        try:
            proc.stdin.write(prompt.encode())
            proc.stdin.close()
        except BrokenPipeError:
            pass
        for raw in proc.stdout:
            try:
                event = json.loads(raw)
            except ValueError:
                continue
            tools += event.get("type") == "item.completed" and (event.get("item") or {}).get("type") in TOOL_ITEMS
        rc = proc.wait()
        timer.cancel()
        reader.join(10)
        wall = time.monotonic() - t0
        with LOCK:
            PROCS.discard(proc)
    final = d / "final.md"
    done = [a for a in tel.attempts if a["status"] == "completed"]
    gen = sum(a["completed_s"] - a["created_s"] for a in done)
    out_tokens = sum(a["usage"]["output"] or 0 for a in done)
    status = ("interrupted" if STOP.is_set() else "timeout" if timed_out.is_set() else "error" if rc else
              "tool_use" if tools else "ok" if final.exists() and final.stat().st_size else "no_answer")
    rec = dict(status=status, rc=rc, started_at=round(started), wall_s=round(wall, 1), tool_calls=int(tools),
               attempts=tel.attempts, errors=tel.errors, longest_silence_s=round(tel.longest_gap, 1),
               retried=any(x["status"] != "completed" for x in tel.attempts[:-1]), generation_s=round(gen, 1) if done else None,
               output_tokens=out_tokens if done else None,
               reasoning_tokens=sum(a["usage"]["reasoning"] or 0 for a in done) if done else None,
               tokens_per_s=round(out_tokens / gen, 2) if done and gen > 0 else None,
               served_ok=all(same_model(arm["model"], a["served"]) for a in tel.attempts) if tel.attempts else None)
    (d / "run.json").write_text(json.dumps(rec, indent=1) + "\n")
    return rid, status


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("config")
    ap.add_argument("out")
    ap.add_argument("--dry-run", action="store_true", help="print the plan and exit")
    ap.add_argument("--codex", default=os.environ.get("CODEX_BIN") or shutil.which("codex"))
    a = ap.parse_args()
    cfg = json.loads(Path(a.config).read_text())
    arms, labels = cfg["arms"], [x["label"] for x in cfg["arms"]]
    if len(set(labels)) != len(labels):
        sys.exit("arm labels must be unique")
    counts = {x["label"]: x.get("n", cfg.get("n", 1)) for x in arms}
    prompt = (Path(a.config).parent / cfg["prompt"]).read_text()
    for x in arms:
        print(f"{x['label']:14} {x.get('role', '-'):8} {x.get('provider', 'default')}/{x['model']} "
              f"effort={x['effort']} runs={counts[x['label']]}")
    print(f"total runs: {sum(counts.values())}, {cfg.get('parallel', 4)} at a time")
    if a.dry_run:
        return
    if not a.codex:
        sys.exit("codex not found; pass --codex or set CODEX_BIN")
    out = Path(a.out).resolve()
    if (out / "KEY.json").exists():
        sys.exit(f"{out} already holds a probe; use a new directory")
    out.mkdir(parents=True, exist_ok=True)
    rng = random.SystemRandom()
    queue = []
    for block in range(max(counts.values())):  # interleave, so drift over time hits every arm alike
        batch = [x for x in arms if block < counts[x["label"]]]
        rng.shuffle(batch)
        queue += [("r" + secrets.token_hex(4), x) for x in batch]
    (out / "KEY.json").write_text(json.dumps({rid: x["label"] for rid, x in queue}, indent=1))
    (out / "config.json").write_text(json.dumps(cfg, indent=1))
    (out / "prompt.txt").write_text(prompt)

    def stop(*_):
        STOP.set()
        with LOCK:
            for p in PROCS:
                kill(p)

    signal.signal(signal.SIGINT, stop)
    signal.signal(signal.SIGTERM, stop)
    with cf.ThreadPoolExecutor(cfg.get("parallel", 4)) as pool:
        jobs = [pool.submit(run_one, a.codex, x, rid, prompt, out, cfg.get("timeout_s", 5400)) for rid, x in queue]
        for i, j in enumerate(cf.as_completed(jobs), 1):
            rid, status = j.result()
            print(f"[{i}/{len(jobs)}] {rid} {status}", flush=True)
    if STOP.is_set():
        sys.exit(130)


if __name__ == "__main__":
    main()
