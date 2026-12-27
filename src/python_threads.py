# ---- Python programs with several threads, such as web servers ----
#
# The signal that samples a program only ever runs in its main thread. So a second thread looks at
# the others: how much CPU time each one has used, and which line it is on. Then it times that
# thread's lines for a moment, the same way as in the main thread.

THREAD_BASIC_INFO = 3  # what macOS calls the part of thread_info that has the CPU time


class MacThreadInfo(ctypes.Structure):
    _fields_ = [(name, ctypes.c_int) for name in (
        "user_seconds", "user_microseconds", "system_seconds", "system_microseconds",
        "cpu_usage", "policy", "run_state", "flags", "suspend_count", "sleep_time")]


def thread_cpu_nanoseconds(ident):
    """CPU time one running thread has used, or None if it cannot be read."""
    if sys.platform != "darwin":
        try:
            return time.clock_gettime_ns(time.pthread_getcpuclockid(ident))
        except (OSError, OverflowError):
            return None
    library = ctypes.CDLL(None)
    library.pthread_mach_thread_np.argtypes = [ctypes.c_void_p]
    library.pthread_mach_thread_np.restype = ctypes.c_uint
    info = MacThreadInfo()
    count = ctypes.c_uint(ctypes.sizeof(info) // ctypes.sizeof(ctypes.c_int))
    failed = library.thread_info(library.pthread_mach_thread_np(ident), THREAD_BASIC_INFO,
                                 ctypes.byref(info), ctypes.byref(count))
    if failed:
        return None
    seconds = info.user_seconds + info.system_seconds
    microseconds = info.user_microseconds + info.system_microseconds
    return seconds * 1_000_000_000 + microseconds * 1000


class ThreadState:
    """What is known about one thread other than the main one."""

    def __init__(self, line_timer):
        self.line_timer = line_timer
        self.cpu_used = 0  # nanoseconds, when it was last charged
        self.sampled_seconds = 0.0


class ThreadSampler:
    """Charges the CPU time of the other threads to the lines they run."""

    def __init__(self, paths, meter):
        self.paths = paths
        self.meter = meter
        self.states = {}  # by thread ident, only threads that started while measuring
        self.lock = threading.RLock()
        self.is_finished = threading.Event()
        self.watcher = threading.Thread(target=self._watch, daemon=True)
        self.has_threads = False
        timing_check = LineTimer(paths, lambda: None)
        self.overhead = timing_check.overhead
        self.this_thread = threading.local()  # tells a new thread from an ended one with its ident

    def start(self):
        if sys.gettrace() is None:
            # Gives each new thread a tracer. Without one, its lines cannot be timed later.
            threading.settrace(self._on_call)

    def stop(self):
        threading.settrace(None)
        self.is_finished.set()
        if self.watcher.ident is not None:
            self.watcher.join()
        with self.lock:
            for ident, state in self.states.items():
                if state.line_timer.active:
                    state.line_timer.finish_early()

    def _on_call(self, frame, event, argument):
        """Runs in the other threads, at every call. Does next to nothing unless timing is on."""
        ident = threading.get_ident()
        # By number: asking threading which thread this is, while one is ending, makes it up anew.
        if ident == self.watcher.ident:
            sys.settrace(None)
            return None
        state = self.states.get(ident)
        if state is None or not hasattr(self.this_thread, "is_known"):
            self.this_thread.is_known = True
            if self.is_finished.is_set():
                sys.settrace(None)
                return None
            self.has_threads = True
            line_timer = LineTimer(self.paths, lambda: self._charge_timed(ident),
                                   overhead=self.overhead)
            with self.lock:
                if state is not None and state.line_timer.active:
                    state.line_timer.finish_early()
                self.states[ident] = ThreadState(line_timer)
                # Only now, as even an idle watcher uses CPU time that would count as the program's.
                if self.watcher.ident is None:
                    self.watcher.start()
            return None
        if state.line_timer.active:
            return state.line_timer._on_call(frame, event, argument)
        return None

    def _watch(self):
        while not self.is_finished.wait(THREAD_SAMPLE_SECONDS):
            with self.lock:
                for ident, state in list(self.states.items()):
                    # Read anew for each thread, as starting a timing gives others time to move.
                    self._look_at(ident, state, sys._current_frames().get(ident))

    def _look_at(self, ident, state, frame):
        if frame is None:
            if state.line_timer.active:
                state.line_timer.finish_early()  # the thread ended while being timed
            return
        used = thread_cpu_nanoseconds(ident)
        if used is None:
            return
        if state.line_timer.active:
            if used - state.cpu_used > MOST_CPU_WHILE_TIMING_NANOSECONDS:
                state.line_timer.finish_early()  # one long call gives no lines to time
            return
        seconds = (used - state.cpu_used) / 1e9
        if seconds < THREAD_SAMPLE_SECONDS:
            return
        state.cpu_used = used
        self.meter.total += seconds
        repo_frame = self.paths.nearest_frame(frame)
        if repo_frame is None:
            return
        state.sampled_seconds = seconds
        state.line_timer.start(repo_frame, LINE_TIMING_NANOSECONDS, cpu_used=used,
                               clock=time.thread_time_ns)

    def _charge_timed(self, ident):
        state = self.states[ident]
        with self.lock:
            self.meter.charge_timed(state.line_timer, state.sampled_seconds)
            used = thread_cpu_nanoseconds(ident)
            if used is not None:
                state.cpu_used = used  # leaves out the time spent on timing
