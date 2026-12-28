# ---- Programs that keep running, such as servers ----
#
# Ctrl-C stops one, and what was measured until then is reported. With --while, cost-blame starts
# the program, runs another command that gives it work, and then stops it.

LOCAL_ADDRESS = re.compile(r"(?:localhost|127\.0\.0\.1|0\.0\.0\.0|\[::1\]):(\d{2,5})\b")
SECONDS_TO_START_LISTENING = 60
# Without a port in the command, for a program that never listens on one, such as a queue worker.
SECONDS_TO_WAIT_FOR_ANY_PORT = 10
SECONDS_FOR_A_SERVER_TO_STOP = 30


class Stopped(KeyboardInterrupt):
    """The program was asked to end, the same way as with Ctrl-C."""

    def __init__(self, signal_number):
        super().__init__(signal_number)
        self.signal_number = signal_number


def raise_stopped(signal_number, _frame):
    raise Stopped(signal_number)


def catch_stop_requests():
    """Without this, ending a program from outside loses everything that was measured."""
    for signal_number in (signal.SIGTERM, signal.SIGHUP):
        if signal.getsignal(signal_number) == signal.SIG_DFL:
            signal.signal(signal_number, raise_stopped)


def add_while_option(parser):
    parser.add_argument("--while", dest="while_command", metavar="COMMAND",
                        help="for a server: run this command while it runs, then stop it")


def is_listening(port):
    try:
        with socket.create_connection(("localhost", port), timeout=0.5):
            return True
    except OSError:
        return False


def is_listening_socket(descriptor):
    """Whether this open file of ours is a socket that waits for connections."""
    try:
        if not stat.S_ISSOCK(os.fstat(descriptor).st_mode):
            return False
        # A copy, so that closing it leaves the program's own socket open.
        copy_number = os.dup(descriptor)
        try:
            copy = socket.socket(fileno=copy_number)
        except OSError:
            os.close(copy_number)  # this is asked many times a second, so a leak fills up fast
            raise
        with copy:
            is_internet = copy.family in (socket.AF_INET, socket.AF_INET6)
            if not is_internet or copy.type != socket.SOCK_STREAM:
                return False
            if sys.platform == "darwin":
                state = copy.getsockopt(socket.IPPROTO_TCP, MAC_TCP_CONNECTION_INFO, 112)[0]
                return state == TCP_LISTEN_STATE
            return copy.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN) == 1
    except OSError:
        return False


def has_listening_socket():
    """Whether this program now waits for connections, so its start-up is over."""
    # Making a socket object applies this setting to it, which would change the program's own.
    if socket.getdefaulttimeout() is not None:
        return False
    try:
        names = os.listdir("/dev/fd")
    except OSError:  # the program has as many files open as it may; it must not fail because of the look
        return False
    return any(is_listening_socket(int(name)) for name in names)


def process_and_children(process_id):
    listing = subprocess.run(["ps", "-A", "-o", "pid=,ppid="], capture_output=True, text=True)
    children = defaultdict(list)
    for row in listing.stdout.split("\n"):
        if row.strip():
            child, parent = row.split()
            children[int(parent)].append(int(child))
    found = [process_id]
    for parent in found:  # grows while it is read
        found.extend(children[parent])
    return found


def is_listening_on_any_port(process_id):
    """Whether the program, or one it started, waits for connections."""
    process_ids = process_and_children(process_id)
    if sys.platform == "darwin":
        listed = ",".join(str(number) for number in process_ids)
        found = subprocess.run(["lsof", "-a", "-p", listed, "-iTCP", "-sTCP:LISTEN", "-t"],
                               capture_output=True)
        return bool(found.stdout.strip())
    listening = set()
    for table in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            with open(table) as source:
                rows = [row.split() for row in source.readlines()[1:]]
        except OSError:
            continue
        listening.update(f"socket:[{row[9]}]" for row in rows if row[3] == "0A")
    for number in process_ids:
        folder = f"/proc/{number}/fd"
        try:
            if any(os.readlink(os.path.join(folder, name)) in listening
                   for name in os.listdir(folder)):
                return True
        except OSError:
            continue  # it ended, or is not ours to look at
    return False


def wait_until_ready(server, port):
    """Waits for the program to accept connections. Says False if it ended or never did."""
    if port is None:
        # The command may be a script that has the address inside it.
        give_up_at = time.monotonic() + SECONDS_TO_WAIT_FOR_ANY_PORT
        while server.poll() is None and time.monotonic() < give_up_at:
            if is_listening_on_any_port(server.pid):
                return True
            time.sleep(0.1)
        return server.poll() is None
    give_up_at = time.monotonic() + SECONDS_TO_START_LISTENING
    while server.poll() is None and time.monotonic() < give_up_at:
        if is_listening(port):
            return True
        time.sleep(0.05)
    return False


def stop_server(server):
    if server.poll() is None:
        server.send_signal(signal.SIGTERM)
    try:
        server.wait(timeout=SECONDS_FOR_A_SERVER_TO_STOP)
    except subprocess.TimeoutExpired:
        server.kill()
        server.wait()
        print("cost-blame: the program did not stop when asked, so it was ended",
              file=sys.stderr)


def run_while(options):
    """Measures the program while the --while command runs."""
    address = LOCAL_ADDRESS.search(options.while_command)
    port = int(address[1]) if address else None
    if port is not None and is_listening(port):
        fail(f"something is already listening on port {port}. Stop it first, or it would get "
             "the work instead of your program.")
    if not options.scratch and not options.copy_of:
        ask_once_for_machine(repo_root())
    arguments = [word for word in run_arguments(options) if not word.startswith("--while=")]
    if not options.python_chosen:
        arguments.remove("--python-chosen")
    arguments.insert(1, "--stopped-is-done")
    # So that `python load.py` finds the same Python and packages as the program does.
    environment = dict(os.environ)
    folders = [os.getcwd(), repo_root(), *([options.copy_of] if options.copy_of else [])]
    programs = project_environment(folders)
    if programs is not None:
        environment["PATH"] = programs + os.pathsep + environment.get("PATH", "")
    catch_stop_requests()
    server = subprocess.Popen([sys.executable, os.path.realpath(__file__), *arguments])
    try:
        if not wait_until_ready(server, port):
            stop_server(server)
            waited_for = f"accept connections on port {port}" if port else "keep running"
            sys.exit(f"cost-blame: the program did not {waited_for}, so --while was not run")
        work = subprocess.run(options.while_command, shell=True, stdout=2, env=environment)
        ended_by_itself = server.poll() is not None
        stop_server(server)
    except KeyboardInterrupt:
        stop_server(server)
        sys.exit(130)
    if work.returncode != 0:
        sys.exit(f"cost-blame: the --while command failed (exit {work.returncode})")
    if ended_by_itself:
        print("cost-blame: the program ended before the --while command did", file=sys.stderr)
    # A program that was told to stop may say so in its exit code.
    if server.returncode not in (0, 130, 143, -signal.SIGINT, -signal.SIGTERM):
        sys.exit(server.returncode)
