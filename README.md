# Access-Log Analytics at Scale

CSC-334 Parallel and Distributed Computing lab terminal project by **M. Soban Munawar** and **Haris Laeeq**, COMSATS University Islamabad, BCS-8B.

This Python project analyses a university web team's access logs. It generates a reproducible dataset, skips malformed records, and produces the same report using a serial baseline or multiple worker processes. It also compares processes with threads and measures how chunk size and worker count affect performance.

## What the report contains

- Most requested pages and busiest clients
- Hourly request counts, errors and error rates
- Slowest endpoints by average response time
- Valid and malformed record counts, plus first and last request times for the busiest clients

## Requirements

Install Python 3.10 or newer and Git. VS Code is optional. The application uses only the Python standard library. No package installation is required.

## Setup

1. Clone the repository using its URL and enter the folder.

   ```bash
   git clone <REPOSITORY_URL>
   cd Lab-Project
   ```

   Replace `<REPOSITORY_URL>` with the URL shown on the repository page. Use the actual folder name if it differs. Private repositories require access from the owner.
2. Check Python with `python --version`. On systems where Python 3 is named `python3`, use `python3` in the commands below. On Windows, `py -3` may also be available.
3. Open the folder in VS Code and select the Python interpreter if you use the Python extension.

## Run the project

From the project directory, generate the million-line dataset and create both reports.

```bash
python pdc_analytics.py generate --lines 1000000 --seed 334
python pdc_analytics.py analyze --mode serial --output reports/serial.json
python pdc_analytics.py analyze --mode process --workers 4 --chunk-kib 4096 --method imap --output reports/parallel.json
python pdc_analytics.py verify --workers 4 --chunk-kib 4096
```

Verification prints `PASS: serial and parallel reports match exactly`. The JSON files are written to `reports/`. Generated data is stored in `data/access.tsv` and is excluded from Git.

On Windows, `.\run_project.ps1` runs generation when needed, tests, both analyses and verification. If PowerShell blocks the script, use the Python commands above.

## Test and benchmark

```bash
python -m unittest -v
python benchmark.py
```

The unit tests cover malformed records, chunk boundaries, UTF-8, missing final newlines, empty input and serial/parallel agreement. The benchmark expects the default million-line dataset. It repeats each configuration at least five times and writes CSV, JSON and SVG evidence to `evidence/`. It can take several minutes.

Try a smaller input or compare threads.

```bash
python pdc_analytics.py generate --file data/small.tsv --lines 100000 --seed 334
python pdc_analytics.py analyze --file data/small.tsv --mode process --workers 2 --chunk-kib 64 --method map --output reports/small.json
python pdc_analytics.py analyze --mode thread --workers 4 --output reports/thread.json
python pdc_analytics.py analyze --help
```

## How the files connect

| File | Role |
| --- | --- |
| `pdc_analytics.py` | Generator, parser, serial baseline, process/thread runners, merge and report |
| `test_analytics.py` | Automated correctness and boundary tests |
| `benchmark.py` | Repeated measurements, hardware details, IPC estimate and charts |
| `run_project.ps1` | Windows convenience runner |
| `.vscode/tasks.json` | VS Code task shortcuts |
| `reports/` | Saved serial and parallel JSON reports |
| `evidence/` | Benchmark tables, raw timing samples and charts |
| `Project_Report.docx` | Detailed project report and source appendix |
| `DESIGN_NOTE.md` | Design decisions and trade-offs |
| `CONTRIBUTIONS.md` | Proposed partner responsibilities and signature fields |

The input is UTF-8 TSV with timestamp, client ID, page, status and response time in milliseconds. Each worker owns lines whose first byte lies within its range. Workers return summaries, and the parent merges counts, timestamp bounds and integer totals. Sorting gives a stable report.

## Recorded results

The saved benchmark on an AMD Ryzen 5 7430U, 6 physical cores, 12 logical CPUs and 7.41 GiB RAM recorded a median of **2.693 s** serial and **1.329 s** with four processes for one million lines, about **2.03×** speed-up. Results depend on the machine and disk cache. See [the benchmark table](evidence/benchmarks.csv), [speed-up chart](evidence/speedup-size.svg) and [stage breakdown](evidence/breakdown.svg).

## Project report and submission

Open [Project_Report.docx](Project_Report.docx) for the detailed explanation, source appendix and screenshot instructions. Replace the marked screenshot spaces with your own screenshots before submitting. Review and sign the contribution log together. See [COMMIT_GUIDE.md](COMMIT_GUIDE.md) for a small-commit sequence.
