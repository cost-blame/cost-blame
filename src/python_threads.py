# ---- Python programs with several threads, such as web servers ----
#
# The signal that samples a program only ever runs in its main thread. So a second thread looks at
# the others: how much CPU time each one has used, and which line it is on.
#
# Their lines are not timed one by one, as the main thread's are. That takes a tracer, and Python
# runs a thread with a tracer on far slower, which would be counted as the program's own cost.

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


class ThreadSampler:
    """Charges the CPU time of the other threads to the lines they run."""

    def __init__(self, paths, meter):
        self.paths = paths
        self.meter = meter
        self.cpu_used = {}  # nanoseconds at the last look, of each thread started while measuring
        self.lock = threading.RLock()
        self.is_finished = threading.Event()
        self.watcher = threading.Thread(target=self._watch, daemon=True)
        self.watcher_seconds = 0.0  # CPU time looking took, which is not the program's
        self.has_threads = False

    def start(self):
        if sys.gettrace() is None:
            threading.settrace(self._on_new_thread)

    def stop(self):
        threading.settrace(None)
        self.is_finished.set()
        if self.watcher.ident is not None:
            self.watcher.join()
            sys.setswitchinterval(self.switch_interval)

    def _on_new_thread(self, _frame, _event, _argument):
        """Runs once in each new thread, only to learn that it exists."""
        sys.settrace(None)  # left on, it would slow the thread down
        ident = threading.get_ident()
        # By number: asking threading which thread this is, while one is ending, makes it up anew.
        if ident == self.watcher.ident or self.is_finished.is_set():
            return None
        self.has_threads = True
        with self.lock:
            self.cpu_used[ident] = 0
            # Only now, as even an idle watcher uses CPU time that would count as the program's.
            if self.watcher.ident is None:
                # A thread is seen where it last gave up its turn. With short turns that is close
                # to any line, not mostly the ones that hand it over, such as hashing.
                self.switch_interval = sys.getswitchinterval()
                sys.setswitchinterval(THREAD_SWITCH_SECONDS)
                self.watcher.start()
        return None

    def _watch(self):
        while not self.is_finished.wait(THREAD_SAMPLE_SECONDS):
            with self.lock:
                for ident in list(self.cpu_used):
                    # Read anew for each thread, as charging one gives others time to move.
                    self._look_at(ident, sys._current_frames().get(ident))
            self.watcher_seconds = time.thread_time()

    def _look_at(self, ident, frame):
        if frame is None:
            del self.cpu_used[ident]  # the thread has ended
            return
        used = thread_cpu_nanoseconds(ident)
        if used is None:
            return
        seconds = (used - self.cpu_used[ident]) / 1e9
        if seconds < THREAD_SAMPLE_SECONDS:
            return
        self.cpu_used[ident] = used
        self.meter.total += seconds
        repo_frame = self.paths.nearest_frame(frame)
        self.meter.note_sample(frame, repo_frame, seconds)
        if repo_frame is not None:
            self.meter._charge(line_of(repo_frame), seconds)
