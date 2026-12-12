"""Runs solve() in a separate, long-lived process with a hard deadline.

Why a process and not a thread:
- a solve that hangs or runs past its time limit can be killed; a thread cannot be stopped,
  and it would keep eating the 4 CPUs during the next calls;
- if a solve uses too much memory (the container has 6 GB), the kernel kills the child and the
  HTTP server survives: the call becomes a decline instead of every later call failing.
The process is reused between calls (CP-SAT and the data stay imported) and restarted only after a
kill or a crash.

Which solve() the child imports (SOLVER=real|stub, and the stub if the real one fails to import) is decided by
solver_loader.load() inside the child; its first message to the server is ("loaded", label).
"""

from __future__ import annotations

import multiprocessing as mp
import sys
import threading
import time
import traceback
from pathlib import Path

SERVICE_DIR = str(Path(__file__).resolve().parent)


def _worker_main(conn, repo: str, which: str) -> None:
    """Child process: import solve() once, then answer (rules, db_path, time_limit_s) requests."""
    sys.path.insert(0, SERVICE_DIR)
    import solver_loader  # noqa: E402  (service/solver_loader.py)
    solve, label = solver_loader.load(which, repo, SERVICE_DIR)
    conn.send(("loaded", label))

    while True:
        try:
            request = conn.recv()
        except EOFError:
            return
        if request is None:
            return
        rules, db_path, time_limit_s = request
        try:
            conn.send(("ok", solve(rules, db_path, time_limit_s)))
        except BaseException as error:  # noqa: BLE001  (report everything, never die silently)
            traceback.print_exc()
            conn.send(("error", f"{type(error).__name__}: {error}"))


class SolveTimeout(Exception):
    pass


class SolverProcess:
    def __init__(self, repo: str, which: str | None = None):
        self.repo = repo
        self.which = which      # "real" | "stub"; None = read SOLVER when the process starts
        self.context = mp.get_context("spawn")  # a clean interpreter, safe next to the server's threads
        self.process = None
        self.conn = None
        self.label = None       # what the child loaded, from its ("loaded", label) message
        self.lock = threading.Lock()  # one solve at a time: CP-SAT already uses all CPUs

    def start(self) -> None:
        if self.process is not None and self.process.is_alive():
            return
        import solver_loader  # service/ is on sys.path in the server and the tests
        which = self.which or solver_loader.choice()
        parent, child = self.context.Pipe()
        self.process = self.context.Process(target=_worker_main, args=(child, self.repo, which), daemon=True)
        self.process.start()
        child.close()
        self.conn = parent
        self.label = None

    def _wait_loaded(self, timeout_s: float) -> bool:
        """Read the child's ("loaded", label) message if it has not been read yet. False on timeout."""
        if self.label is not None:
            return True
        if not self.conn.poll(max(0.0, timeout_s)):
            return False
        kind, value = self.conn.recv()
        self.label = value if kind == "loaded" else f"? ({kind})"
        return True

    def describe(self, wait_s: float = 60.0) -> str:
        """One line for the startup log: which solver answers (waits for the child's import)."""
        with self.lock:
            self.start()
            started = time.monotonic()
            try:
                if not self._wait_loaded(wait_s):
                    return f"Solver: still importing after {wait_s:.0f} s"
            except (EOFError, OSError) as error:
                self.stop()
                return f"Solver: the worker process stopped while importing ({type(error).__name__})"
            return f"Solver: {self.label} (ready in {time.monotonic() - started:.1f} s)"

    def stop(self) -> None:
        if self.process is not None:
            self.process.kill()
            self.process.join(5)
        self.process, self.conn = None, None

    def solve(self, rules: list[dict], db_path: str, time_limit_s: float, hard_timeout_s: float) -> dict:
        """solve() in the child. Raises SolveTimeout after hard_timeout_s (the child is killed),
        RuntimeError if solve() raised or the child died."""
        with self.lock:
            self.start()
            deadline = time.monotonic() + hard_timeout_s
            try:
                if not self._wait_loaded(hard_timeout_s):  # the import counts against the same deadline
                    self.stop()
                    raise SolveTimeout(f"the solver did not load within {hard_timeout_s:.0f} seconds")
                self.conn.send((rules, db_path, time_limit_s))
                if not self.conn.poll(max(0.0, deadline - time.monotonic())):
                    self.stop()
                    raise SolveTimeout(f"no plan within {hard_timeout_s:.0f} seconds")
                kind, value = self.conn.recv()
            except (EOFError, OSError, BrokenPipeError) as error:
                self.stop()
                raise RuntimeError(f"the solver process stopped ({type(error).__name__})") from error
            if kind != "ok":
                raise RuntimeError(value)
            return value
