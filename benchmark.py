"""Reproducible benchmark and SVG charts. All timings include pool startup/shutdown."""
import argparse
import csv
import ctypes
import json
import os
import platform
import statistics
import time
from pathlib import Path
from xml.sax.saxutils import escape

import pdc_analytics as a


def hardware():
    cpu = platform.processor()
    cores = None
    ram = None
    if os.name == "nt":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
                cpu = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
            kernel = ctypes.windll.kernel32
            size = ctypes.c_ulong(0)
            kernel.GetLogicalProcessorInformationEx(0, None, ctypes.byref(size))
            buf = ctypes.create_string_buffer(size.value)
            if kernel.GetLogicalProcessorInformationEx(0, buf, ctypes.byref(size)):
                offset, cores = 0, 0
                while offset < size.value:
                    length = int.from_bytes(buf.raw[offset + 4:offset + 8], "little")
                    if length < 8:
                        break
                    cores += 1
                    offset += length

            class Memory(ctypes.Structure):
                _fields_ = [("length", ctypes.c_ulong), ("load", ctypes.c_ulong)] + [
                    (x, ctypes.c_ulonglong) for x in
                    ("total", "avail", "page_total", "page_avail", "virtual", "virtual_avail", "extended")]
            mem = Memory()
            mem.length = ctypes.sizeof(mem)
            if kernel.GlobalMemoryStatusEx(ctypes.byref(mem)):
                ram = round(mem.total / 2**30, 2)
        except OSError:
            pass
    elif Path("/proc/cpuinfo").exists():
        for line in Path("/proc/cpuinfo").read_text().splitlines():
            if line.startswith("model name"):
                cpu = line.split(":", 1)[1].strip()
                break
        pairs = set()
        for block in Path("/proc/cpuinfo").read_text().split("\n\n"):
            fields = dict(line.split(":", 1) for line in block.splitlines() if ":" in line)
            fields = {k.strip(): v.strip() for k, v in fields.items()}
            if "physical id" in fields and "core id" in fields:
                pairs.add((fields["physical id"], fields["core id"]))
        cores = len(pairs) or None
        try:
            ram = round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30, 2)
        except (ValueError, OSError):
            pass
    return {"os": platform.platform(), "python": platform.python_version(), "cpu": cpu,
            "physical_cores": cores, "logical_cpus": os.cpu_count(),
            "available_logical_cpus": getattr(os, "process_cpu_count", os.cpu_count)(),
            "ram_GiB": ram}


def echo(data):
    return data


def transfer_probe(path, chunk):
    """Estimate one-way IPC latency using a representative result payload."""
    from multiprocessing import get_context
    task = a.ranges(path, chunk)[0]
    payload, _ = a.work(task)
    with get_context("spawn").Pool(1) as pool:
        def roundtrip(data):
            times = []
            for _ in range(7):
                t = time.perf_counter()
                pool.apply(echo, (data,))
                times.append(time.perf_counter() - t)
            return statistics.median(times[2:])
        empty = roundtrip(b"")
        full = roundtrip(payload)
    return {"payload_bytes": len(payload), "empty_roundtrip_s": empty,
            "payload_roundtrip_s": full, "estimated_one_way_s": max(0, full - empty) / 2}


def prefix(source, dest, count):
    with open(source, "rb") as src, open(dest, "wb") as dst:
        for _ in range(count):
            line = src.readline()
            if not line:
                raise ValueError("Input has fewer lines than requested")
            dst.write(line)


def chart(path, title, labels, series, unit):
    """Small standalone SVG grouped bar chart, with numeric labels."""
    width, height = max(760, 100 + len(labels) * (60 + 24 * len(series))), 440
    left, top, bottom = 75, 65, 345
    maximum = max((v for _, vals in series for v in vals), default=1) or 1
    plotw = width - left - 25
    group = plotw / max(1, len(labels))
    colors = ["#2563eb", "#0d9488", "#d97706", "#9333ea"]
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
             '<rect width="100%" height="100%" fill="white"/>',
             '<g font-family="Arial,sans-serif" fill="#172033">',
             f'<text x="{left}" y="28" font-size="20">{escape(title)}</text>',
             f'<text x="12" y="52" font-size="12">{escape(unit)}</text>']
    for i in range(6):
        y = bottom - (bottom - top) * i / 5
        parts += [f'<path d="M{left} {y} H{width-25}" stroke="#e2e8f0"/>',
                  f'<text x="{left-8}" y="{y+4}" text-anchor="end" font-size="11">{maximum*i/5:.2g}</text>']
    bar = min(32, group * .75 / max(1, len(series)))
    for i, label in enumerate(labels):
        center = left + group * (i + .5)
        parts.append(f'<text x="{center}" y="366" text-anchor="middle" font-size="12">{escape(str(label))}</text>')
        for j, (_, vals) in enumerate(series):
            value = vals[i]
            h = (bottom - top) * value / maximum
            x = center - bar * len(series) / 2 + j * bar
            parts += [f'<rect x="{x}" y="{bottom-h}" width="{bar-2}" height="{h}" fill="{colors[j%4]}"/>',
                      f'<text x="{x+bar/2}" y="{bottom-h-4}" text-anchor="middle" font-size="10">{value:.2g}</text>']
    for j, (name, _) in enumerate(series):
        x = left + j * 155
        parts += [f'<rect x="{x}" y="395" width="12" height="12" fill="{colors[j%4]}"/>',
                  f'<text x="{x+18}" y="406" font-size="12">{escape(name)}</text>']
    parts.append("</g></svg>")
    Path(path).write_text("\n".join(parts), encoding="utf-8")


def make_charts(out, rows, probe):
    grid = [r for r in rows if r["lines"] == 100_000 and r["mode"] == "process"]
    ps = sorted(set(r["workers"] for r in grid))
    for metric in ("speedup", "efficiency"):
        series = [(f"{c} KiB", [next(r[metric] for r in grid if r["workers"] == p and r["chunk_kib"] == c)
                                for p in ps]) for c in (64, 256, 1024)]
        chart(out / f"{metric}-workers.svg", f"{metric.title()} by workers (100k lines)",
              [str(p) for p in ps], series, metric)
    sizes = (100_000, 500_000, 1_000_000)
    scale = [r for r in rows if r["mode"] == "process" and r["chunk_kib"] == 4096 and r["method"] == "imap"]
    chart(out / "speedup-size.svg", "Four-worker speed-up by input size", [str(n) for n in sizes],
          [("4 processes", [next(r["speedup"] for r in scale if r["lines"] == n) for n in sizes])], "speed-up")
    chart(out / "efficiency-size.svg", "Four-worker efficiency by input size", [str(n) for n in sizes],
          [("4 processes", [next(r["efficiency"] for r in scale if r["lines"] == n) for n in sizes])], "efficiency")
    mainrow = next(r for r in scale if r["lines"] == 1_000_000)
    serial = next(r for r in rows if r["lines"] == 1_000_000 and r["mode"] == "serial")
    # Stage sums can overlap across processes; the IPC bar is a separate estimate.
    chart(out / "breakdown.svg", "Stage work sums, million lines", ["Read", "Parse", "Encode", "IPC est.", "Decode", "Merge"],
          [("Serial", [serial["read_s"], serial["parse_s"], 0, 0, 0, serial["merge_s"]]),
           ("4 processes", [mainrow["read_s"], mainrow["parse_s"], mainrow["encode_s"],
                            probe["estimated_one_way_s"] * mainrow["chunks"],
                            mainrow["decode_s"], mainrow["merge_s"]])], "seconds")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--file", default="data/access.tsv")
    parser.add_argument("--out", default="evidence")
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--charts-only", action="store_true")
    args = parser.parse_args()
    if args.repeats < 5:
        parser.error("At least five repetitions are required")
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    if args.charts_only:
        make_charts(out, json.loads((out / "measurements.json").read_text(encoding="utf-8")),
                    json.loads((out / "transfer_probe.json").read_text(encoding="utf-8")))
        return
    hw = hardware()
    a.save_json(str(out / "hardware.json"), hw)
    small, medium = out / "sample-100k.tsv", out / "sample-500k.tsv"
    prefix(args.file, small, 100_000)
    prefix(args.file, medium, 500_000)
    rows = []
    references = {}

    def measure(path, size, mode, workers, chunk, method):
        samples = []
        for _ in range(args.repeats):
            result, timing = a.run(str(path), mode, workers, chunk * 1024, method)
            if size not in references:
                if mode != "serial":
                    raise ValueError("Run serial first")
                references[size] = result
            if result != references[size]:
                raise AssertionError(f"Mismatch: {size} {mode} {workers} {chunk}")
            samples.append(timing)
        row = {"lines": size, "mode": mode, "workers": workers, "chunk_kib": chunk,
               "method": method, "repeats": args.repeats}
        for key in samples[0]:
            row[key] = statistics.median(s[key] for s in samples)
        row["wall_samples_s"] = [s["wall_s"] for s in samples]
        rows.append(row)
        print(f"{size} {mode} p={workers} chunk={chunk} {method}: {row['wall_s']:.3f}s", flush=True)
        a.save_json(str(out / "measurements.json"), rows)
        return row

    # Main size scaling, with the same chunk size and timing boundary.
    for path, size in ((small, 100_000), (medium, 500_000), (Path(args.file), 1_000_000)):
        measure(path, size, "serial", 1, 4096, "imap")
        measure(path, size, "process", 4, 4096, "imap")

    # Chunk/worker grid on the 100k prefix. Logical CPU oversubscription is bounded.
    logical = hw["available_logical_cpus"] or 1
    workers_list = sorted(set([1, 2, 4, 8, min(logical + 1, 16)]))
    for chunk in (64, 256, 1024):
        measure(small, 100_000, "serial", 1, chunk, "imap")
        for p in workers_list:
            measure(small, 100_000, "process", p, chunk, "imap")

    # Same million-line input for ordered map, unordered imap and threads.
    measure(Path(args.file), 1_000_000, "process", 4, 4096, "map")
    measure(Path(args.file), 1_000_000, "thread", 4, 4096, "imap")
    probe = transfer_probe(str(args.file), 4096 * 1024)
    a.save_json(str(out / "transfer_probe.json"), probe)
    for row in rows:
        baseline = next(r for r in rows if r["lines"] == row["lines"] and r["mode"] == "serial"
                        and r["chunk_kib"] == row["chunk_kib"])
        row["speedup"] = baseline["wall_s"] / row["wall_s"]
        row["efficiency"] = row["speedup"] / row["workers"]
    a.save_json(str(out / "measurements.json"), rows)
    with open(out / "benchmarks.csv", "w", newline="", encoding="utf-8") as f:
        fields = [k for k in rows[0] if k != "wall_samples_s"]
        writer = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)
    make_charts(out, rows, probe)
    print("Evidence saved to", out)


if __name__ == "__main__":
    main()
