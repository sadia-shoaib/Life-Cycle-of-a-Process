"""Flask REST API server wrapping the Process Lifecycle & CPU Scheduling Simulator."""

from __future__ import annotations

import io
import traceback
from pathlib import Path

from flask import Flask, jsonify, request
from simulator import WORKLOAD_LIMIT, SimError, Simulator

try:
    from flask_cors import CORS
    _has_cors_ext = True
except ImportError:
    _has_cors_ext = False

try:
    import openpyxl
    _has_openpyxl = True
except ImportError:
    _has_openpyxl = False

try:
    import reportlab  # noqa: F401
    _has_reportlab = True
except ImportError:
    _has_reportlab = False

# ---------------------------------------------------------------------------
# App & CORS setup
# ---------------------------------------------------------------------------

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

app = Flask(__name__, static_folder=str(FRONTEND_DIR), static_url_path="/static")

if _has_cors_ext:
    CORS(app)


@app.route("/", methods=["GET"])
def index():
    """Serve the single-page simulator UI."""
    return app.send_static_file("index.html")


@app.after_request
def _add_cors_headers(response):
    """Fallback CORS headers when flask-cors is not installed."""
    response.headers["Access-Control-Allow-Origin"] = "*"
    response.headers["Access-Control-Allow-Methods"] = "GET, POST, OPTIONS"
    response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization"
    return response


@app.route("/", defaults={"path": ""}, methods=["OPTIONS"])
@app.route("/<path:path>", methods=["OPTIONS"])
def _options_handler(path):
    """Handle pre-flight CORS requests."""
    return jsonify({}), 200


# ---------------------------------------------------------------------------
# Global simulator instance
# ---------------------------------------------------------------------------

sim = Simulator()


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _snap():
    """Return the current simulator snapshot as a JSON response."""
    return jsonify(sim.snapshot())


def _handle(fn, *args, **kwargs):
    """Call fn(*args, **kwargs), catch SimError → 400, other → 500."""
    try:
        fn(*args, **kwargs)
        return _snap()
    except SimError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception:
        traceback.print_exc()
        return jsonify({"error": "Internal error"}), 500


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@app.route("/api/snapshot", methods=["GET"])
def api_snapshot():
    try:
        return _snap()
    except SimError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception:
        traceback.print_exc()
        return jsonify({"error": "Internal error"}), 500


@app.route("/api/step", methods=["POST"])
def api_step():
    return _handle(sim.step)


@app.route("/api/step/auto", methods=["POST"])
def api_step_auto():
    try:
        count = int(request.args.get("count", 1))
    except (TypeError, ValueError):
        return jsonify({"error": "count must be an integer"}), 400
    count = max(1, min(count, 100))
    try:
        for _ in range(count):
            sim.step()
        return _snap()
    except SimError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception:
        traceback.print_exc()
        return jsonify({"error": "Internal error"}), 500


@app.route("/api/reset", methods=["POST"])
def api_reset():
    return _handle(sim.reset)


@app.route("/api/configure", methods=["POST"])
def api_configure():
    data = request.get_json(force=True, silent=True) or {}
    allowed = {
        "algorithm", "quantum", "overhead_enabled", "overhead",
        "degree", "starvation_threshold", "auto_swap",
    }
    kwargs = {k: v for k, v in data.items() if k in allowed}
    return _handle(sim.configure, **kwargs)


@app.route("/api/process/add", methods=["POST"])
def api_process_add():
    data = request.get_json(force=True, silent=True) or {}
    try:
        name = data["name"]
        arrival = int(data["arrival"])
        burst = int(data["burst"])
    except (KeyError, TypeError, ValueError) as exc:
        return jsonify({"error": f"Invalid or missing field: {exc}"}), 400
    pid = data.get("pid") or None
    return _handle(sim.add_process, name, arrival, burst, pid)


@app.route("/api/process/kill", methods=["POST"])
def api_process_kill():
    data = request.get_json(force=True, silent=True) or {}
    pid = data.get("pid")
    if not pid:
        return jsonify({"error": "pid is required"}), 400
    return _handle(sim.kill, pid)


@app.route("/api/process/suspend", methods=["POST"])
def api_process_suspend():
    data = request.get_json(force=True, silent=True) or {}
    pid = data.get("pid")
    if not pid:
        return jsonify({"error": "pid is required"}), 400
    return _handle(sim.suspend, pid)


@app.route("/api/process/resume", methods=["POST"])
def api_process_resume():
    data = request.get_json(force=True, silent=True) or {}
    pid = data.get("pid")
    if not pid:
        return jsonify({"error": "pid is required"}), 400
    return _handle(sim.resume, pid)


@app.route("/api/process/preempt", methods=["POST"])
def api_process_preempt():
    data = request.get_json(force=True, silent=True) or {}
    pid = data.get("pid")
    if not pid:
        return jsonify({"error": "pid is required"}), 400
    return _handle(sim.preempt, pid)


@app.route("/api/process/wait", methods=["POST"])
def api_process_wait():
    data = request.get_json(force=True, silent=True) or {}
    pid = data.get("pid")
    if not pid:
        return jsonify({"error": "pid is required"}), 400
    ticks = data.get("ticks", 3)
    return _handle(sim.wait, pid, ticks)


@app.route("/api/import", methods=["POST"])
def api_import():
    if not _has_openpyxl:
        return jsonify({"error": "openpyxl is not installed on this server"}), 500

    if "file" not in request.files:
        return jsonify({"error": "No file part in the request (expected field 'file')"}), 400

    file = request.files["file"]
    if not file.filename:
        return jsonify({"error": "No file selected"}), 400

    try:
        file_bytes = file.read()
        wb = openpyxl.load_workbook(io.BytesIO(file_bytes), data_only=True)

        def _header_map(values):
            header = [str(c).strip().lower() if c is not None else "" for c in values]

            def col(candidates):
                for name in candidates:
                    if name in header:
                        return header.index(name)
                return None

            return {
                "pid": col(["pid", "process id", "process", "id"]),
                "name": col(["name", "process name"]),
                "arrival": col(["arrival", "arrival time", "at"]),
                "burst": col(["burst", "burst time", "cpu burst", "bt"]),
            }

        def _pid_text(value) -> str:
            if value is None:
                return ""
            if isinstance(value, float) and value.is_integer():
                return str(int(value))
            if isinstance(value, int):
                return str(value)
            return str(value).strip()

        jobs = []
        skipped = []
        sheets_used = []
        taken: set[str] = set()
        limit_hit = False

        for ws in wb.worksheets:
            rows = list(ws.iter_rows(values_only=True))
            header_idx = None
            cols = None
            for idx, values in enumerate(rows[:15]):
                candidate = _header_map(values)
                if candidate["arrival"] is not None and candidate["burst"] is not None:
                    header_idx, cols = idx, candidate
                    break

            if header_idx is None:
                continue

            sheets_used.append(ws.title)

            summary_words = {"average", "avg", "total", "sum", "mean"}

            for offset, row in enumerate(rows[header_idx + 1 :], start=header_idx + 2):
                if all(c is None for c in row):
                    continue

                def _get(key):
                    col = cols[key]
                    return row[col] if col is not None and col < len(row) else None

                labels = [
                    _pid_text(_get("pid")),
                    str(_get("name") or ""),
                    str(row[0]) if row else "",
                ]
                if any(
                    text.strip().lower().strip(" .:") in summary_words
                    for text in labels
                ):
                    skipped.append(
                        {"sheet": ws.title, "row": offset, "reason": "summary row, not a process"}
                    )
                    continue

                arrival_raw = _get("arrival")
                burst_raw = _get("burst")
                if arrival_raw is None or burst_raw is None:
                    skipped.append(
                        {"sheet": ws.title, "row": offset, "reason": "missing arrival or burst"}
                    )
                    continue

                try:
                    arrival_val = int(float(arrival_raw))
                    burst_val = int(float(burst_raw))
                except (TypeError, ValueError):
                    skipped.append(
                        {"sheet": ws.title, "row": offset, "reason": "arrival/burst must be numbers"}
                    )
                    continue

                raw_job = {
                    "pid": _pid_text(_get("pid")),
                    "name": str(_get("name")).strip() if _get("name") is not None else "Process",
                    "arrival": arrival_val,
                    "burst": burst_val,
                }
                if len(jobs) >= WORKLOAD_LIMIT:
                    limit_hit = True
                    continue
                try:
                    job = sim._normalize_job(raw_job, taken)
                except SimError as exc:
                    skipped.append({"sheet": ws.title, "row": offset, "reason": str(exc)})
                    continue
                jobs.append(job)

        if not jobs:
            detail = "; ".join(
                f"{s['sheet']}!{s['row']}: {s['reason']}" if s["row"] else f"{s['sheet']}: {s['reason']}"
                for s in skipped[:4]
            )
            message = "No valid process rows found in the spreadsheet"
            return jsonify({"error": f"{message}. {detail}" if detail else message}), 400

        if limit_hit:
            skipped.append(
                {
                    "sheet": ", ".join(sheets_used),
                    "row": None,
                    "reason": f"only the first {WORKLOAD_LIMIT} processes were loaded",
                }
            )

        sim._load_jobs(jobs)
        sim.scenario_id = "custom"
        snap = sim.snapshot()
        snap["importedProcesses"] = jobs
        snap["importSkipped"] = skipped
        snap["importSheets"] = sheets_used
        return jsonify(snap)

    except SimError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception:
        traceback.print_exc()
        return jsonify({"error": "Internal error"}), 500


@app.route("/api/workbook", methods=["GET"])
def api_workbook():
    """Build and download the current workbook (imported + manually added)."""
    if not _has_openpyxl:
        return jsonify({"error": "openpyxl is not installed on this server"}), 500
    if not sim.workload:
        return jsonify({"error": "No workbook yet. Import a sheet or add a process first."}), 400

    try:
        from openpyxl.styles import Font, PatternFill
        from flask import send_file

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "processes"
        headers = [
            "PID", "Name", "Arrival", "Burst",
            "State", "Completion", "Turnaround", "Wait", "Response",
        ]
        ws.append(headers)

        by_pid = {p.pid: p for p in sim.processes}
        for job in sim.workload:
            proc = by_pid.get(job["pid"])
            ws.append(
                [
                    job["pid"],
                    job["name"],
                    job["arrival"],
                    job["burst"],
                    proc.state.title() if proc else "Future",
                    proc.completion if proc else None,
                    proc.turnaround if proc else None,
                    sim._wt(proc) if proc else None,
                    proc.response if proc else None,
                ]
            )

        fill = PatternFill("solid", fgColor="1F2937")
        for cell in ws[1]:
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = fill
        ws.freeze_panes = "A2"
        for column, width in zip("ABCDEFGHI", (10, 18, 10, 10, 14, 12, 12, 10, 10)):
            ws.column_dimensions[column].width = width

        stream = io.BytesIO()
        wb.save(stream)
        stream.seek(0)
        return send_file(
            stream,
            as_attachment=True,
            download_name="process_workbook.xlsx",
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )
    except Exception:
        traceback.print_exc()
        return jsonify({"error": "Could not build the workbook"}), 500


@app.route("/api/report.pdf", methods=["GET"])
def api_report_pdf():
    """Build and download the simulation report (inputs, Gantt, summary, results)."""
    if not _has_reportlab:
        return jsonify({"error": "reportlab is not installed on this server"}), 500
    if not sim.workload:
        return jsonify({"error": "No workbook yet. Import a sheet or add a process first."}), 400

    try:
        from flask import send_file
        from pdf_report import build_pdf_report

        snap = sim.snapshot()
        by_pid = {p.pid: p for p in sim.processes}
        results = []
        for job in sim.workload:
            proc = by_pid.get(job["pid"])
            results.append(
                {
                    "pid": job["pid"],
                    "name": job["name"],
                    "arrival": job["arrival"],
                    "burst": job["burst"],
                    "state": proc.state.title() if proc else "Future",
                    "completion": proc.completion if proc else None,
                    "turnaround": proc.turnaround if proc else None,
                    "wait": sim._wt(proc) if proc else None,
                    "response": proc.response if proc else None,
                }
            )

        pdf_bytes = build_pdf_report(
            snap["config"],
            snap["time"],
            snap["workbook"],
            results,
            snap["metrics"],
            snap["gantt"],
            snap["lanes"],
        )
        return send_file(
            io.BytesIO(pdf_bytes),
            as_attachment=True,
            download_name="simulation_report.pdf",
            mimetype="application/pdf",
        )
    except Exception:
        traceback.print_exc()
        return jsonify({"error": "Could not build the PDF report"}), 500


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    app.run(debug=True, port=5000)
