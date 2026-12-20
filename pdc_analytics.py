"""Deterministic access-log analytics. Python 3.10+, standard library only."""
from __future__ import annotations

import argparse
import json
import os
import pickle
import random
import re
import statistics
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta
from fractions import Fraction
from multiprocessing import get_context
from pathlib import Path

STAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z\Z")
BASE = datetime(2025, 1, 1)
PAGES = ("/", "/courses", "/library", "/admissions", "/events", "/api/search",
         "/api/catalog", "/news", "/login", "/contact", "/help", "/fees")


def generate(path: str, lines: int, seed: int) -> None:
    """Write UTF-8 TSV. The seed fixes all records including damaged records."""
    if lines < 0:
        raise ValueError("lines must be nonnegative")
    rng = random.Random(seed)
    # Weighted choices make popular pages and clients more common.
    pages = [p for i, p in enumerate(PAGES) for _ in range(len(PAGES) - i)]
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for _ in range(lines):
            second = rng.randrange(86400)
            stamp = (BASE + timedelta(seconds=second)).strftime("%Y-%m-%dT%H:%M:%SZ")
            client = f"client-{rng.randrange(1, 5001):05d}"
            page = rng.choice(pages)
            status = rng.choices((200, 201, 301, 404, 500), (78, 4, 8, 7, 3))[0]
            ms = rng.randrange(15, 180) + (rng.randrange(200, 900) if page.startswith("/api/") else 0)
            if rng.random() < 0.01:
                f.write(f"{stamp}\t{client}\t{page}\tBROKEN\n")
            else:
                f.write(f"{stamp}\t{client}\t{page}\t{status}\t{ms}\n")


def empty_summary() -> dict:
    return {"valid": 0, "malformed": 0, "pages": {}, "clients": {},
            "hours": {}, "endpoints": {}}


def parse_record(raw: bytes):
    """Return validated fields or None. Reject incomplete and non-UTF-8 records."""
    try:
        stamp, client, page, status, ms = raw.rstrip(b"\r").decode("utf-8").split("\t")
        if not STAMP.fullmatch(stamp) or not client or not page.startswith("/"):
            return None
        datetime.fromisoformat(stamp[:-1])  # Validate calendar fields on Python 3.10 too.
        if not status.isascii() or not status.isdigit() or not ms.isascii() or not ms.isdigit():
            return None
        status, ms = int(status), int(ms)
        if not 100 <= status <= 599:
            return None
        return stamp, client, page, status, ms
    except (ValueError, UnicodeDecodeError):
        return None


def summarize(data: bytes) -> dict:
    out = empty_summary()
    records = data.split(b"\n")
    if records and records[-1] == b"":
        records.pop()
    for raw in records:
        parsed = parse_record(raw)
        if parsed is None:
            out["malformed"] += 1
            continue
        stamp, client, page, status, ms = parsed
        out["valid"] += 1
        out["pages"][page] = out["pages"].get(page, 0) + 1
        c = out["clients"].get(client)
        out["clients"][client] = [c[0] + 1, min(c[1], stamp), max(c[2], stamp)] if c else [1, stamp, stamp]
        h = stamp[:13] + ":00:00Z"
        pair = out["hours"].setdefault(h, [0, 0])
        pair[0] += 1
        pair[1] += int(status >= 400)
        ep = out["endpoints"].setdefault(page, [0, 0])
        ep[0] += 1
        ep[1] += ms
    return out


def merge(dst: dict, src: dict) -> None:
    dst["valid"] += src["valid"]
    dst["malformed"] += src["malformed"]
    for key, n in src["pages"].items():
        dst["pages"][key] = dst["pages"].get(key, 0) + n
    for key, (n, first, last) in src["clients"].items():
        old = dst["clients"].get(key)
        dst["clients"][key] = [old[0] + n, min(old[1], first), max(old[2], last)] if old else [n, first, last]
    for section in ("hours", "endpoints"):
        for key, (a, b) in src[section].items():
            old = dst[section].setdefault(key, [0, 0])
            old[0] += a
            old[1] += b


def report(s: dict) -> dict:
    """Canonical ordering and integer ratios keep results independent of merge order."""
    return {
        "valid": s["valid"], "malformed": s["malformed"],
        "top_pages": [{"page": p, "requests": n} for p, n in
                      sorted(s["pages"].items(), key=lambda x: (-x[1], x[0]))[:10]],
        "busiest_clients": [{"client": c, "requests": v[0], "first": v[1], "last": v[2]}
                            for c, v in sorted(s["clients"].items(), key=lambda x: (-x[1][0], x[0]))[:10]],
        "hourly_errors": [{"hour": h, "requests": n, "errors": e,
                           "error_rate": f"{e}/{n}"} for h, (n, e) in sorted(s["hours"].items())],
        "slowest_endpoints": [{"page": p, "requests": n, "total_ms": ms,
                               "average_ms": f"{ms}/{n}"} for p, (n, ms) in
                              sorted(s["endpoints"].items(), key=lambda x: (-Fraction(x[1][1], x[1][0]), x[0]))[:10]]
    }


def ranges(path: str, chunk: int):
    if chunk < 1:
        raise ValueError("chunk bytes must be positive")
    size = os.path.getsize(path)
    return [(path, start, min(start + chunk, size)) for start in range(0, size, chunk)]


def read_range(task) -> bytes:
    """A record belongs to the range containing its first byte."""
    path, start, end = task
    with open(path, "rb") as f:
        if start:
            f.seek(start - 1)
            if f.read(1) != b"\n":
                f.readline()  # Skip the tail owned by the previous range.
        else:
            f.seek(0)
        pos = f.tell()
        if pos >= end:
            return b""
        data = f.read(end - pos)
        if data and not data.endswith(b"\n"):
            data += f.readline()  # Finish the last owned line, including at EOF.
        return data


def work(task):
    t = time.perf_counter()
    data = read_range(task)
    read = time.perf_counter() - t
    t = time.perf_counter()
    summary = summarize(data)
    parse = time.perf_counter() - t
    t = time.perf_counter()
    payload = pickle.dumps(summary, protocol=pickle.HIGHEST_PROTOCOL)
    encode = time.perf_counter() - t
    return payload, (read, parse, encode)


def run(path: str, mode: str = "serial", workers: int = 1,
        chunk: int = 4 * 1024 * 1024, method: str = "imap") -> tuple[dict, dict]:
    if workers < 1 or method not in ("map", "imap"):
        raise ValueError("invalid workers or method")
    started = time.perf_counter()
    tasks = ranges(path, chunk)
    result = empty_summary()
    timings = {"read_s": 0.0, "parse_s": 0.0, "encode_s": 0.0, "decode_s": 0.0, "merge_s": 0.0,
               "payload_bytes": 0, "chunks": len(tasks)}

    def consume(items):
        for payload, (read, parse, encode) in items:
            timings["read_s"] += read
            timings["parse_s"] += parse
            timings["encode_s"] += encode
            timings["payload_bytes"] += len(payload)
            t = time.perf_counter()
            part = pickle.loads(payload)
            timings["decode_s"] += time.perf_counter() - t
            t = time.perf_counter()
            merge(result, part)
            timings["merge_s"] += time.perf_counter() - t

    if mode == "serial":
        # Read and parse sequentially using the same bounded chunks.
        for task in tasks:
            t = time.perf_counter()
            data = read_range(task)
            timings["read_s"] += time.perf_counter() - t
            t = time.perf_counter()
            part = summarize(data)
            timings["parse_s"] += time.perf_counter() - t
            t = time.perf_counter()
            merge(result, part)
            timings["merge_s"] += time.perf_counter() - t
    elif mode == "process":
        # Spawn is portable and exposes startup costs in the measured wall time.
        with get_context("spawn").Pool(workers) as pool:
            consume(pool.map(work, tasks, chunksize=1) if method == "map"
                    else pool.imap_unordered(work, tasks, chunksize=1))
    elif mode == "thread":
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = [pool.submit(work, task) for task in tasks]
            consume(f.result() for f in as_completed(futures))
    else:
        raise ValueError("mode must be serial, process or thread")
    output = report(result)
    timings["wall_s"] = time.perf_counter() - started
    return output, timings


def save_json(path: str, value) -> None:
    Path(path).write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    gen = sub.add_parser("generate")
    gen.add_argument("--file", default="data/access.tsv")
    gen.add_argument("--lines", type=int, default=1_000_000)
    gen.add_argument("--seed", type=int, default=334)
    for name in ("analyze", "verify"):
        p = sub.add_parser(name)
        p.add_argument("--file", default="data/access.tsv")
        p.add_argument("--workers", type=int, default=4)
        p.add_argument("--chunk-kib", type=int, default=4096)
        p.add_argument("--method", choices=("map", "imap"), default="imap")
        if name == "analyze":
            p.add_argument("--mode", choices=("serial", "process", "thread"), default="process")
            p.add_argument("--output", default="reports/parallel.json")
    args = parser.parse_args()
    if args.command == "generate":
        Path(args.file).parent.mkdir(parents=True, exist_ok=True)
        generate(args.file, args.lines, args.seed)
        print(f"Generated {args.lines} lines in {args.file}")
        return
    if args.command == "verify":
        serial, _ = run(args.file, "serial", chunk=args.chunk_kib * 1024)
        parallel, _ = run(args.file, "process", args.workers, args.chunk_kib * 1024, args.method)
        if serial != parallel:
            raise SystemExit("FAIL: reports differ")
        print("PASS: serial and parallel reports match exactly")
        return
    result, timing = run(args.file, args.mode, args.workers, args.chunk_kib * 1024, args.method)
    Path(args.output).parent.mkdir(parents=True, exist_ok=True)
    save_json(args.output, result)
    print(json.dumps(timing, indent=2))
    print(f"Report written to {args.output}")


if __name__ == "__main__":
    main()
