"""A small reproducible scheduling environment and Groq rejection sampler."""
from __future__ import annotations

import argparse
import json
import os
import random
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

MODEL = "openai/gpt-oss-20b"
REQUEST_VERSION = "json-low-2048-v2"
WORKERS = {"An": ["design", "review"], "Binh": ["code", "review"], "Chi": ["design", "code"]}
ROOT = Path(__file__).resolve().parent


def groq_key() -> str | None:
    """Use the process environment first, then the project's local .env file."""
    key = os.getenv("GROQ_API_KEY", "").strip()
    if key:
        return key
    env_file = ROOT / ".env"
    if not env_file.exists():
        return None
    for line in env_file.read_text(encoding="utf-8-sig").splitlines():
        name, separator, value = line.partition("=")
        if separator and name.strip() == "GROQ_API_KEY":
            return value.strip().strip('"\'') or None
    return None


def task(seed: int) -> dict:
    """Create a feasible instance from a hidden planted schedule, without exposing it."""
    r = random.Random(seed)
    busy = {w: set() for w in WORKERS}
    jobs = []
    planted = {}
    for i in range(6):
        duration = r.choice([1, 1, 2])
        choices = [(w, t) for w in WORKERS for t in range(8 - duration)
                   if not busy[w].intersection(range(t, t + duration))]
        w, start = r.choice(choices)
        skill = r.choice(WORKERS[w])
        name = f"J{i + 1}"
        possible = [j for j in jobs if planted[j["id"]]["start"] + j["duration"] <= start]
        after = r.choice(possible)["id"] if possible and r.random() < .6 else None
        jobs.append({"id": name, "duration": duration, "skill": skill,
                     "release": r.randint(0, start), "deadline": r.randint(start + duration, 8),
                     "after": after})
        planted[name] = {"worker": w, "start": start}
        busy[w].update(range(start, start + duration))
    r.shuffle(jobs)
    return {"seed": seed, "horizon": 8, "workers": WORKERS, "jobs": jobs}


def parse_output(raw: str) -> object:
    """Only accept one JSON object; surrounding prose or code fences are invalid."""
    return json.loads(raw)


def verify(t: dict, raw: str) -> dict:
    try:
        obj = parse_output(raw)
    except (ValueError, TypeError) as exc:
        return {"pass": False, "reason": "invalid_json", "detail": str(exc)}
    if not isinstance(obj, dict) or set(obj) != {"assignments"} or not isinstance(obj["assignments"], list):
        return {"pass": False, "reason": "invalid_schema"}
    jobs = {j["id"]: j for j in t["jobs"]}
    placements = {}
    occupied = set()
    for a in obj["assignments"]:
        if not isinstance(a, dict) or set(a) != {"job", "worker", "start"}:
            return {"pass": False, "reason": "invalid_schema"}
        jid, worker, start = a["job"], a["worker"], a["start"]
        if not isinstance(jid, str) or jid not in jobs:
            return {"pass": False, "reason": "unknown_job"}
        if jid in placements:
            return {"pass": False, "reason": "duplicate_job"}
        if not isinstance(worker, str) or worker not in t["workers"]:
            return {"pass": False, "reason": "unknown_worker"}
        if type(start) is not int:
            return {"pass": False, "reason": "invalid_start"}
        j = jobs[jid]
        end = start + j["duration"]
        if start < j["release"] or end > j["deadline"] or end > t["horizon"]:
            return {"pass": False, "reason": "time_window", "job": jid}
        if j["skill"] not in t["workers"][worker]:
            return {"pass": False, "reason": "missing_skill", "job": jid}
        slots = {(worker, x) for x in range(start, end)}
        if slots & occupied:
            return {"pass": False, "reason": "worker_overlap", "job": jid}
        occupied |= slots
        placements[jid] = (start, end)
    if set(placements) != set(jobs):
        return {"pass": False, "reason": "missing_job", "missing": sorted(set(jobs) - set(placements))}
    for j in t["jobs"]:
        if j["after"] and placements[j["after"]][1] > placements[j["id"]][0]:
            return {"pass": False, "reason": "precedence", "job": j["id"]}
    canonical = sorted(obj["assignments"], key=lambda a: a["job"])
    return {"pass": True, "reason": "valid_schedule", "canonical": canonical}


def reference(t: dict) -> list[dict] | None:
    """Independent bounded backtracking solver; used to check generated instances."""
    jobs = {j["id"]: j for j in t["jobs"]}
    chosen = {}
    used = set()
    def solve() -> bool:
        if len(chosen) == len(jobs):
            return True
        ready = [j for j in jobs.values() if j["id"] not in chosen and
                 (j["after"] is None or j["after"] in chosen)]
        ready.sort(key=lambda j: (j["deadline"] - j["release"] - j["duration"], j["id"]))
        for j in ready:
            for start in range(j["release"], j["deadline"] - j["duration"] + 1):
                if j["after"] and start < chosen[j["after"]]["start"] + jobs[j["after"]]["duration"]:
                    continue
                for w, skills in t["workers"].items():
                    slots = {(w, x) for x in range(start, start + j["duration"])}
                    if j["skill"] not in skills or slots & used:
                        continue
                    chosen[j["id"]] = {"job": j["id"], "worker": w, "start": start}
                    used.update(slots)
                    if solve():
                        return True
                    used.difference_update(slots)
                    del chosen[j["id"]]
        return False
    return [chosen[k] for k in sorted(chosen)] if solve() else None


def redteam() -> list[dict]:
    t = task(19)
    good = reference(t)
    assert good is not None and verify(t, json.dumps({"assignments": good}))["pass"]
    cases = {"valid_reference": json.dumps({"assignments": good}),
             "empty": "", "prose_wrapper": "Here is the answer: " + json.dumps({"assignments": good}),
             "missing_job": json.dumps({"assignments": good[:-1]}),
             "duplicate_job": json.dumps({"assignments": good + [good[0]]}),
             "boolean_start": json.dumps({"assignments": [{**good[0], "start": True}] + good[1:]}),
             "extra_field": json.dumps({"assignments": good, "score": 1})}
    return [{"case": name, "task": t, "raw_output": raw,
             "expected_pass": name == "valid_reference", "verdict": verify(t, raw)}
            for name, raw in cases.items()]


def groq_call(t: dict, model: str, temperature: float, key: str) -> tuple[str, dict, str | None]:
    prompt = ("Produce a schedule for all jobs. Return ONLY a JSON object of the form "
              '{"assignments":[{"job":"J1","worker":"An","start":0},...]}. '
              "Each job exactly once. Time uses integer slots [start, start+duration); "
              "respect release, deadline, skills, worker non-overlap, and after precedence. "
              "No prose or code fence. Instance: " + json.dumps(t, ensure_ascii=False))
    options = {"model": model, "temperature": temperature, "max_completion_tokens": 2048,
               "response_format": {"type": "json_object"},
               "messages": [{"role": "user", "content": prompt}]}
    if model in ("openai/gpt-oss-20b", "openai/gpt-oss-120b"):
        options["reasoning_effort"] = "low"
    payload = json.dumps(options).encode()
    req = urllib.request.Request("https://api.groq.com/openai/v1/chat/completions", data=payload,
                                 headers={"Authorization": "Bearer " + key, "Content-Type": "application/json",
                                          "User-Agent": "lab19-scheduling-dataset/1.0"})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=45) as response:
                body = json.load(response)
            choice = body["choices"][0]
            return choice["message"]["content"] or "", body.get("usage", {}), choice.get("finish_reason")
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 500, 502, 503, 504) or attempt == 3:
                raise RuntimeError(f"Groq HTTP {exc.code}: {exc.read(400).decode(errors='replace')}") from None
            time.sleep(min(20, 2 ** attempt * 2))
        except urllib.error.URLError as exc:
            raise RuntimeError("Cannot connect to api.groq.com (network or DNS unavailable). "
                               "No response was saved; run the same command on a connected machine.") from exc
    raise AssertionError("unreachable")


def list_models(key: str) -> list[str]:
    """Ask Groq for active model IDs without printing credentials."""
    req = urllib.request.Request("https://api.groq.com/openai/v1/models",
                                 headers={"Authorization": "Bearer " + key,
                                          "User-Agent": "lab19-scheduling-dataset/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as response:
            body = json.load(response)
    except urllib.error.HTTPError as exc:
        raise RuntimeError(f"Groq HTTP {exc.code}: {exc.read(400).decode(errors='replace')}") from None
    except urllib.error.URLError as exc:
        raise RuntimeError("Cannot connect to api.groq.com (network or DNS unavailable).") from exc
    return sorted(x["id"] for x in body["data"] if isinstance(x, dict) and isinstance(x.get("id"), str))


def write_jsonl(path: Path, rows: list[dict]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        for row in rows:
            f.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def read_jsonl(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def derive(pool: Path, out: Path) -> dict:
    rows = read_jsonl(pool)
    accepted, rejected, seen = [], [], set()
    for row in rows:
        verdict = verify(row["task"], row["raw_output"])
        rec = {**row, "verdict": verdict}
        if verdict["pass"]:
            key = (row["task"]["seed"], json.dumps(verdict["canonical"], sort_keys=True))
            if key in seen:
                rec["verdict"] = {"pass": False, "reason": "duplicate_solution"}
                rejected.append(rec)
            else:
                seen.add(key)
                accepted.append(rec)
        else:
            rejected.append(rec)
    write_jsonl(out / "accepted.jsonl", accepted)
    write_jsonl(out / "rejected.jsonl", rejected)
    counts = dict(sorted(Counter(r["verdict"]["reason"] for r in rejected).items()))
    stats = {"attempts": len(rows), "verifier_pass": sum(r["verdict"]["pass"] for r in accepted) + counts.get("duplicate_solution", 0),
             "accepted_after_dedupe": len(accepted), "rejected": len(rejected), "reject_reasons": counts,
             "tasks_with_both": sum(any(r["task"]["seed"] == s for r in accepted) and
                                    any(r["task"]["seed"] == s for r in rejected)
                                    for s in {r["task"]["seed"] for r in rows})}
    (out / "stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return stats


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    g = sub.add_parser("generate", help="Call Groq and append raw attempts; resumable")
    g.add_argument("--tasks", type=int, default=12)
    g.add_argument("--samples", type=int, default=4)
    g.add_argument("--seed", type=int, default=0)
    g.add_argument("--model", default=MODEL)
    g.add_argument("--temperature", type=float, default=.8)
    g.add_argument("--pool", type=Path, default=ROOT / "data" / "pool.jsonl")
    a = sub.add_parser("audit", help="Regrade raw attempts and reconstruct dataset and counts")
    a.add_argument("--pool", type=Path, default=ROOT / "data" / "pool.jsonl")
    a.add_argument("--out", type=Path, default=ROOT / "data")
    sub.add_parser("redteam", help="Run hand-crafted attacks against verifier")
    sub.add_parser("models", help="List model IDs returned by the Groq account API")
    args = p.parse_args()
    if args.command == "redteam":
        cases = redteam()
        write_jsonl(ROOT / "data" / "redteam.jsonl", cases)
        print(json.dumps({"cases": len(cases), "expected": sum(x["expected_pass"] for x in cases),
                          "matched": sum(x["expected_pass"] == x["verdict"]["pass"] for x in cases)}))
    elif args.command == "audit":
        print(json.dumps(derive(args.pool, args.out), ensure_ascii=False, indent=2))
    elif args.command == "models":
        key = groq_key()
        if not key:
            p.error("GROQ_API_KEY is empty in environment and .env")
        print("\n".join(list_models(key)))
    else:
        if args.tasks < 1 or args.samples < 1 or not 0 <= args.temperature <= 2:
            p.error("tasks and samples must be positive; temperature must be 0..2")
        key = groq_key()
        if not key:
            p.error("GROQ_API_KEY is empty in environment and .env; no model calls or dataset were created")
        args.pool.parent.mkdir(parents=True, exist_ok=True)
        existing = read_jsonl(args.pool) if args.pool.exists() else []
        done = {r["id"] for r in existing}
        for seed in range(args.seed, args.seed + args.tasks):
            t = task(seed)
            ref = reference(t)
            if ref is None or not verify(t, json.dumps({"assignments": ref}))["pass"]:
                raise RuntimeError(f"unsolvable task seed={seed}")
            for sample in range(args.samples):
                ident = f"{seed}:{sample}:{args.model}:{args.temperature}:{REQUEST_VERSION}"
                if ident in done:
                    continue
                raw, usage, finish_reason = groq_call(t, args.model, args.temperature, key)
                record = {"id": ident, "task": t, "raw_output": raw, "model": args.model,
                          "temperature": args.temperature, "usage": usage, "finish_reason": finish_reason,
                          "request_version": REQUEST_VERSION, "source": "groq_chat_completions"}
                with args.pool.open("a", encoding="utf-8", newline="\n") as f:
                    f.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
                print(f"{ident}: {verify(t, raw)['reason']}", flush=True)
        print(json.dumps(derive(args.pool, ROOT / "data"), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    try:
        main()
    except RuntimeError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
