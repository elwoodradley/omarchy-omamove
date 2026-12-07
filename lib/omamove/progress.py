"""Live progress in the terminal: one bar for a transfer, and a small board for several downloads at once.

On anything that is not a terminal these print plain finished lines and nothing else.
"""

import re
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import util
from .util import paint

SPIN = "⠋⠙⠹⠸⠼⠴⠦⠧⠇⠏"
GIT_STEP = re.compile(rb"(Receiving objects|Resolving deltas|Updating files):\s+(\d+)%")
GIT_RATE = re.compile(rb"\|\s*([\d.]+ [KMG]iB/s)")
GIT_SIZE = re.compile(rb",\s*([\d.]+ [KMG]iB)\s*\|")


def bar(fraction, width):
    """━━━━━━━╸──────  filled part in the accent colour, the rest dim."""
    fraction = min(1.0, max(0.0, fraction))
    full = int(fraction * width)
    if full >= width:
        return paint("━" * width, "accent")
    return paint("━" * full + "╸", "accent") + paint("─" * (width - full - 1), "dim")


def columns():
    return max(40, min(100, shutil.get_terminal_size((80, 24)).columns))


def mib(n):
    return f"{n / 1048576:.1f} MB"


def transfer(label):
    """A callback(done, total) that draws one line: label, bar, percent, size."""
    def show(done, total):
        if not util.TTY:
            return
        total = max(1, total)
        width = max(10, columns() - len(label) - 34)
        end = "\n" if done >= total else ""
        sys.stdout.write(f"\r\033[K  {label} {bar(done / total, width)} {100 * done // total:3d}%  {mib(done)} of {mib(total)}{end}")
        sys.stdout.flush()
    return show


class Board:
    """A few lines that redraw in place, with finished lines scrolling away above them."""

    def __init__(self, title, total):
        self.title, self.total = title, total
        self.active = {}            # name -> {"pct": 0..100, "note": str}
        self.done = 0
        self.lock = threading.Lock()
        self._drawn = 0
        self._tick = 0
        self._stop = threading.Event()
        self._thread = None

    def __enter__(self):
        if util.TTY:
            sys.stdout.write("\033[?25l")
            self._thread = threading.Thread(target=self._loop, daemon=True)
            self._thread.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        if self._thread:
            self._thread.join()
        with self.lock:
            self._erase()
            if util.TTY:
                sys.stdout.write("\033[?25h")
            sys.stdout.flush()

    def start(self, name):
        with self.lock:
            self.active[name] = {"pct": 0, "note": "connecting"}

    def update(self, name, pct, note):
        with self.lock:
            if name in self.active:
                self.active[name] = {"pct": pct, "note": note}

    def finish(self, name, ok, note=""):
        """Move one item out of the live part and print its final line."""
        with self.lock:
            self.active.pop(name, None)
            self.done += 1
            self._erase()
            mark = paint("  ✓ ", "green") if ok else paint("  ✗ ", "red")
            sys.stdout.write(mark + util.clean(name) + (paint(f"  {note}", "dim") if note else "") + "\n")
            self._draw()

    def _erase(self):
        if self._drawn and util.TTY:
            sys.stdout.write(f"\033[{self._drawn}A\033[J")
        self._drawn = 0

    def _draw(self):
        if not util.TTY:
            sys.stdout.flush()
            return
        cols = columns()
        name_w = min(28, max([len(n) for n in self.active] + [8]))
        lines = []
        for name, st in self.active.items():
            spin = paint(SPIN[self._tick % len(SPIN)], "accent")
            width = max(8, cols - name_w - 30)
            lines.append(f"  {spin} {name[:name_w]:<{name_w}}  {bar(st['pct'] / 100, width)} {st['pct']:3d}%  {paint(st['note'][:14], 'dim')}")
        share = (self.done + sum(st["pct"] for st in self.active.values()) / 100) / max(1, self.total)
        count = f"{self.done} of {self.total}"
        lines.append(f"  {paint(self.title, 'bold')}  {bar(share, max(10, cols - len(self.title) - len(count) - 8))}  {count}")
        sys.stdout.write("\n".join(lines) + "\n")
        sys.stdout.flush()
        self._drawn = len(lines)

    def _loop(self):
        while not self._stop.wait(0.09):
            with self.lock:
                self._tick += 1
                self._erase()
                self._draw()


def _clone(board, name, url, dest, timeout):
    """One shallow git clone, reporting git's own progress to the board. Returns True when it worked."""
    board.start(name)
    try:
        p = subprocess.Popen(["git", "clone", "--progress", "--depth", "1", "--", url, str(dest)],
                             stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, env=util._env())
    except OSError:
        board.finish(name, False, "git is not available")
        return False
    killer = threading.Timer(timeout, p.kill)
    killer.start()
    size, speed, buf = "", "downloading", b""
    try:
        while True:
            chunk = p.stderr.read1(4096)
            if not chunk:
                break
            buf = (buf + chunk)[-600:]
            last = re.split(rb"[\r\n]", buf)[-2:] if b"\r" in buf or b"\n" in buf else [buf]
            for line in last:
                m = GIT_STEP.search(line)
                if not m:
                    continue
                step, pct = m.group(1), int(m.group(2))
                rate, sz = GIT_RATE.search(line), GIT_SIZE.search(line)
                if sz:
                    size = sz.group(1).decode().replace("iB", "B")
                if rate:
                    speed = rate.group(1).decode().replace("iB", "B")
                if step == b"Receiving objects":
                    board.update(name, pct * 9 // 10, speed)
                else:
                    board.update(name, 90 + pct // 10, "unpacking")
        ok = p.wait() == 0
    finally:
        killer.cancel()
        if p.poll() is None:
            p.kill()
    if not ok:
        shutil.rmtree(dest, ignore_errors=True)        # a half-fetched theme would look installed next time
    board.finish(name, ok, size if ok else "could not be downloaded")
    return ok


def clone_all(title, jobs, workers=3, timeout=900):
    """jobs: [(name, url, dest)]. Fetches a few at a time. Returns {name: ok}."""
    results = {}
    with Board(title, len(jobs)) as board, ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {name: pool.submit(_clone, board, name, url, dest, timeout) for name, url, dest in jobs}
        try:
            for name, f in futures.items():
                results[name] = f.result()
        except KeyboardInterrupt:
            for f in futures.values():
                f.cancel()
            raise
    return results
