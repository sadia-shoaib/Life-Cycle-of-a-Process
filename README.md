# Process Lifecycle & CPU Scheduling Simulator

An interactive, discrete-time OS simulator that visualises the process state cycle
(Future → New → Ready → Running → Waiting / Suspended → Terminated) with a Python
backend and a vanilla HTML/CSS/JS frontend.

## Features

- All process states, live counts and animated transitions on an SVG diagram
- Long-term (degree of multiprogramming), short-term (FCFS / SJF / RR) and
  medium-term (suspend / resume / auto-swap) schedulers
- Round Robin time quantum and scheduling overhead (on by default) are adjustable
- Add processes at runtime, kill from any state (including Waiting), suspend,
  resume, preempt and force I/O
- Ready-queue, memory-slot and per-process Gantt visualisations
- Starvation and convoy-effect detection with alert banners and metrics
- Excel (.xlsx) import with a preview table (`frontend/sample_processes.xlsx`)
- Five built-in scenarios, keyboard shortcuts and dark/light themes

## Run

```bash
pip install -r requirements.txt
python backend/app.py
```

Open <http://127.0.0.1:5000>. The server boots into the "Full lifecycle" scenario.

Shortcuts: `Space` step · `P` play/pause · `R` reset · `T` theme toggle · `Esc` close summary.

## Layout

```
backend/app.py        Flask API + static hosting
backend/simulator.py  Scheduling engine, scenarios, metrics
frontend/index.html   Single-page UI markup
frontend/style.css    Vibrant dark/light design system
frontend/app.js       Rendering, controls, API client
```