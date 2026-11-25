"""Discrete-time process lifecycle and CPU scheduling simulator.

Each call to ``step`` advances one time unit. The long-term scheduler runs at
the start of the unit (New → Ready, limited by the degree of multiprogramming).
The short-term scheduler then picks a Ready process (FCFS, SJF, or Round Robin).
If scheduling overhead is enabled, that decision costs context-switch time
before the process executes. The medium-term scheduler suspends and resumes
processes, which frees or consumes a memory slot.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional


class SimError(Exception):
    pass


COLORS = [
    "#3DDCFF",
    "#3DFF8A",
    "#FFE14A",
    "#FF8A3D",
    "#C084FC",
    "#FF6B8A",
    "#7C9BFF",
    "#4ADE80",
    "#F472B6",
    "#FACC15",
    "#22D3EE",
    "#A78BFA",
]

ALGORITHMS = ("FCFS", "SJF", "RR")

PRESETS = {
    "lifecycle": {
        "title": "Full lifecycle",
        "blurb": (
            "Degree of multiprogramming is 2, so Indexer stays in New until a memory slot frees. "
            "Downloader blocks for I/O. Suspend or kill it from Waiting and the long-term scheduler "
            "can admit the next job. Context-switch overhead is on."
        ),
        "config": {
            "algorithm": "FCFS",
            "quantum": 2,
            "overhead_enabled": True,
            "overhead": 1,
            "degree": 2,
            "starvation_threshold": 18,
            "auto_swap": False,
        },
        "jobs": [
            {"pid": "P1", "name": "Compiler", "arrival": 0, "burst": 5, "io_interval": 0, "io_duration": 0},
            {"pid": "P2", "name": "Downloader", "arrival": 0, "burst": 6, "io_interval": 2, "io_duration": 4},
            {"pid": "P3", "name": "Indexer", "arrival": 0, "burst": 4, "io_interval": 0, "io_duration": 0},
            {"pid": "P4", "name": "Logger", "arrival": 4, "burst": 3, "io_interval": 0, "io_duration": 0},
        ],
    },
    "convoy": {
        "title": "Convoy effect",
        "blurb": (
            "FCFS runs Batch first because it reached the Ready queue ahead of the short jobs. "
            "Those short jobs sit behind one long CPU burst — the convoy effect. Overhead is off "
            "so the wait you see is pure queueing."
        ),
        "config": {
            "algorithm": "FCFS",
            "quantum": 2,
            "overhead_enabled": False,
            "overhead": 1,
            "degree": 8,
            "starvation_threshold": 40,
            "auto_swap": False,
        },
        "jobs": [
            {"pid": "P1", "name": "Batch", "arrival": 0, "burst": 14, "io_interval": 0, "io_duration": 0},
            {"pid": "P2", "name": "Click", "arrival": 0, "burst": 2, "io_interval": 0, "io_duration": 0},
            {"pid": "P3", "name": "Ping", "arrival": 0, "burst": 2, "io_interval": 0, "io_duration": 0},
            {"pid": "P4", "name": "Save", "arrival": 1, "burst": 1, "io_interval": 0, "io_duration": 0},
            {"pid": "P5", "name": "Sync", "arrival": 2, "burst": 2, "io_interval": 0, "io_duration": 0},
        ],
    },
    "starvation": {
        "title": "SJF starvation",
        "blurb": (
            "SJF always prefers a remaining burst of 2 over Long Job. A new short job arrives as "
            "the previous one finishes, so Long Job stays in Ready. When its wait crosses the "
            "threshold, the simulator flags starvation."
        ),
        "config": {
            "algorithm": "SJF",
            "quantum": 2,
            "overhead_enabled": False,
            "overhead": 0,
            "degree": 16,
            "starvation_threshold": 8,
            "auto_swap": False,
        },
        "jobs": [
            {"pid": "L", "name": "Long Job", "arrival": 0, "burst": 24, "io_interval": 0, "io_duration": 0},
        ]
        + [
            {
                "pid": f"S{i}",
                "name": f"Short {i}",
                "arrival": (i - 1) * 2,
                "burst": 2,
                "io_interval": 0,
                "io_duration": 0,
            }
            for i in range(1, 9)
        ],
    },
    "roundrobin": {
        "title": "Round Robin",
        "blurb": (
            "Four equal jobs share the CPU. Quantum is 2 and every dispatch costs 1 time unit of "
            "context-switch overhead. Watch the Ready queue rotate and the striped CS blocks on the Gantt chart."
        ),
        "config": {
            "algorithm": "RR",
            "quantum": 2,
            "overhead_enabled": True,
            "overhead": 1,
            "degree": 8,
            "starvation_threshold": 40,
            "auto_swap": False,
        },
        "jobs": [
            {"pid": "P1", "name": "Alpha", "arrival": 0, "burst": 5, "io_interval": 0, "io_duration": 0},
            {"pid": "P2", "name": "Beta", "arrival": 0, "burst": 5, "io_interval": 0, "io_duration": 0},
            {"pid": "P3", "name": "Gamma", "arrival": 0, "burst": 5, "io_interval": 0, "io_duration": 0},
            {"pid": "P4", "name": "Delta", "arrival": 0, "burst": 5, "io_interval": 0, "io_duration": 0},
        ],
    },
    "schedulers": {
        "title": "Three schedulers",
        "blurb": (
            "Auto swap is on. Reader blocks for I/O and still occupies memory, so Writer sits in New. "
            "On the next time unit the medium-term scheduler swaps Reader out, then the long-term "
            "scheduler admits Writer and the short-term scheduler dispatches the CPU."
        ),
        "config": {
            "algorithm": "FCFS",
            "quantum": 2,
            "overhead_enabled": False,
            "overhead": 1,
            "degree": 2,
            "starvation_threshold": 30,
            "auto_swap": True,
        },
        "jobs": [
            {"pid": "P1", "name": "Reader", "arrival": 0, "burst": 4, "io_interval": 2, "io_duration": 6},
            {"pid": "P2", "name": "Editor", "arrival": 0, "burst": 5, "io_interval": 0, "io_duration": 0},
            {"pid": "P3", "name": "Writer", "arrival": 1, "burst": 3, "io_interval": 0, "io_duration": 0},
            {"pid": "P4", "name": "Backup", "arrival": 2, "burst": 3, "io_interval": 0, "io_duration": 0},
        ],
    },
}


@dataclass
class Process:
    pid: str
    name: str
    arrival: int
    burst: int
    io_interval: int = 0
    io_duration: int = 0
    seq: int = 0
    color: str = "#3DDCFF"
    state: str = "FUTURE"
    remaining: int = 0
    wait_time: int = 0
    io_wait: int = 0
    job_wait: int = 0
    cs_wait: int = 0
    response: Optional[int] = None
    completion: Optional[int] = None
    turnaround: Optional[int] = None
    cpu_since_io: int = 0
    io_remaining: int = 0
    quantum_used: int = 0
    resume_to: str = "READY"
    starved: bool = False
    starvation_logged: bool = False
    killed: bool = False
    lanes: list = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.remaining <= 0:
            self.remaining = self.burst


class Simulator:
    def __init__(self) -> None:
        self.algorithm = "FCFS"
        self.quantum = 2
        self.overhead_enabled = True
        self.overhead = 1
        self.degree = 2
        self.starvation_threshold = 18
        self.auto_swap = False
        self.scenario_id = "lifecycle"
        self.workload: list[dict] = []
        self._boot()
        self.load_preset("lifecycle")

    def _boot(self) -> None:
        self.time = 0
        self.processes: list[Process] = []
        self.future: list[Process] = []
        self.new: list[Process] = []
        self.ready: list[Process] = []
        self.waiting: list[Process] = []
        self.suspended: list[Process] = []
        self.terminated: list[Process] = []
        self.running: Optional[Process] = None
        self.pending: Optional[Process] = None
        self.cs_remaining = 0
        self.events: list[dict] = []
        self.tick_log: list[dict] = []
        self.tick_transitions: list[dict] = []
        self.gantt: list[dict] = []
        self.context_switches = 0
        self.cpu_busy = 0
        self.idle_time = 0
        self.overhead_time = 0
        self.convoy_time = 0
        self.convoy_active = False
        self.convoy_text = ""
        self.admission_blocked = False
        self.was_idle = False
        self._seq = 0

    def load_preset(self, preset_id: str) -> None:
        if preset_id not in PRESETS:
            raise SimError(f"Unknown scenario '{preset_id}'.")
        preset = PRESETS[preset_id]
        self.scenario_id = preset_id
        self.configure(**preset["config"], _silent=True)
        self._load_jobs(preset["jobs"])

    def reset(self) -> None:
        self._load_jobs(self.workload)

    def configure(self, _silent: bool = False, **kw) -> None:
        if "algorithm" in kw and kw["algorithm"] is not None:
            alg = str(kw["algorithm"]).upper()
            if alg not in ALGORITHMS:
                raise SimError("Algorithm must be FCFS, SJF, or RR.")
            if alg != self.algorithm and self.running is not None:
                self.running.quantum_used = 0
            self.algorithm = alg
        if "quantum" in kw and kw["quantum"] is not None:
            quantum = int(kw["quantum"])
            if quantum < 1 or quantum > 50:
                raise SimError("Time quantum must be between 1 and 50.")
            self.quantum = quantum
        if "overhead_enabled" in kw and kw["overhead_enabled"] is not None:
            self.overhead_enabled = bool(kw["overhead_enabled"])
        if "overhead" in kw and kw["overhead"] is not None:
            overhead = int(kw["overhead"])
            if overhead < 0 or overhead > 20:
                raise SimError("Scheduling overhead must be between 0 and 20.")
            self.overhead = overhead
        if "degree" in kw and kw["degree"] is not None:
            degree = int(kw["degree"])
            if degree < 1 or degree > 16:
                raise SimError("Degree of multiprogramming must be between 1 and 16.")
            self.degree = degree
        if "starvation_threshold" in kw and kw["starvation_threshold"] is not None:
            threshold = int(kw["starvation_threshold"])
            if threshold < 1 or threshold > 200:
                raise SimError("Starvation threshold must be between 1 and 200.")
            self.starvation_threshold = threshold
        if "auto_swap" in kw and kw["auto_swap"] is not None:
            self.auto_swap = bool(kw["auto_swap"])
        if not _silent:
            if self.auto_swap:
                self._auto_swap()
            self._long_term()

    def add_process(
        self,
        name: str,
        arrival: int,
        burst: int,
        io_interval: int = 0,
        io_duration: int = 0,
        pid: Optional[str] = None,
    ) -> Process:
        if len(self.processes) >= 30:
            raise SimError("This simulator holds at most 30 processes.")
        note = ""
        if arrival < self.time:
            arrival = self.time
            note = " Arrival was moved forward to the current time."
        job = self._normalize_job(
            {
                "pid": pid or "",
                "name": name,
                "arrival": arrival,
                "burst": burst,
                "io_interval": io_interval,
                "io_duration": io_duration,
            }
        )
        proc = self._make(job)
        self.processes.append(proc)
        self.workload.append(job)
        if proc.arrival <= self.time:
            proc.state = "NEW"
            self.new.append(proc)
            self._event("info", f"Added {proc.pid} ({proc.name}) to the job queue (New).{note}")
            self._long_term()
        else:
            proc.state = "FUTURE"
            self.future.append(proc)
            self.future.sort(key=lambda p: (p.arrival, p.seq))
            self._event(
                "info",
                f"Added {proc.pid} ({proc.name}). It arrives at t={proc.arrival}.{note}",
            )
        return proc

    def suspend(self, pid: str) -> None:
        proc = self._require(pid)
        self._move_to_suspended(proc, auto=False)
        self._long_term()

    def resume(self, pid: str) -> None:
        proc = self._require(pid)
        if proc.state != "SUSPENDED":
            raise SimError(f"{proc.pid} is not suspended.")
        if self._slots() < 1:
            raise SimError(
                "Cannot resume. Memory is full. Suspend or terminate another in-memory process, "
                "or raise the degree of multiprogramming."
            )
        self.suspended.remove(proc)
        if proc.resume_to == "WAITING" and proc.io_remaining > 0:
            proc.state = "WAITING"
            self.waiting.append(proc)
            self._event(
                "medium",
                f"Medium-term scheduler swapped in {proc.pid} ({proc.name}) → Waiting. "
                f"I/O still has {proc.io_remaining} time unit(s) left. I/O does not progress while suspended.",
                "SUSPENDED",
                "WAITING",
                proc.pid,
            )
        else:
            proc.state = "READY"
            proc.resume_to = "READY"
            proc.cpu_since_io = 0
            self.ready.append(proc)
            self._event(
                "medium",
                f"Medium-term scheduler swapped in {proc.pid} ({proc.name}) → Ready.",
                "SUSPENDED",
                "READY",
                proc.pid,
            )

    def kill(self, pid: str) -> None:
        proc = self._require(pid)
        if proc.state == "TERMINATED":
            raise SimError(f"{proc.pid} is already terminated.")
        old = proc.state
        src = {
            "FUTURE": "NEW",
            "NEW": "NEW",
            "READY": "READY",
            "RUNNING": "RUNNING",
            "WAITING": "WAITING",
            "SUSPENDED": "SUSPENDED",
            "DISPATCHING": "RUNNING",
        }.get(old, "READY")
        self._detach(proc)
        proc.state = "TERMINATED"
        proc.killed = True
        proc.completion = self.time
        proc.turnaround = proc.completion - proc.arrival
        self.terminated.append(proc)
        label = old.replace("DISPATCHING", "context switch").title()
        self._event(
            "exit",
            f"Killed {proc.pid} ({proc.name}) from {label} → Terminated.",
            src,
            "TERMINATED",
            proc.pid,
        )
        self._long_term()

    def preempt(self, pid: str) -> None:
        if self.running is None or self.running.pid != pid:
            raise SimError("Only the running process can be preempted.")
        self._preempt_running("Manual preemption.")

    def force_io(self, pid: str, duration: int) -> None:
        if self.running is None or self.running.pid != pid:
            raise SimError("Only the running process can be sent to Waiting.")
        duration = int(duration)
        if duration < 1 or duration > 50:
            raise SimError("I/O duration must be between 1 and 50.")
        self._block(self.running, duration)

    def step(self) -> None:
        if self.time >= 2000:
            raise SimError("Time limit reached (2000). Reset the simulation.")
        if self.phase() == "finished":
            self.tick_log = [
                {"time": self.time, "kind": "info", "message": "All processes have terminated."}
            ]
            self.tick_transitions = []
            return
        if self.phase() == "stalled":
            self.tick_log = [
                {"time": self.time, "kind": "alert", "message": self.stall_reason()}
            ]
            self.tick_transitions = []
            return

        self.tick_log = []
        self.tick_transitions = []
        self._arrive()
        self._auto_swap()
        self._long_term()

        if self.pending is not None and self.cs_remaining == 0:
            pending = self.pending
            self.pending = None
            self._start_running(pending, edge=False)

        if self.running is None and self.pending is None:
            self._schedule()

        ready_this_tick = list(self.ready)
        waiting_this_tick = list(self.waiting)

        if self.cs_remaining > 0:
            self._record_lanes()
            self._accrue(ready_this_tick)
            self.cs_remaining -= 1
            color = self.pending.color if self.pending else "#FF8A3D"
            pid = self.pending.pid if self.pending else None
            self._mark("overhead", pid, color)
            self.overhead_time += 1
            self.was_idle = False
            self._progress_io(waiting_this_tick)
            self._detect_convoy()
            self.time += 1
            return

        if self.running is not None:
            self._execute()
            self._record_lanes()
            self._accrue(ready_this_tick)
            self._detect_convoy()
            self._cpu_boundary()
            self.was_idle = False
        else:
            self._record_lanes()
            self._accrue(ready_this_tick)
            self._mark("idle", None, None)
            self.idle_time += 1
            self._detect_convoy()
            if not self.was_idle:
                self._event("info", self._idle_message())
            self.was_idle = True

        self._progress_io(waiting_this_tick)
        self.time += 1

    def phase(self) -> str:
        if not self.processes:
            return "live"
        if all(p.state == "TERMINATED" for p in self.processes):
            return "finished"
        if not self._can_progress():
            return "stalled"
        return "live"

    def stall_reason(self) -> str:
        if any(p.state == "SUSPENDED" for p in self.processes):
            return (
                "Runnable work is suspended. Resume a process so the short-term scheduler can continue, "
                "or add a new process."
            )
        return "Simulation cannot advance. Add a process or reset."

    def snapshot(self) -> dict:
        next_pid = None
        if self.pending is not None:
            next_pid = self.pending.pid
        elif self.running is None and self.ready:
            next_pid = self._pick().pid

        finished = [p for p in self.terminated if not p.killed and p.turnaround is not None]
        started = [p for p in self.processes if p.response is not None]

        def avg(values: list[float]) -> Optional[float]:
            if not values:
                return None
            return round(sum(values) / len(values), 2)

        util = round(100 * self.cpu_busy / self.time, 1) if self.time else 0.0
        throughput = round(len(finished) / self.time, 3) if self.time else 0.0
        preset = PRESETS.get(self.scenario_id)
        starving = [
            p.pid
            for p in self.ready
            if p.wait_time >= self.starvation_threshold
        ]
        return {
            "time": self.time,
            "phase": self.phase(),
            "stallReason": self.stall_reason() if self.phase() == "stalled" else "",
            "admissionBlocked": self.admission_blocked and bool(self.new),
            "admissionText": (
                f"Long-term scheduler is holding {len(self.new)} job(s) in New. "
                f"Memory is full ({self._memory_count()}/{self.degree}). "
                "Suspend or kill an in-memory process, or raise the degree."
                if self.admission_blocked and self.new
                else ""
            ),
            "config": {
                "algorithm": self.algorithm,
                "quantum": self.quantum,
                "overheadEnabled": self.overhead_enabled,
                "overhead": self.overhead,
                "degree": self.degree,
                "starvationThreshold": self.starvation_threshold,
                "autoSwap": self.auto_swap,
            },
            "scenario": {
                "id": self.scenario_id,
                "title": preset["title"] if preset else "Custom workload",
                "blurb": preset["blurb"] if preset else "Processes loaded from a file or added by hand.",
            },
            "scenarios": [
                {"id": key, "title": value["title"], "blurb": value["blurb"]}
                for key, value in PRESETS.items()
            ],
            "headline": self.tick_log[-1]["message"] if self.tick_log else "Press Step or Play to start the clock.",
            "tickLog": self.tick_log,
            "transitions": self.tick_transitions,
            "events": self.events[-120:],
            "queues": {
                "future": [self._summary(p) for p in self.future],
                "new": [self._summary(p) for p in self.new],
                "ready": [self._summary(p) for p in self.ready],
                "running": self._summary(self.running) if self.running else None,
                "dispatching": self._summary(self.pending) if self.pending else None,
                "waiting": [self._summary(p) for p in self.waiting],
                "suspended": [self._summary(p) for p in self.suspended],
                "terminated": [self._summary(p) for p in self.terminated],
            },
            "processes": [self._summary(p) for p in self.processes],
            "nextPid": next_pid,
            "gantt": self.gantt,
            "lanes": [
                {
                    "pid": p.pid,
                    "name": p.name,
                    "color": p.color,
                    "segments": p.lanes,
                }
                for p in self.processes
            ],
            "memory": {
                "used": self._memory_count(),
                "degree": self.degree,
                "pids": [
                    {"pid": p.pid, "color": p.color, "state": p.state}
                    for p in self.processes
                    if p.state in ("READY", "RUNNING", "WAITING", "DISPATCHING")
                ],
            },
            "alerts": {
                "convoy": self.convoy_active,
                "convoyText": self.convoy_text if self.convoy_active else "",
                "starving": starving,
                "starvationText": (
                    "Starvation: "
                    + ", ".join(starving)
                    + f" waited at least {self.starvation_threshold} time units in Ready. "
                    "SJF keeps choosing shorter bursts."
                    if starving
                    else ""
                ),
            },
            "metrics": {
                "cpuBusy": self.cpu_busy,
                "idle": self.idle_time,
                "overheadTime": self.overhead_time,
                "contextSwitches": self.context_switches,
                "utilization": util,
                "throughput": throughput,
                "avgWait": avg([p.wait_time for p in finished]),
                "avgTurnaround": avg([p.turnaround for p in finished if p.turnaround is not None]),
                "avgResponse": avg([p.response for p in started if p.response is not None]),
                "completed": len(finished),
                "killed": sum(1 for p in self.terminated if p.killed),
                "starvedCount": sum(1 for p in self.processes if p.starved),
                "convoyTime": self.convoy_time,
            },
        }

    def cpu_segments(self) -> list[tuple]:
        return [
            (seg["start"], seg["end"], seg["kind"], seg["pid"])
            for seg in self.gantt
        ]

    def _load_jobs(self, jobs: list[dict]) -> None:
        if not jobs:
            raise SimError("Load at least one process.")
        if len(jobs) > 30:
            raise SimError("Load at most 30 processes.")
        stored = []
        taken: set[str] = set()
        for job in jobs:
            stored.append(self._normalize_job(job, taken))
        self._boot_keep_config()
        self.workload = stored
        for job in stored:
            proc = self._make(job)
            self.processes.append(proc)
            self.future.append(proc)
        self.future.sort(key=lambda p: (p.arrival, p.seq))
        self._prime()

    def _boot_keep_config(self) -> None:
        kept = (
            self.algorithm,
            self.quantum,
            self.overhead_enabled,
            self.overhead,
            self.degree,
            self.starvation_threshold,
            self.auto_swap,
            self.scenario_id,
        )
        self._boot()
        (
            self.algorithm,
            self.quantum,
            self.overhead_enabled,
            self.overhead,
            self.degree,
            self.starvation_threshold,
            self.auto_swap,
            self.scenario_id,
        ) = kept

    def _prime(self) -> None:
        self.tick_log = []
        self.tick_transitions = []
        self._arrive()
        self._long_term()
        if not self.tick_log:
            self.tick_log.append(
                {
                    "time": 0,
                    "kind": "info",
                    "message": "Time is 0. No process has arrived yet.",
                }
            )

    def _make(self, job: dict) -> Process:
        proc = Process(
            pid=job["pid"],
            name=job["name"],
            arrival=job["arrival"],
            burst=job["burst"],
            io_interval=job["io_interval"],
            io_duration=job["io_duration"],
            seq=self._seq,
            color=COLORS[self._seq % len(COLORS)],
            remaining=job["burst"],
        )
        self._seq += 1
        return proc

    def _normalize_job(self, raw: dict, taken: Optional[set[str]] = None) -> dict:
        try:
            arrival = _whole(raw.get("arrival", 0), "Arrival")
            burst = _whole(raw.get("burst", 0), "Burst")
            io_interval = _whole(raw.get("io_interval", 0) or 0, "I/O interval")
            io_duration = _whole(raw.get("io_duration", 0) or 0, "I/O duration")
        except (TypeError, ValueError) as exc:
            raise SimError(str(exc)) from exc
        if arrival < 0 or arrival > 500:
            raise SimError("Arrival time must be between 0 and 500.")
        if burst < 1 or burst > 200:
            raise SimError("Burst time must be between 1 and 200.")
        if io_interval < 0 or io_duration < 0 or io_interval > 200 or io_duration > 200:
            raise SimError("I/O values must be between 0 and 200.")
        if (io_interval == 0) ^ (io_duration == 0):
            raise SimError("Set both an I/O interval and an I/O duration, or leave both at 0.")
        if taken is None:
            taken = {p.pid for p in self.processes} | {j["pid"] for j in self.workload}
        pid = str(raw.get("pid") or "").strip()
        if pid:
            pid = _clean_pid(pid)
            if pid in taken:
                raise SimError(f"Process ID {pid} already exists.")
        else:
            pid = self._unique_pid(taken)
        taken.add(pid)
        name = _clean_name(raw.get("name") or pid)
        return {
            "pid": pid,
            "name": name,
            "arrival": arrival,
            "burst": burst,
            "io_interval": io_interval,
            "io_duration": io_duration,
        }

    def _unique_pid(self, taken: set[str]) -> str:
        n = 1
        while f"P{n}" in taken:
            n += 1
        return f"P{n}"

    def _require(self, pid: str) -> Process:
        for proc in self.processes:
            if proc.pid == pid:
                return proc
        raise SimError(f"No process named {pid}.")

    def _arrive(self) -> None:
        due = [p for p in self.future if p.arrival <= self.time]
        for proc in due:
            self.future.remove(proc)
            proc.state = "NEW"
            self.new.append(proc)
            self._event(
                "long",
                f"{proc.pid} ({proc.name}) arrived and entered New (job queue).",
            )

    def _long_term(self) -> None:
        while self.new and self._slots() > 0:
            proc = self.new.pop(0)
            proc.state = "READY"
            self.ready.append(proc)
            self._event(
                "long",
                f"Long-term scheduler admitted {proc.pid} ({proc.name}) → Ready. "
                f"Memory {self._memory_count()}/{self.degree}.",
                "NEW",
                "READY",
                proc.pid,
            )
        blocked = bool(self.new) and self._slots() <= 0
        if blocked and not self.admission_blocked:
            self._event(
                "long",
                f"Long-term scheduler held {len(self.new)} job(s) in New. "
                f"Degree of multiprogramming is {self.degree} and memory is full.",
            )
        self.admission_blocked = blocked

    def _auto_swap(self) -> None:
        if not self.auto_swap:
            return
        if self.new and self._slots() <= 0 and self.waiting:
            victim = max(self.waiting, key=lambda p: (p.io_remaining, -p.seq))
            self._move_to_suspended(victim, auto=True)
            return
        if self.suspended and not self.new and self._slots() > 0:
            candidate = min(
                self.suspended,
                key=lambda p: (0 if p.resume_to == "READY" else 1, p.seq),
            )
            self.resume(candidate.pid)

    def _schedule(self) -> None:
        if not self.ready:
            return
        proc = self._pick()
        self.ready.remove(proc)
        self.context_switches += 1
        reason = self._reason(proc)
        if self.overhead_enabled and self.overhead > 0:
            proc.state = "DISPATCHING"
            self.pending = proc
            self.cs_remaining = self.overhead
            self._event(
                "overhead",
                f"Short-term scheduler ({self.algorithm}) selected {proc.pid} ({proc.name}) — {reason}. "
                f"Context switch costs {self.overhead} time unit(s).",
                "READY",
                "RUNNING",
                proc.pid,
            )
        else:
            self._start_running(proc, edge=True, reason=reason)

    def _pick(self) -> Process:
        if self.algorithm == "SJF":
            return min(self.ready, key=lambda p: (p.remaining, p.arrival, p.seq))
        return self.ready[0]

    def _reason(self, proc: Process) -> str:
        if self.algorithm == "SJF":
            return f"shortest remaining burst ({proc.remaining})"
        if self.algorithm == "RR":
            return f"head of the Ready queue, quantum {self.quantum}"
        return "head of the Ready queue (FCFS)"

    def _start_running(self, proc: Process, edge: bool, reason: str = "") -> None:
        proc.state = "RUNNING"
        proc.quantum_used = 0
        self.running = proc
        if proc.response is None:
            proc.response = self.time - proc.arrival
        if edge:
            because = reason or self._reason(proc)
            self._event(
                "short",
                f"Short-term scheduler ({self.algorithm}) dispatched {proc.pid} ({proc.name}) — {because}. "
                f"Remaining burst {proc.remaining}.",
                "READY",
                "RUNNING",
                proc.pid,
            )
        else:
            self._event(
                "short",
                f"{proc.pid} ({proc.name}) is Running after the context switch. Remaining burst {proc.remaining}.",
            )

    def _execute(self) -> None:
        proc = self.running
        assert proc is not None
        proc.remaining -= 1
        proc.cpu_since_io += 1
        proc.quantum_used += 1
        self.cpu_busy += 1
        self._mark("cpu", proc.pid, proc.color)

    def _cpu_boundary(self) -> None:
        proc = self.running
        if proc is None:
            return
        if proc.remaining <= 0:
            self._finish(proc)
            return
        if proc.io_interval > 0 and proc.io_duration > 0 and proc.cpu_since_io >= proc.io_interval:
            self._block(proc, proc.io_duration)
            return
        if self.algorithm == "RR" and proc.quantum_used >= self.quantum:
            if self.ready:
                self._preempt_running("Time quantum expired.")
            else:
                proc.quantum_used = 0

    def _finish(self, proc: Process) -> None:
        self.running = None
        proc.state = "TERMINATED"
        proc.completion = self.time + 1
        proc.turnaround = proc.completion - proc.arrival
        self.terminated.append(proc)
        self._event(
            "exit",
            f"{proc.pid} ({proc.name}) finished → Terminated. "
            f"Turnaround {proc.turnaround}, ready-queue wait {proc.wait_time}.",
            "RUNNING",
            "TERMINATED",
            proc.pid,
        )

    def _block(self, proc: Process, duration: int) -> None:
        self.running = None
        proc.state = "WAITING"
        proc.io_remaining = duration
        proc.cpu_since_io = 0
        self.waiting.append(proc)
        self._event(
            "io",
            f"{proc.pid} ({proc.name}) → Waiting for {duration} time unit(s) of I/O.",
            "RUNNING",
            "WAITING",
            proc.pid,
        )

    def _preempt_running(self, why: str) -> None:
        proc = self.running
        assert proc is not None
        self.running = None
        proc.state = "READY"
        proc.quantum_used = 0
        self.ready.append(proc)
        self._event(
            "short",
            f"Preempted {proc.pid} ({proc.name}). {why} It joins the tail of the Ready queue.",
            "RUNNING",
            "READY",
            proc.pid,
        )

    def _progress_io(self, group: list[Process]) -> None:
        for proc in group:
            if proc.state != "WAITING" or proc not in self.waiting:
                continue
            proc.io_remaining -= 1
            proc.io_wait += 1
            if proc.io_remaining <= 0:
                self.waiting.remove(proc)
                proc.state = "READY"
                proc.cpu_since_io = 0
                self.ready.append(proc)
                self._event(
                    "io",
                    f"I/O complete for {proc.pid} ({proc.name}) → Ready.",
                    "WAITING",
                    "READY",
                    proc.pid,
                )

    def _accrue(self, ready_this_tick: list[Process]) -> None:
        for proc in ready_this_tick:
            if proc.state != "READY":
                continue
            proc.wait_time += 1
            if proc.wait_time >= self.starvation_threshold:
                proc.starved = True
                if not proc.starvation_logged:
                    proc.starvation_logged = True
                    self._event(
                        "alert",
                        f"Starvation: {proc.pid} ({proc.name}) has waited {proc.wait_time} time units in Ready "
                        f"(threshold {self.starvation_threshold}).",
                    )
        for proc in self.new:
            proc.job_wait += 1
        if self.pending is not None and self.pending.state == "DISPATCHING":
            self.pending.cs_wait += 1

    def _detect_convoy(self) -> None:
        shorts: list[Process] = []
        active = False
        if self.algorithm == "FCFS" and self.running is not None and self.running.burst >= 8:
            shorts = [p for p in self.ready if p.burst * 2 <= self.running.burst]
            active = bool(shorts)
        if active and not self.convoy_active:
            detail = ", ".join(f"{p.pid} (burst {p.burst})" for p in shorts)
            self.convoy_text = (
                f"Convoy effect: {self.running.pid} (burst {self.running.burst}) is ahead of {detail}. "
                "FCFS will not preempt the long job, so the short jobs wait."
            )
            self._event("alert", self.convoy_text)
        elif active and self.running is not None:
            detail = ", ".join(f"{p.pid} (burst {p.burst})" for p in shorts)
            self.convoy_text = (
                f"Convoy effect: {self.running.pid} (burst {self.running.burst}) is blocking {detail}."
            )
        elif not active and self.convoy_active:
            self.convoy_text = ""
            self._event("info", "Convoy effect ended.")
        self.convoy_active = active
        if active:
            self.convoy_time += 1

    def _record_lanes(self) -> None:
        for proc in self.processes:
            state = proc.state
            if proc.lanes and proc.lanes[-1]["state"] == state and proc.lanes[-1]["end"] == self.time:
                proc.lanes[-1]["end"] = self.time + 1
            else:
                proc.lanes.append({"state": state, "start": self.time, "end": self.time + 1})

    def _mark(self, kind: str, pid: Optional[str], color: Optional[str]) -> None:
        label = {"overhead": "CS", "idle": "·", "cpu": pid or ""}.get(kind, "")
        seg = {
            "start": self.time,
            "end": self.time + 1,
            "kind": kind,
            "pid": pid,
            "color": color or "#8892b0",
            "label": label,
        }
        if (
            self.gantt
            and self.gantt[-1]["kind"] == kind
            and self.gantt[-1]["pid"] == pid
            and self.gantt[-1]["end"] == seg["start"]
        ):
            self.gantt[-1]["end"] = seg["end"]
        else:
            self.gantt.append(seg)

    def _idle_message(self) -> str:
        if self.waiting and self.future:
            nxt = min(self.future, key=lambda p: (p.arrival, p.seq))
            return (
                f"CPU idle. Processes are in Waiting, and {nxt.pid} arrives at t={nxt.arrival}."
            )
        if self.waiting:
            return "CPU idle while one or more processes are in Waiting."
        if self.future:
            nxt = min(self.future, key=lambda p: (p.arrival, p.seq))
            return f"CPU idle. Next arrival is {nxt.pid} ({nxt.name}) at t={nxt.arrival}."
        if self.new:
            return "CPU idle. Jobs are still in New because memory is full."
        return "CPU idle."

    def _move_to_suspended(self, proc: Process, auto: bool) -> None:
        if proc.state not in ("READY", "RUNNING", "WAITING", "DISPATCHING"):
            raise SimError(f"{proc.pid} is not in memory, so it cannot be suspended.")
        src = {"READY": "READY", "RUNNING": "RUNNING", "WAITING": "WAITING", "DISPATCHING": "RUNNING"}[
            proc.state
        ]
        resume_to = "WAITING" if proc.state == "WAITING" else "READY"
        self._detach(proc)
        proc.state = "SUSPENDED"
        proc.resume_to = resume_to
        self.suspended.append(proc)
        why = "under memory pressure" if auto else "on request"
        back = "Waiting" if resume_to == "WAITING" else "Ready"
        self._event(
            "medium",
            f"Medium-term scheduler suspended {proc.pid} ({proc.name}) {why}. "
            f"Resume will return it to {back}.",
            src,
            "SUSPENDED",
            proc.pid,
        )

    def _detach(self, proc: Process) -> None:
        for queue in (self.future, self.new, self.ready, self.waiting, self.suspended):
            if proc in queue:
                queue.remove(proc)
        if self.running is proc:
            self.running = None
        if self.pending is proc:
            self.pending = None
            self.cs_remaining = 0

    def _memory_count(self) -> int:
        count = len(self.ready) + len(self.waiting)
        if self.running is not None:
            count += 1
        if self.pending is not None:
            count += 1
        return count

    def _slots(self) -> int:
        return self.degree - self._memory_count()

    def _can_progress(self) -> bool:
        if self.running is not None or self.pending is not None or self.cs_remaining > 0:
            return True
        if self.ready or self.waiting or self.future:
            return True
        if self.new and self._slots() > 0:
            return True
        return False

    def _summary(self, proc: Process) -> dict:
        return {
            "pid": proc.pid,
            "name": proc.name,
            "arrival": proc.arrival,
            "burst": proc.burst,
            "remaining": proc.remaining,
            "state": proc.state,
            "wait": proc.wait_time,
            "ioWait": proc.io_wait,
            "jobWait": proc.job_wait,
            "csWait": proc.cs_wait,
            "response": proc.response,
            "turnaround": proc.turnaround,
            "completion": proc.completion,
            "color": proc.color,
            "starved": proc.starved,
            "killed": proc.killed,
            "ioInterval": proc.io_interval,
            "ioDuration": proc.io_duration,
            "ioRemaining": proc.io_remaining,
            "actions": self._actions(proc),
        }

    def _actions(self, proc: Process) -> list[str]:
        actions = []
        if proc.state != "TERMINATED":
            actions.append("kill")
        if proc.state in ("READY", "RUNNING", "WAITING", "DISPATCHING"):
            actions.append("suspend")
        if proc.state == "SUSPENDED":
            actions.append("resume")
        if proc.state == "RUNNING":
            actions.extend(["preempt", "io"])
        return actions

    def _event(self, kind: str, message: str, src: Optional[str] = None, dst: Optional[str] = None, pid: Optional[str] = None) -> None:
        item = {"time": self.time, "kind": kind, "message": message}
        self.events.append(item)
        self.tick_log.append(item)
        if len(self.events) > 500:
            del self.events[:-500]
        if src and dst:
            self.tick_transitions.append({"from": src, "to": dst, "pid": pid})


def _whole(value, field: str) -> int:
    if value is None or value == "":
        return 0
    if isinstance(value, bool):
        raise SimError(f"{field} must be a whole number.")
    if isinstance(value, (int, float)):
        if isinstance(value, float) and not value.is_integer():
            raise SimError(f"{field} must be a whole number.")
        return int(value)
    text = str(value).strip()
    if text == "":
        return 0
    try:
        number = float(text)
    except ValueError as exc:
        raise SimError(f"{field} must be a whole number.") from exc
    if not number.is_integer():
        raise SimError(f"{field} must be a whole number.")
    return int(number)


def _clean_pid(pid: str) -> str:
    import re

    cleaned = re.sub(r"[^A-Za-z0-9_-]", "", pid)[:12]
    if not cleaned:
        raise SimError("Process ID must contain letters or digits.")
    return cleaned


def _clean_name(name) -> str:
    text = " ".join(str(name).replace("<", " ").replace(">", " ").split())
    return text[:32] or "Process"
