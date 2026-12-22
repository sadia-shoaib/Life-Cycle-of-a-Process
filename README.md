# Process Lifecycle & CPU Scheduling Simulator

An interactive, discrete-time OS simulator that visualises the process state cycle
(Future → New → Ready → Running → Waiting / Suspended → Terminated) with a Python
backend and a vanilla HTML/CSS/JS frontend.

## Features

- All process states, live counts and animated transitions on an SVG diagram, including a
  Waiting state reachable through the event-wait action
- Long-term (degree of multiprogramming), short-term (FCFS / non-preemptive SJF / RR) and
  medium-term (suspend / resume / auto-swap) schedulers
- CT / TAT / WT / RT results table with averages (TAT = CT − AT, WT = TAT − BT,
  RT = first start − AT), elapsed time, busy vs useful CPU utilisation, throughput
- Round Robin time quantum and scheduling overhead (on by default) are adjustable
- Add processes at runtime, kill, suspend, resume, preempt and put a running process on an
  event wait (Running → Waiting → Ready after 3 ticks)
- Every process is a single CPU burst (`pid`, `name`, `arrival`, `burst`), matching the
  FCFS / SJF / RR worked examples
- Ready-queue, memory-slot and per-process Gantt visualisations
- Starvation and convoy-effect detection with alert banners and metrics
- Excel (.xlsx) import that reads every worksheet and every process row (headers can sit
  below title rows); rows that cannot be scheduled are reported instead of silently dropped
- The imported workbook plus any processes added by hand is the only workload, and every
  calculation runs on that data
- "Download workbook" exports the current input (imported + added processes) together with
  CT / TAT / WT / RT results; the exported file can be imported again
- Finished-run summary shows the Gantt chart alongside the metrics, and "Download PDF"
  produces a report with the input table, Gantt chart, summary calculations and results
- Live workbook preview in the import panel, updated on import and after each manual add
- Keyboard shortcuts and dark/light themes

## Run

```bash
pip install -r requirements.txt
python backend/app.py
```

Open <http://127.0.0.1:5000> and upload a workbook (or use the sample sheet) to load a workload.

Shortcuts: `Space` step · `P` play/pause · `R` reset · `T` theme toggle · `Esc` close summary.

## Layout

```
backend/app.py        Flask API + static hosting
backend/simulator.py  Scheduling engine, workload loading, metrics
frontend/index.html   Single-page UI markup
frontend/style.css    Vibrant dark/light design system
frontend/app.js       Rendering, controls, API client
```