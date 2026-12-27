@contextlib.contextmanager
def memray_folder_on_path():
    """Lets Python find memray in cost-blame's own folder, away from the project's packages."""
    folder = memray_folder()
    before = set(sys.modules)
    sys.path.insert(0, folder)
    try:
        yield
    finally:
        sys.path.remove(folder)
        for name in set(sys.modules) - before:
            # The script must get its own copy of anything memray brought along.
            filename = getattr(sys.modules[name], "__file__", None) or ""
            if filename.startswith(folder + os.sep) and name.partition(".")[0] != "memray":
                del sys.modules[name]


def memray_folder():
    python = f"cp{sys.version_info[0]}{sys.version_info[1]}{getattr(sys, 'abiflags', '')}"
    return os.path.join(os.path.expanduser("~"), ".local", "share", "cost-blame",
                        f"memray-{MEMRAY_VERSION}-{python}")


def set_up_memray():
    """Puts memray in cost-blame's own folder. Needs no pip, as many projects do not have it."""
    folder = memray_folder()
    system = {"darwin": "macosx"}.get(sys.platform, "musllinux")
    if platform.libc_ver()[0] == "glibc":
        system = "manylinux"
    wanted = f"-{os.path.basename(folder).rpartition('-')[2]}-{system}"
    files = [line.split() for line in MEMRAY_FILES.split("\n")
             if wanted in line and line.split()[0].endswith("_" + platform.machine())]
    if not files:
        raise OSError("there is no memray for this computer and Python")
    kind, fingerprint = files[0]
    helper_version, helper_fingerprint = MEMRAY_HELPER
    os.makedirs(os.path.dirname(folder), exist_ok=True)
    print("cost-blame: setting up memory measuring (first time only)", file=sys.stderr, flush=True)
    with tempfile.TemporaryDirectory(dir=os.path.dirname(folder)) as unfinished:
        ready = os.path.join(unfinished, "ready")
        for name, expected in (
                (f"memray-{MEMRAY_VERSION}-{kind}.whl", fingerprint),
                (f"typing_extensions-{helper_version}-py3-none-any.whl", helper_fingerprint)):
            path = os.path.join(unfinished, name)
            download(f"https://files.pythonhosted.org/packages/{expected[:2]}/{expected[2:4]}/"
                     f"{expected[4:]}/{name}", path)
            with open(path, "rb") as file:
                if hashlib.blake2b(file.read(), digest_size=32).hexdigest() != expected:
                    raise OSError(f"{name} is not the file it should be")
            with zipfile.ZipFile(path) as package:
                package.extractall(ready)
        if not os.path.isdir(folder):  # another run may have been faster
            os.rename(ready, folder)


def download(address, path):
    curl = shutil.which("curl")
    if curl is None:
        import urllib.request  # slow to load, and rarely needed
        with urllib.request.urlopen(address, timeout=30) as answer, open(path, "wb") as output:
            shutil.copyfileobj(answer, output)
        return
    # First choice, because some Pythons on macOS cannot check who they are talking to.
    finished = subprocess.run([curl, "-fsSL", "--connect-timeout", "10", "--max-time", "120",
                               "-o", path, address], capture_output=True, text=True)
    if finished.returncode != 0:
        raise OSError(last_line(finished.stderr) or "the download failed")


class MemrayMeter:
    """Has memray record every allocation, and asks it what was held at the highest point."""

    unit = "bytes"
    missed_peak = 0  # it never misses one

    def __init__(self, paths, scratch):
        with memray_folder_on_path():
            import memray
        self.memray = memray
        self.paths = paths
        self.cost_by_line = defaultdict(float)
        self.total = 0.0
        self.scratch = scratch

    def start(self):
        self.folder = os.path.realpath(tempfile.mkdtemp(prefix="cost-blame-run-", dir=self.scratch))
        self.recording = os.path.join(self.folder, "memory.bin")
        with memray_folder_on_path():
            self.tracker = self.memray.Tracker(
                destination=self.memray.FileDestination(self.recording),
                trace_python_allocators=True,
                file_format=self.memray.FileFormat.AGGREGATED_ALLOCATIONS)
        self.tracker.__enter__()

    def stop(self):
        self.tracker.__exit__(None, None, None)
        try:
            with memray_folder_on_path():
                reader = self.memray.FileReader(self.recording)
                for record in reader.get_high_watermark_allocation_records(merge_threads=True):
                    self._add(record)
        finally:
            shutil.rmtree(self.folder, ignore_errors=True)

    def _add(self, record):
        self.total += record.size
        for _function, filename, line_number in record.stack_trace():  # innermost call first
            path = self.paths.lookup(filename)
            if path is not None:
                self.cost_by_line[path, line_number] += record.size
                return


def choose_memory_meter(paths, scratch):
    if sys.version_info < OLDEST_PYTHON_FOR_MEMRAY:
        return MemoryMeter(paths)
    try:
        if not os.path.isdir(memray_folder()):
            set_up_memray()
        return MemrayMeter(paths, scratch)
    except (OSError, ImportError, zipfile.BadZipFile) as problem:
        meter = MemoryMeter(paths)
        meter.note = f"Used the slow way of measuring memory: {printable(str(problem))}"
        return meter


class MemoryMeter:
    """Used where memray is not available. Records which repo lines were holding memory at the highest point seen.

    Listing what is held takes seconds, so it is not done while the script runs. Each new high
    point is kept as a frozen copy of the process, which takes the system a few milliseconds.
    Only the last copy is asked for its list, after the script has ended.
    """

    unit = "bytes"
    note = None

    def __init__(self, paths):
        self.paths = paths
        self.cost_by_line = defaultdict(float)
        self.total = 0.0
        self.highest_seen = 0
        self.frozen_copy = None  # (pipe that asks it for the list, pipe with its answer)
        self.missed_peak = 0  # the real peak, if it was too short to be caught
        self.finished = threading.Event()

    def start(self):
        signal.signal(signal.SIGPROF, self._freeze_if_higher)
        tracemalloc.start(MEMORY_STACK_DEPTH)
        self.thread = threading.Thread(target=self._watch, daemon=True)
        self.thread.start()

    def _watch(self):
        # The signal handler makes the copy on the main thread, which pauses the script.
        # Otherwise the script could free the memory just before it.
        while not self.finished.wait(MEMORY_CHECK_SECONDS):
            if self._is_higher():
                signal.pthread_kill(threading.main_thread().ident, signal.SIGPROF)

    def _is_higher(self):
        current_bytes, _peak = tracemalloc.get_traced_memory()
        return current_bytes > self.highest_seen * MEMORY_GROWTH_BEFORE_FREEZE

    def _freeze_if_higher(self, _signal_number=None, _frame=None):
        if self._is_higher():
            current_bytes, _peak = tracemalloc.get_traced_memory()
            self._let_go()  # of the old copy, before making another
            self._freeze()
            self.highest_seen = current_bytes

    def _let_go(self):
        if self.frozen_copy is not None:
            for pipe in self.frozen_copy:
                os.close(pipe)
            self.frozen_copy = None

    def _freeze(self):
        question_out, question_in = os.pipe()
        answer_out, answer_in = os.pipe()
        with warnings.catch_warnings():
            # Python warns about copying a process with threads. The copy uses none of them.
            warnings.simplefilter("ignore")
            child = os.fork()
            if child == 0:
                try:
                    # A child of a child, so that the script never sees a child it did not start.
                    if os.fork() == 0:
                        self._wait_as_frozen_copy(question_out, answer_in)
                finally:
                    os._exit(0)
        try:
            os.waitpid(child, 0)
        except ChildProcessError:
            pass  # the script told the system to forget about its children
        os.close(question_out)
        os.close(answer_in)
        self.frozen_copy = (question_in, answer_out)

    def _wait_as_frozen_copy(self, question_out, answer_in):
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        # Whoever reads from a pipe of the script waits until every copy of it is closed.
        nothing = os.open(os.devnull, os.O_RDWR)
        for standard_file in (0, 1, 2):
            os.dup2(nothing, standard_file)
        for name in os.listdir("/dev/fd"):
            if int(name) > 2 and int(name) not in (question_out, answer_in):
                try:
                    os.close(int(name))
                except OSError:
                    pass  # the one that listed the folder
        if not os.read(question_out, 1):
            return  # let go, or the script was killed
        gc.disable()
        # The same places come back many times as one object, so add those up first.
        bytes_by_place = {}
        traces = tracemalloc.take_snapshot().traces._traces
        tracemalloc.stop()
        for _domain, size, frames, *_ in traces:
            place = bytes_by_place.get(id(frames))
            if place is None:
                bytes_by_place[id(frames)] = [size, frames]
            else:
                place[0] += size
        total = 0
        bytes_by_line = defaultdict(int)
        for size, frames in bytes_by_place.values():
            total += size
            for filename, line_number in frames:  # innermost call first
                path = self.paths.lookup(filename)
                if path is not None:
                    bytes_by_line[path, line_number] += size
                    break
        lines = [[path, number, size] for (path, number), size in bytes_by_line.items()]
        with open(answer_in, "w") as answer:
            json.dump({"total": total, "lines": lines}, answer)

    def stop(self):
        self.finished.set()
        self.thread.join()
        signal.signal(signal.SIGPROF, signal.SIG_IGN)
        self._freeze_if_higher()
        _current, peak_bytes = tracemalloc.get_traced_memory()
        if self.highest_seen < peak_bytes * MISSED_PEAK_SHARE:
            self.missed_peak = peak_bytes
        tracemalloc.stop()
        question_in, answer_out = self.frozen_copy
        os.write(question_in, b"?")
        os.close(question_in)
        with open(answer_out) as answer:
            text = answer.read()
        if not text:
            fail("the memory list got lost. Is the computer out of memory?")
        held = json.loads(text)
        self.total = float(held["total"])
        for path, line_number, size in held["lines"]:
            self.cost_by_line[path, line_number] = float(size)


