def is_server_waiting_for_work(frame):
    """A server with no request to answer is not slow, so that time is not worth reporting.

    True for the servers that come with Python, which Flask and Django use to develop with.
    """
    if frame is None or os.path.basename(frame.f_code.co_filename) != "selectors.py":
        return False
    caller = frame.f_back
    return caller is not None and caller.f_code.co_name == "serve_forever"


class WaitWatcher:
    """Notes where the main thread waits, for example on a network, a database or a sleep.

    A second thread looks at the main one every few milliseconds. It does not interrupt it, as a
    signal would. Time counts as waiting only while the whole program is hardly using the CPU.
    """

    def __init__(self, paths):
        self.paths = paths
        self.seconds_by_line = defaultdict(float)
        self.is_finished = threading.Event()
        self.main_thread = threading.get_ident()
        self.thread = threading.Thread(target=self._watch, daemon=True)

    def start(self):
        self.thread.start()

    def stop(self):
        self.is_finished.set()
        self.thread.join()

    def _watch(self):
        clock, cpu = time.perf_counter(), time.process_time()
        line = None
        while not self.is_finished.wait(WAIT_SAMPLE_SECONDS):
            now, cpu_now = time.perf_counter(), time.process_time()
            elapsed, used = now - clock, cpu_now - cpu
            clock, cpu = now, cpu_now
            frame = sys._current_frames().get(self.main_thread)
            if is_server_waiting_for_work(frame):
                line = None
                continue
            frame = self.paths.nearest_frame(frame)
            previous, line = line, None
            if frame is not None and frame.f_lineno:
                filename, line_number = line_of(frame)
                line = (self.paths.lookup(filename), line_number)
            # On the same line both times, so that a line that only just began is not blamed.
            if line is not None and line == previous and used < MOSTLY_WAITING * elapsed:
                self.seconds_by_line[line] += elapsed - used

    def report(self, root):
        return waiting_report(root, self.seconds_by_line)


def waiting_report(root, seconds_by_line):
    """The lines that waited, longest first. None if there was too little waiting to matter."""
    total = sum(seconds_by_line.values())
    if total < WAITING_WORTH_REPORTING:
        return None
    lines = []
    ordered = sorted(seconds_by_line.items(), key=lambda item: -item[1])
    for (path, number), seconds in ordered[:LINES_AFTER_COMPARE]:
        try:
            with open(os.path.join(root, path), encoding="utf-8", errors="replace") as source:
                code = split_lines(source.read())[number - 1].strip()
        except (OSError, IndexError):
            continue
        lines.append({"path": path, "line": number, "seconds": seconds, "code": code})
    return {"total": total, "lines": lines}
