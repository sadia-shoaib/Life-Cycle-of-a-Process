"""PDF report builder: input table, Gantt chart, summary calculations, results."""

from __future__ import annotations

import io
import re
from typing import Any, Optional
from xml.sax.saxutils import escape as _xml_escape

from reportlab.graphics.shapes import Drawing, Line, Rect, String
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.platypus import CondPageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

_MARGIN = 36
_CONTENT_W = A4[0] - 2 * _MARGIN

_HEX_RE = re.compile(r"^#([0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")

_STATE_COLORS = {
    "NEW": "#60a5fa",
    "READY": "#fbbf24",
    "RUNNING": "#34d399",
    "WAITING": "#fb923c",
    "SUSPENDED": "#c084fc",
    "TERMINATED": "#fb7185",
    "DISPATCHING": "#facc15",
    "FUTURE": "#e2e8f0",
}
_CS_HEX = "#facc15"
_IDLE_HEX = "#e2e8f0"
_MUTED_HEX = "#64748b"
_GRID_HEX = "#cbd5e1"
_HEADER_HEX = "#1f2937"
_BAND_HEX = "#f3f6fb"


def _hex(value: Any, fallback: str = "#64748b") -> str:
    text = str(value or "").strip()
    if not _HEX_RE.match(text):
        text = fallback
    raw = text.lstrip("#")
    if len(raw) == 3:
        raw = "".join(ch * 2 for ch in raw)
    return "#" + raw.lower()


def _color(value: Any, fallback: str = "#64748b") -> colors.Color:
    return colors.HexColor(_hex(value, fallback))


def _ink_for(bg_hex: str) -> colors.Color:
    raw = _hex(bg_hex).lstrip("#")
    r, g, b = (int(raw[i : i + 2], 16) for i in (0, 2, 4))
    luminance = 0.299 * r + 0.587 * g + 0.114 * b
    return colors.HexColor("#0b1220") if luminance > 150 else colors.white


def _num(value: Any, digits: int = 2) -> str:
    if value is None:
        return "—"
    try:
        number = float(value)
    except (TypeError, ValueError):
        return "—"
    if number.is_integer():
        return str(int(number))
    return f"{number:.{digits}f}"


def _int(value: Any) -> str:
    if value is None:
        return "—"
    try:
        return str(int(round(float(value))))
    except (TypeError, ValueError):
        return "—"


def _cell(value: Any) -> str:
    if value is None:
        return "—"
    return str(value)


def _summary_rows(metrics: dict) -> list[tuple[str, str]]:
    m = metrics or {}
    return [
        ("Elapsed time", _int(m.get("elapsed"))),
        ("CPU utilisation (busy)", f"{_num(m.get('utilization'), 1)}%"),
        ("Useful CPU utilisation", f"{_num(m.get('usefulUtilization'), 1)}%"),
        ("Throughput", f"{_num(m.get('throughput'), 3)} / tick"),
        ("Context switches", _int(m.get("contextSwitches"))),
        ("Idle time", _int(m.get("idle"))),
        ("Overhead time", _int(m.get("overheadTime"))),
        ("Convoy time", _int(m.get("convoyTime"))),
        ("Avg completion", _num(m.get("avgCompletion"), 2)),
        ("Avg wait (TAT - BT)", _num(m.get("avgWait"), 2)),
        ("Avg turnaround", _num(m.get("avgTurnaround"), 2)),
        ("Avg response", _num(m.get("avgResponse"), 2)),
        ("Completed", _int(m.get("completed"))),
        ("Killed", _int(m.get("killed"))),
        ("Starved", _int(m.get("starvedCount"))),
    ]


def _tick_step(total: int, track_w: float) -> int:
    if total <= 24:
        step = 2
    elif total <= 60:
        step = 5
    elif total <= 150:
        step = 10
    elif total <= 400:
        step = 25
    else:
        step = 50
    while step > 1 and total / step > track_w / 30.0:
        step *= 2
    return step


def _gantt_drawing(gantt: list, lanes: list, elapsed: Any, width: float) -> Drawing:
    gantt = gantt or []
    lanes = lanes or []

    label_w = 46.0
    track_x = label_w
    track_w = max(width - label_w, 80.0)
    total = max(int(elapsed or 0), 1)
    for seg in gantt:
        total = max(total, int(seg.get("end") or 0))
    for lane in lanes:
        for seg in lane.get("segments") or []:
            total = max(total, int(seg.get("end") or 0))
    unit = track_w / total

    cpu_h = 16.0
    axis_gap = 15.0
    lane_h = 9.0
    lane_gap = 2.5
    legend_h = 18.0
    pad_top = 2.0
    max_lanes = 24

    active_lanes = []
    for lane in lanes:
        segs = [
            seg
            for seg in (lane.get("segments") or [])
            if seg.get("state") and seg.get("state") != "FUTURE"
        ]
        if segs:
            active_lanes.append((lane, segs))
    shown = active_lanes[:max_lanes]
    hidden = len(active_lanes) - len(shown)
    footer_h = 12.0 if hidden else 0.0

    height = (
        pad_top
        + cpu_h
        + axis_gap
        + len(shown) * (lane_h + lane_gap)
        + footer_h
        + legend_h
        + 4.0
    )
    d = Drawing(width, height)

    def rect(x: float, top: float, w: float, h: float, fill: str, stroke: Optional[str] = None) -> None:
        d.add(
            Rect(
                x,
                height - top - h,
                w,
                h,
                fillColor=_color(fill),
                strokeColor=_color(stroke) if stroke else None,
                strokeWidth=0.4 if stroke else 0,
            )
        )

    def line(x1: float, y1_top: float, x2: float, y2_top: float, stroke: str, w: float = 0.5) -> None:
        d.add(
            Line(
                x1,
                height - y1_top,
                x2,
                height - y2_top,
                strokeColor=_color(stroke),
                strokeWidth=w,
            )
        )

    def centered(text: str, x: float, top: float, h: float, size: float, fill: Any, font: str = "Helvetica-Bold") -> None:
        d.add(
            String(
                x,
                height - top - h / 2.0 - size * 0.35,
                text,
                textAnchor="middle",
                fontSize=size,
                fontName=font,
                fillColor=_color(fill) if isinstance(fill, str) else fill,
            )
        )

    # CPU row
    cpu_top = pad_top
    d.add(
        String(
            0,
            height - cpu_top - cpu_h / 2.0 - 6.5 * 0.35,
            "CPU",
            fontSize=6.5,
            fontName="Helvetica-Bold",
            fillColor=colors.HexColor("#0891b2"),
        )
    )
    rect(track_x, cpu_top, track_w, cpu_h, "#f8fafc", _GRID_HEX)

    for seg in gantt:
        start = float(seg.get("start") or 0)
        end = float(seg.get("end") or 0)
        if end <= start:
            continue
        x = track_x + start * unit
        w = max((end - start) * unit, 0.8)
        if x + w > track_x + track_w:
            w = max(track_x + track_w - x, 0.8)
        kind = seg.get("kind")
        if kind == "idle":
            rect(x, cpu_top, w, cpu_h, _IDLE_HEX)
            continue
        if kind == "overhead":
            fill = _CS_HEX
            label = "CS" if w >= 11 else ""
        else:
            fill = _hex(seg.get("color"), "#34d399")
            pid = str(seg.get("pid") or "")
            label = pid if w >= len(pid) * 3.4 + 3 else ""
        rect(x, cpu_top, w, cpu_h, fill)
        if label:
            centered(label, x + w / 2.0, cpu_top, cpu_h, 6.0, _ink_for(fill))

    # Time axis
    axis_top = cpu_top + cpu_h + 2.0
    line(track_x, axis_top, track_x + track_w, axis_top, "#94a3b8")
    step = _tick_step(total, track_w)
    tick = 0
    while tick <= total:
        x = track_x + tick * unit
        line(x, axis_top, x, axis_top + 3.0, "#94a3b8")
        anchor = "end" if x > track_x + track_w - 7 else "middle"
        d.add(
            String(
                x,
                height - axis_top - 10.5,
                str(tick),
                textAnchor=anchor,
                fontSize=5.6,
                fontName="Helvetica",
                fillColor=_color(_MUTED_HEX),
            )
        )
        tick += step

    # Per-process lanes
    lane_top = cpu_top + cpu_h + axis_gap
    for idx, (lane, segs) in enumerate(shown):
        top = lane_top + idx * (lane_h + lane_gap)
        rect(track_x, top, track_w, lane_h, "#f1f5f9")
        label = str(lane.get("pid") or "")[:9]
        d.add(
            String(
                0,
                height - top - lane_h / 2.0 - 5.8 * 0.35,
                label,
                fontSize=5.8,
                fontName="Helvetica-Bold",
                fillColor=_color("#334155"),
            )
        )
        for seg in segs:
            state = str(seg.get("state") or "")
            start = float(seg.get("start") or 0)
            end = float(seg.get("end") or 0)
            if end <= start:
                continue
            x = track_x + start * unit
            w = max((end - start) * unit, 0.7)
            if x + w > track_x + track_w:
                w = max(track_x + track_w - x, 0.7)
            fill = _hex(lane.get("color"), "#34d399") if state == "RUNNING" else _STATE_COLORS.get(state, "#cbd5e1")
            rect(x, top, w, lane_h, fill)

    cursor_top = lane_top + len(shown) * (lane_h + lane_gap)
    if hidden:
        d.add(
            String(
                track_x,
                height - cursor_top - 5.8 * 0.35,
                f"+{hidden} more process lane(s) - see the results table",
                fontSize=5.8,
                fontName="Helvetica",
                fillColor=_color(_MUTED_HEX),
            )
        )

    # Legend
    legend_top = cursor_top + footer_h + 5.0
    legend_y = height - legend_top - 7.0
    items = [
        ("Idle", _IDLE_HEX),
        ("CS", _CS_HEX),
        ("New", _STATE_COLORS["NEW"]),
        ("Ready", _STATE_COLORS["READY"]),
        ("Running", _STATE_COLORS["RUNNING"]),
        ("Waiting", _STATE_COLORS["WAITING"]),
        ("Suspended", _STATE_COLORS["SUSPENDED"]),
        ("Terminated", _STATE_COLORS["TERMINATED"]),
    ]
    lx = 0.0
    for text, fill in items:
        d.add(Rect(lx, legend_y, 7, 7, fillColor=_color(fill), strokeColor=None, strokeWidth=0))
        d.add(
            String(
                lx + 9.5,
                legend_y + 0.8,
                text,
                fontSize=5.8,
                fontName="Helvetica",
                fillColor=_color("#475569"),
            )
        )
        lx += 9.5 + len(text) * 3.05 + 11.0

    return d


def _table(data: list[list[str]], widths: list[float], font_size: float = 8.5) -> Table:
    table = Table(data, colWidths=widths, repeatRows=1)
    table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), _color(_HEADER_HEX)),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("FONTNAME", (0, 1), (-1, -1), "Helvetica"),
                ("FONTSIZE", (0, 0), (-1, -1), font_size),
                ("ROWBACKGROUNDS", (0, 1), (-1, -1), [colors.white, _color(_BAND_HEX)]),
                ("GRID", (0, 0), (-1, -1), 0.4, _color(_GRID_HEX)),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 3.5),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
                ("LEFTPADDING", (0, 0), (-1, -1), 5),
                ("RIGHTPADDING", (0, 0), (-1, -1), 5),
            ]
        )
    )
    return table


def _summary_table(metrics: dict) -> Table:
    rows = _summary_rows(metrics)
    data: list[list[str]] = []
    for i in range(0, len(rows), 2):
        left = rows[i]
        right = rows[i + 1] if i + 1 < len(rows) else ("", "")
        data.append([left[0], left[1], right[0], right[1]])
    table = Table(data, colWidths=[168, 94, 168, 93])
    table.setStyle(
        TableStyle(
            [
                ("FONTSIZE", (0, 0), (-1, -1), 8.2),
                ("FONTNAME", (0, 0), (-1, -1), "Helvetica"),
                ("TEXTCOLOR", (0, 0), (-1, -1), _color("#475569")),
                ("BACKGROUND", (0, 0), (0, -1), _color("#f1f5f9")),
                ("BACKGROUND", (2, 0), (2, -1), _color("#f1f5f9")),
                ("FONTNAME", (1, 0), (1, -1), "Helvetica-Bold"),
                ("FONTNAME", (3, 0), (3, -1), "Helvetica-Bold"),
                ("TEXTCOLOR", (1, 0), (1, -1), _color("#0f172a")),
                ("TEXTCOLOR", (3, 0), (3, -1), _color("#0f172a")),
                ("GRID", (0, 0), (-1, -1), 0.4, _color(_GRID_HEX)),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    return table


def _footer(canvas, doc) -> None:
    canvas.saveState()
    canvas.setFont("Helvetica", 7)
    canvas.setFillColor(_color(_MUTED_HEX))
    canvas.drawString(_MARGIN, 20, "Process Lifecycle & CPU Scheduling Simulator")
    canvas.drawRightString(A4[0] - _MARGIN, 20, f"Page {doc.page}")
    canvas.restoreState()


def build_pdf_report(
    config: dict,
    elapsed: Any,
    workload: list[dict],
    results: list[dict],
    metrics: dict,
    gantt: list[dict],
    lanes: list[dict],
) -> bytes:
    """Return the simulation report as PDF bytes."""
    buffer = io.BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=_MARGIN,
        rightMargin=_MARGIN,
        topMargin=_MARGIN,
        bottomMargin=44,
        title="Simulation report",
        author="Process Lifecycle & CPU Scheduling Simulator",
    )

    base = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "ReportTitle",
        parent=base["Title"],
        fontName="Helvetica-Bold",
        fontSize=17,
        leading=21,
        textColor=_color("#0f172a"),
        alignment=0,
        spaceAfter=3,
    )
    sub_style = ParagraphStyle(
        "ReportSub",
        parent=base["Normal"],
        fontName="Helvetica",
        fontSize=8.5,
        leading=12,
        textColor=_color("#475569"),
        spaceAfter=6,
    )
    h2_style = ParagraphStyle(
        "ReportH2",
        parent=base["Heading2"],
        fontName="Helvetica-Bold",
        fontSize=11,
        leading=14,
        textColor=_color("#0f172a"),
        spaceBefore=11,
        spaceAfter=5,
    )
    note_style = ParagraphStyle(
        "ReportNote",
        parent=base["Normal"],
        fontName="Helvetica-Oblique",
        fontSize=7.4,
        leading=10,
        textColor=_color(_MUTED_HEX),
        spaceAfter=3,
    )

    cfg = config or {}
    algorithm = str(cfg.get("algorithm") or "FCFS")
    overhead_enabled = bool(cfg.get("overheadEnabled"))
    parts = [
        f"{algorithm} scheduling",
        f"quantum {cfg.get('quantum', '—')}",
        f"overhead {'on' if overhead_enabled else 'off'} ({cfg.get('overhead', 0)} tick(s))",
        f"degree of multiprogramming {cfg.get('degree', '—')}",
        f"{len(workload or [])} process(es)",
        f"elapsed {_int(elapsed)} tick(s)",
    ]

    story: list[Any] = [
        Paragraph("Process Lifecycle &amp; CPU Scheduling Simulator - Report", title_style),
        Paragraph(" · ".join(parts), sub_style),
    ]

    # 1. Input table (the workbook being scheduled)
    story.append(Paragraph("Input table (Excel workbook used)", h2_style))
    input_data = [["PID", "Name", "Arrival", "Burst"]]
    for job in workload or []:
        input_data.append(
            [
                _cell(job.get("pid")),
                _cell(job.get("name")),
                _cell(job.get("arrival")),
                _cell(job.get("burst")),
            ]
        )
    story.append(_table(input_data, [80, 223, 110, 110]))

    # 2. Gantt chart
    has_timeline = bool(gantt) or any(
        seg.get("state") and seg.get("state") != "FUTURE"
        for lane in (lanes or [])
        for seg in (lane.get("segments") or [])
    )
    if has_timeline:
        drawing = _gantt_drawing(gantt, lanes, elapsed, _CONTENT_W)
        story.append(CondPageBreak(drawing.height + 52))
        story.append(Paragraph("Gantt chart", h2_style))
        story.append(drawing)
        story.append(Spacer(1, 4))
        story.append(
            Paragraph(
                "Top row: CPU timeline (PID while running, CS = context-switch overhead, shaded = idle). "
                "Rows below: each process's state over time.",
                note_style,
            )
        )
    else:
        story.append(Paragraph("Gantt chart", h2_style))
        story.append(Paragraph("No timeline recorded yet. Step or play the simulation, then download again.", note_style))

    # 3. Summary calculations
    summary_table = _summary_table(metrics or {})
    _, summary_h = summary_table.wrap(_CONTENT_W, 10000)
    story.append(CondPageBreak(summary_h + 44))
    story.append(Paragraph("Summary calculations", h2_style))
    story.append(summary_table)

    # 4. Per-process results
    if results:
        cell_style = ParagraphStyle(
            "ReportCell",
            parent=base["Normal"],
            fontName="Helvetica",
            fontSize=8,
            leading=9.6,
            textColor=_color("#0f172a"),
        )

        def _para(value: Any) -> Paragraph:
            return Paragraph(_xml_escape(_cell(value)), cell_style)

        story.append(CondPageBreak(160))
        story.append(Paragraph("Per-process results (CT / TAT / WT / RT)", h2_style))
        result_data = [
            ["PID", "Name", "Arrival", "Burst", "CT", "TAT", "WT", "RT", "State"]
        ]
        for row in results:
            result_data.append(
                [
                    _para(row.get("pid")),
                    _para(row.get("name")),
                    _int(row.get("arrival")),
                    _int(row.get("burst")),
                    _int(row.get("completion")),
                    _int(row.get("turnaround")),
                    _int(row.get("wait")),
                    _int(row.get("response")),
                    _para(row.get("state")),
                ]
            )
        story.append(_table(result_data, [58, 122, 46, 44, 50, 50, 44, 48, 61], font_size=8.0))
        story.append(Spacer(1, 4))
        story.append(
            Paragraph(
                "CT = completion time · TAT = CT - AT · WT = TAT - BT · RT = first start - AT. "
                "Dashes mark values that are not available yet (future, killed or unfinished).",
                note_style,
            )
        )

    doc.build(story, onFirstPage=_footer, onLaterPages=_footer)
    return buffer.getvalue()
