"""Runs solve() in a separate, long-lived process with a hard deadline.

Why a process and not a thread:
- a solve that hangs or runs past its time limit can be killed; a thread cannot be stopped,
  and it would keep eating the 4 CPUs during the next calls;
- if a solve uses too much memory (the container has 6 GB), the kernel kills the child and the
  HTTP server survives: the call becomes a decline instead of every later call failing.
The process is reused between calls (CP-SAT and the data stay imported) and restarted only after a
kill or a crash.
"""

from __future__ import annotations

import multiprocessing as mp
import sys
import threading
import traceback


def _worker_main(conn, repo: str) -> None:
    """Child process: import solve() once, then answer (rules, db_path, time_limit_s) requests."""
    sys.path.insert(0, repo)
    from solver import solve  # noqa: E402  (the Solver role's module)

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
    def __init__(self, repo: str):
        self.repo = repo
        self.context = mp.get_context("spawn")  # a clean interpreter, safe next to the server's threads
        self.process = None
        self.conn = None
        self.lock = threading.Lock()  # one solve at a time: CP-SAT already uses all CPUs

    def start(self) -> None:
        if self.process is not None and self.process.is_alive():
            return
        parent, child = self.context.Pipe()
        self.process = self.context.Process(target=_worker_main, args=(child, self.repo), daemon=True)
        self.process.start()
        child.close()
        self.conn = parent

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
            try:
                self.conn.send((rules, db_path, time_limit_s))
                if not self.conn.poll(hard_timeout_s):
                    self.stop()
                    raise SolveTimeout(f"no plan within {hard_timeout_s:.0f} seconds")
                kind, value = self.conn.recv()
            except (EOFError, OSError, BrokenPipeError) as error:
                self.stop()
                raise RuntimeError(f"the solver process stopped ({type(error).__name__})") from error
            if kind != "ok":
                raise RuntimeError(value)
            return value
