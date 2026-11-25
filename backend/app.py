"""Flask REST API server wrapping the Process Lifecycle & CPU Scheduling Simulator."""

from __future__ import annotations

import io
import traceback
from pathlib import Path

from flask import Flask, jsonify, request
from simulator import SimError, Simulator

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
sim.load_preset("lifecycle")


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


@app.route("/api/preset", methods=["POST"])
def api_preset():
    data = request.get_json(force=True, silent=True) or {}
    preset_id = data.get("preset_id")
    if not preset_id:
        return jsonify({"error": "preset_id is required"}), 400
    return _handle(sim.load_preset, preset_id)


@app.route("/api/process/add", methods=["POST"])
def api_process_add():
    data = request.get_json(force=True, silent=True) or {}
    try:
        name = data["name"]
        arrival = int(data["arrival"])
        burst = int(data["burst"])
    except (KeyError, TypeError, ValueError) as exc:
        return jsonify({"error": f"Invalid or missing field: {exc}"}), 400
    io_interval = int(data.get("io_interval", 0))
    io_duration = int(data.get("io_duration", 0))
    pid = data.get("pid") or None
    return _handle(sim.add_process, name, arrival, burst, io_interval, io_duration, pid)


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


@app.route("/api/process/io", methods=["POST"])
def api_process_io():
    data = request.get_json(force=True, silent=True) or {}
    pid = data.get("pid")
    if not pid:
        return jsonify({"error": "pid is required"}), 400
    try:
        duration = int(data["duration"])
    except (KeyError, TypeError, ValueError):
        return jsonify({"error": "duration must be an integer"}), 400
    return _handle(sim.force_io, pid, duration)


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
        ws = wb.active

        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            return jsonify({"error": "The uploaded file is empty"}), 400

        # --- Parse header row (case-insensitive) ---
        header = [str(c).strip().lower() if c is not None else "" for c in rows[0]]

        def _col(candidates):
            for name in candidates:
                if name in header:
                    return header.index(name)
            return None

        col_pid = _col(["pid", "process id", "process", "id"])
        col_name = _col(["name", "process name"])
        col_arrival = _col(["arrival", "arrival time", "at"])
        col_burst = _col(["burst", "burst time", "cpu burst", "bt"])
        col_io_interval = _col(["io_interval", "io interval", "i/o interval", "io after"])
        col_io_duration = _col(["io_duration", "io duration", "i/o duration"])

        if col_arrival is None or col_burst is None:
            return jsonify({"error": "Sheet must have at least 'arrival' and 'burst' columns"}), 400

        def _pid_text(value) -> str:
            if value is None:
                return ""
            if isinstance(value, float) and value.is_integer():
                return str(int(value))
            if isinstance(value, int):
                return str(value)
            return str(value).strip()

        jobs = []
        imported_processes = []

        for row in rows[1:]:
            # Skip completely empty rows
            if all(c is None for c in row):
                continue

            def _get(col):
                return row[col] if col is not None and col < len(row) else None

            pid_val = _pid_text(_get(col_pid))
            name_val = str(_get(col_name)).strip() if _get(col_name) is not None else "Process"

            try:
                arrival_val = int(float(_get(col_arrival))) if _get(col_arrival) is not None else 0
                burst_val = int(float(_get(col_burst))) if _get(col_burst) is not None else 1
            except (TypeError, ValueError):
                continue  # Skip malformed rows

            io_interval_val = 0
            io_duration_val = 0
            try:
                if _get(col_io_interval) is not None:
                    io_interval_val = int(float(_get(col_io_interval)))
                if _get(col_io_duration) is not None:
                    io_duration_val = int(float(_get(col_io_duration)))
            except (TypeError, ValueError):
                pass

            job = {
                "pid": pid_val,
                "name": name_val,
                "arrival": arrival_val,
                "burst": burst_val,
                "io_interval": io_interval_val,
                "io_duration": io_duration_val,
            }
            jobs.append(job)
            imported_processes.append(job.copy())

        if not jobs:
            return jsonify({"error": "No valid process rows found in the spreadsheet"}), 400

        sim._load_jobs(jobs)
        sim.scenario_id = "custom"
        snap = sim.snapshot()
        snap["importedProcesses"] = imported_processes
        return jsonify(snap)

    except SimError as exc:
        return jsonify({"error": str(exc)}), 400
    except Exception:
        traceback.print_exc()
        return jsonify({"error": "Internal error"}), 500


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    app.run(debug=True, port=5000)
