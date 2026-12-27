# ---- Rust ----
#
# Loads a small sampler into the finished program. Every millisecond it asks the system how
# much CPU time each thread has used, and records where the threads that ran are.

RUST_SAMPLER = r"""
#define _GNU_SOURCE
#include <fcntl.h>
#include <pthread.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

#define MOST_FRAMES 128
#define MOST_THREADS 4096

static int output = -1;
static char text[8192];
static int text_length;
static pthread_t sampler;
static volatile int stopping;
static pid_t owner;

/* Not stdio: a forked child would write its copy of the buffer when it exits. */
static void flush_text(void) {
  for (int done = 0; done < text_length;) {
    ssize_t written = write(output, text + done, text_length - done);
    if (written <= 0) break;
    done += written;
  }
  text_length = 0;
}

static void add_text(const char *format, unsigned long long value) {
  text_length += snprintf(text + text_length, sizeof text - text_length, format, value);
}

static void write_sample(const char *kind, uint64_t nanoseconds, const uintptr_t *frames, int count) {
  add_text(kind, 0);
  add_text("%llu", nanoseconds);
  for (int i = 0; i < count; i++) add_text(" %llx", frames[i]);
  add_text("\n", 0);
  if (text_length > 4096) flush_text();
}

static uint64_t own_cpu_time(void) {
  struct timespec used;
  clock_gettime(CLOCK_THREAD_CPUTIME_ID, &used);
  return used.tv_sec * 1000000000ULL + used.tv_nsec;
}

static uint64_t tool_time; /* CPU time that the sampler itself used */

static void pause_between_samples(void) {
  struct timespec pause = {0, 1000000};
  nanosleep(&pause, NULL);
}

#ifdef __APPLE__
#include <mach-o/dyld.h>
#include <mach-o/loader.h>
#include <mach/mach.h>
#include <mach/mach_vm.h>

static uint64_t load_address(void) {
  for (uint32_t i = 0; i < _dyld_image_count(); i++) {
    const struct mach_header *image = _dyld_get_image_header(i);
    if (image && image->filetype == MH_EXECUTE) return (uint64_t)image;
  }
  return 0;
}

static uintptr_t code_address(uint64_t value) { return value & 0x7fffffffffffULL; }

/* The thread is paused here and may hold any lock, so this must not allocate or print. */
static int stack_of(thread_act_t thread, uintptr_t *frames) {
  int count = 0;
  uint64_t frame;
#if defined(__arm64__)
  arm_thread_state64_t state;
  mach_msg_type_number_t size = ARM_THREAD_STATE64_COUNT;
  if (thread_get_state(thread, ARM_THREAD_STATE64, (thread_state_t)&state, &size)) return 0;
  frames[count++] = code_address(arm_thread_state64_get_pc(state));
  /* A small function may not have saved its caller yet, so the caller is only here. */
  frames[count++] = code_address(arm_thread_state64_get_lr(state)) - 1;
  frame = arm_thread_state64_get_fp(state);
#else
  x86_thread_state64_t state;
  mach_msg_type_number_t size = x86_THREAD_STATE64_COUNT;
  if (thread_get_state(thread, x86_THREAD_STATE64, (thread_state_t)&state, &size)) return 0;
  frames[count++] = state.__rip;
  frame = state.__rbp;
#endif
  while (count < MOST_FRAMES && frame != 0 && frame % 8 == 0) {
    uint64_t saved[2];
    mach_vm_size_t copied = 0;
    if (mach_vm_read_overwrite(mach_task_self(), frame, sizeof saved,
                               (mach_vm_address_t)saved, &copied)) break;
    if (saved[1] == 0) break;
    frames[count++] = code_address(saved[1]) - 1;
    if (saved[0] <= frame) break;
    frame = saved[0];
  }
  return count;
}

static uint64_t cpu_time_of(thread_act_t thread) {
  thread_basic_info_data_t info;
  mach_msg_type_number_t size = THREAD_BASIC_INFO_COUNT;
  if (thread_info(thread, THREAD_BASIC_INFO, (thread_info_t)&info, &size)) return 0;
  return (info.user_time.seconds + (uint64_t)info.system_time.seconds) * 1000000000ULL +
         (info.user_time.microseconds + (uint64_t)info.system_time.microseconds) * 1000ULL;
}

static uint64_t clock_nanoseconds(clockid_t clock) {
  struct timespec now;
  clock_gettime(clock, &now);
  return now.tv_sec * 1000000000ULL + now.tv_nsec;
}

/* Where the main thread waits, while the program hardly uses the CPU. */
static void look_for_waiting(thread_act_t main_thread, uintptr_t *frames) {
  static uint64_t clock, used;
  uint64_t now = clock_nanoseconds(CLOCK_MONOTONIC);
  if (clock && now - clock < 10000000) return;
  uint64_t cpu = clock_nanoseconds(CLOCK_PROCESS_CPUTIME_ID);
  uint64_t elapsed = now - clock, busy = cpu - used;
  int is_waiting = clock && busy * 5 < elapsed;
  clock = now;
  used = cpu;
  if (!is_waiting || thread_suspend(main_thread)) return;
  int count = stack_of(main_thread, frames);
  thread_resume(main_thread);
  if (count) write_sample("w ", elapsed - busy, frames, count);
}

static void *sample_threads(void *unused) {
  static struct { thread_act_t thread; uint64_t used; int seen; } known[MOST_THREADS];
  static uintptr_t frames[MOST_FRAMES + 2];
  int known_count = 0, round = 0;
  thread_act_t self = mach_thread_self();
  while (!stopping) {
    pause_between_samples();
    thread_act_array_t threads;
    mach_msg_type_number_t thread_count;
    if (task_threads(mach_task_self(), &threads, &thread_count)) continue;
    round++;
    if (thread_count && threads[0] != self) look_for_waiting(threads[0], frames);
    for (mach_msg_type_number_t i = 0; i < thread_count; i++) {
      thread_act_t thread = threads[i];
      int slot = 0;
      while (slot < known_count && known[slot].thread != thread) slot++;
      if (thread == self || slot == MOST_THREADS) {
        mach_port_deallocate(mach_task_self(), thread);
        continue;
      }
      if (slot == known_count) {
        /* Keeps this reference, so the number cannot be reused for another thread. */
        known[known_count].thread = thread;
        known[known_count++].used = 0;
      } else {
        mach_port_deallocate(mach_task_self(), thread);
      }
      known[slot].seen = round;
      uint64_t used = cpu_time_of(thread);
      if (used <= known[slot].used) continue;
      if (thread_suspend(thread)) continue;
      int count = stack_of(thread, frames);
      thread_resume(thread);
      if (count == 0) continue;
      write_sample("", used - known[slot].used, frames, count);
      known[slot].used = used;
    }
    mach_vm_deallocate(mach_task_self(), (mach_vm_address_t)threads,
                       thread_count * sizeof(thread_act_t));
    for (int slot = known_count - 1; slot >= 0; slot--) {
      if (known[slot].seen == round) continue;
      mach_port_deallocate(mach_task_self(), known[slot].thread);
      known[slot] = known[--known_count];
    }
  }
  tool_time += own_cpu_time();
  return unused;
}

#else
#include <dirent.h>
#include <errno.h>
#include <execinfo.h>
#include <link.h>
#include <semaphore.h>
#include <signal.h>
#include <sys/syscall.h>
#include <ucontext.h>

static sem_t recorded;
static uintptr_t frames[MOST_FRAMES + 2];
static volatile int frame_count;
static volatile uint64_t handler_time;
static volatile int wanted; /* the request the sampler is waiting for */
static uint64_t executable_base;

static int find_executable(struct dl_phdr_info *info, size_t size, void *unused) {
  (void)size, (void)unused;
  executable_base = info->dlpi_addr;
  return 1; /* the program itself comes first */
}

static uint64_t load_address(void) {
  dl_iterate_phdr(find_executable, NULL);
  return executable_base;
}

static void record_stack(int number, siginfo_t *info, void *context) {
  (void)number;
  int saved_errno = errno;
  uint64_t started = own_cpu_time();
  if (info->si_value.sival_int == wanted && wanted != 0) {
    void *found[MOST_FRAMES];
    int count = backtrace(found, MOST_FRAMES);
    ucontext_t *state = context;
#if defined(__x86_64__)
    uintptr_t address = state->uc_mcontext.gregs[REG_RIP];
#else
    uintptr_t address = state->uc_mcontext.pc;
#endif
    int start = 0;
    while (start < count && (uintptr_t)found[start] != address) start++;
    int kept = 0;
    frames[kept++] = address;
    for (int i = start + 1; i < count; i++) frames[kept++] = (uintptr_t)found[i] - 1;
    frame_count = kept;
    handler_time = own_cpu_time() - started;
    sem_post(&recorded);
  }
  errno = saved_errno;
}

static uint64_t cpu_time_of(pid_t thread) {
  struct timespec used;
  clockid_t clock = (clockid_t)((~(unsigned)thread << 3) | 6); /* CPU clock of one thread */
  if (clock_gettime(clock, &used)) return 0;
  return used.tv_sec * 1000000000ULL + used.tv_nsec;
}

/* A signal would wake a waiting thread, whose read or poll then fails with EINTR. */
static int is_running(pid_t thread) {
  char path[64], stat[512];
  snprintf(path, sizeof path, "/proc/self/task/%d/stat", (int)thread);
  int file = open(path, O_RDONLY | O_CLOEXEC);
  if (file < 0) return 0;
  ssize_t length = read(file, stat, sizeof stat - 1);
  close(file);
  if (length <= 0) return 0;
  stat[length] = 0;
  char *name_end = strrchr(stat, ')');
  return name_end && name_end[1] && name_end[2] == 'R';
}

static void *sample_threads(void *unused) {
  static struct { pid_t thread; uint64_t used; int seen; } known[MOST_THREADS];
  int known_count = 0, request = 0, round = 0;
  pid_t self = syscall(SYS_gettid);
  while (!stopping) {
    pause_between_samples();
    DIR *folder = opendir("/proc/self/task");
    if (!folder) continue;
    round++;
    struct dirent *entry;
    while ((entry = readdir(folder))) {
      pid_t thread = atoi(entry->d_name);
      if (thread <= 0 || thread == self) continue;
      int slot = 0;
      while (slot < known_count && known[slot].thread != thread) slot++;
      if (slot == MOST_THREADS) continue;
      if (slot == known_count) {
        known[known_count].thread = thread;
        known[known_count++].used = 0;
      }
      known[slot].seen = round;
      uint64_t used = cpu_time_of(thread);
      if (used < known[slot].used) known[slot].used = 0; /* the number was reused */
      if (used == known[slot].used) continue;
      if (!is_running(thread)) continue;
      struct sigaction current;
      sigaction(SIGPROF, NULL, &current);
      if (current.sa_sigaction != record_stack) {
        stopping = 1; /* the program uses this signal itself, and ours could end it */
        break;
      }
      siginfo_t info;
      memset(&info, 0, sizeof info);
      info.si_signo = SIGPROF;
      info.si_code = SI_QUEUE;
      info.si_pid = owner;
      info.si_uid = getuid();
      info.si_value.sival_int = wanted = ++request;
      if (syscall(SYS_rt_tgsigqueueinfo, owner, thread, SIGPROF, &info)) continue;
      struct timespec deadline;
      clock_gettime(CLOCK_REALTIME, &deadline);
      deadline.tv_nsec += 50000000;
      if (deadline.tv_nsec >= 1000000000) deadline.tv_sec++, deadline.tv_nsec -= 1000000000;
      int waited;
      while ((waited = sem_timedwait(&recorded, &deadline)) && errno == EINTR) {}
      wanted = 0;
      if (waited) continue;
      write_sample("", used - known[slot].used, frames, frame_count);
      known[slot].used = used + handler_time;
      tool_time += handler_time;
    }
    closedir(folder);
    for (int slot = known_count - 1; slot >= 0; slot--)
      if (known[slot].seen != round) known[slot] = known[--known_count];
  }
  tool_time += own_cpu_time();
  return unused;
}

static void prepare_signals(void) {
  void *warm_up[4];
  backtrace(warm_up, 4); /* loads what it needs now, not inside the signal handler */
  sem_init(&recorded, 0, 0);
  struct sigaction action;
  memset(&action, 0, sizeof action);
  action.sa_sigaction = record_stack;
  action.sa_flags = SA_SIGINFO | SA_RESTART | SA_ONSTACK;
  sigaction(SIGPROF, &action, NULL);
}
#endif

__attribute__((constructor)) static void start(void) {
  const char *path = getenv("COST_BLAME_PROFILE");
  if (!path) return;
  output = open(path, O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
  unsetenv("COST_BLAME_PROFILE");
#ifdef __APPLE__
  unsetenv("DYLD_INSERT_LIBRARIES"); /* programs it starts are not measured */
#else
  unsetenv("LD_PRELOAD");
  prepare_signals();
#endif
  if (output < 0) return;
  owner = getpid();
  add_text("load %llx\n", load_address());
  if (pthread_create(&sampler, NULL, sample_threads, NULL)) output = -1;
}

__attribute__((destructor)) static void finish(void) {
  if (output < 0 || getpid() != owner) return;
  stopping = 1;
  pthread_join(sampler, NULL);
  add_text("end %llu\n", tool_time);
  flush_text();
}
"""


def measure_rust(_target, arguments, reader, folder):
    cargo = find_program("cargo", "cost-blame needs it to build Rust.")
    compiler = find_program("cc", "Rust needs a C compiler too.")
    toolchain = []
    if arguments and arguments[0].startswith("+"):
        toolchain, arguments = arguments[:1], arguments[1:]
    if not arguments or arguments[0] not in ("run", "r"):
        fail("for Rust, use `cargo run`, such as: git cost-blame cargo run --release")
    split = arguments.index("--") if "--" in arguments else len(arguments)
    flags, program_arguments = arguments[1:split], arguments[split + 1:]

    library = build_sampler(compiler, folder)
    executable, cargo_variables = build_rust([cargo, *toolchain], flags, reader)
    return run_sampled(library, executable, program_arguments, cargo_variables, reader, folder)


def build_sampler(compiler, folder):
    """Compiles the sampler, which works for any compiled program with line numbers."""
    library = os.path.join(folder, "sampler.so")
    sampler_code = os.path.join(folder, "sampler.c")
    with open(sampler_code, "w") as output:
        output.write(RUST_SAMPLER)
    kind = ["-dynamiclib"] if sys.platform == "darwin" else ["-shared", "-fPIC"]
    compiled = subprocess.run(
        [compiler, "-O2", "-w", *kind, "-o", library, sampler_code, "-lpthread"],
        capture_output=True, encoding="utf-8", errors="replace")
    if compiled.returncode != 0:
        fail(f"could not build the sampler: {compiled.stderr.strip()}")
    return library


def run_sampled(library, executable, program_arguments, variables, reader, folder):
    profile = os.path.join(folder, "samples.txt")
    preload = "DYLD_INSERT_LIBRARIES" if sys.platform == "darwin" else "LD_PRELOAD"
    environment = {**os.environ, **variables, preload: library, "COST_BLAME_PROFILE": profile}
    exit_code, reader.total = run_program([executable, *program_arguments], environment)
    read_rust_samples(profile, executable, exit_code, reader)
    return exit_code


def rust_target_folder(workspace, scratch):
    """Cargo decides what to rebuild by comparing file times. If two copies of a project shared
    a folder, it could run the code of the other one, so every copy gets its own."""
    if scratch:
        # The copies made for --commits can share: each is made after the last build, so it always is newer.
        return os.path.join(scratch, "cargo-target")
    name = hashlib.sha256(os.path.realpath(workspace).encode()).hexdigest()[:16]
    return os.path.join(os.path.dirname(profile_path("cpu")), "cargo-target", name)


def build_rust(cargo, flags, reader):
    """Builds the optimized program, with line numbers, outside the user's folder."""
    profile_name = "release"
    has_profile = False
    manifest = []
    for index, flag in enumerate(flags):
        if flag in ("--release", "-r"):
            has_profile = True
        elif flag == "--profile" and index + 1 < len(flags):
            has_profile, profile_name = True, flags[index + 1]
        elif flag.startswith("--profile="):
            has_profile, profile_name = True, flag.split("=", 1)[1]
        elif flag == "--manifest-path":
            manifest = flags[index:index + 2]
        elif flag.startswith("--manifest-path="):
            manifest = [flag]
    if not has_profile:
        print("cost-blame: measuring the --release build, as debug builds are far slower",
              file=sys.stderr)
        flags = ["--release", *flags]
    located = subprocess.run(
        [*cargo, "locate-project", "--workspace", "--message-format=plain", *manifest],
        stdout=subprocess.PIPE, encoding="utf-8")
    if located.returncode != 0:
        fail("cargo could not find a project here")
    workspace = os.path.dirname(located.stdout.strip())
    if reader.checkout:
        refuse_files_from(reader.checkout, [os.path.join(workspace, "Cargo.toml")])
    prefix = "CARGO_PROFILE_" + profile_name.upper().replace("-", "_")
    environment = {
        **os.environ,
        "CARGO_TARGET_DIR": rust_target_folder(workspace, reader.scratch if reader.checkout else None),
        f"{prefix}_DEBUG": "line-tables-only",
        f"{prefix}_STRIP": "none",
    }
    lock_path = os.path.join(workspace, "Cargo.lock")
    had_lock = os.path.lexists(lock_path)
    try:
        built = subprocess.run(
            [*cargo, "build", "--message-format=json-render-diagnostics", *flags],
            env=environment, stdout=subprocess.PIPE, encoding="utf-8")
    finally:
        if not had_lock and os.path.exists(lock_path):
            os.remove(lock_path)  # cargo just made it, and nobody asked for it
    if built.returncode != 0:
        fail("cargo could not build it")
    executables, manifests = {}, {}
    for line in split_lines(built.stdout):
        message = json.loads(line) if line.startswith("{") else {}
        if message.get("executable"):
            executables[message["target"]["name"]] = message["executable"]
            manifests[message["executable"]] = message["manifest_path"]
    if len(executables) > 1:
        described = subprocess.run([*cargo, "metadata", "--no-deps", "--format-version=1",
                                    "--offline", *manifest], capture_output=True, encoding="utf-8")
        packages = json.loads(described.stdout)["packages"] if described.returncode == 0 else []
        defaults = {package.get("default_run") for package in packages}
        executables = {name: path for name, path in executables.items() if name in defaults}
    if len(executables) != 1:
        fail("which program? Add --bin NAME, as with cargo run")
    executable = next(iter(executables.values()))
    manifest = manifests[executable]
    return executable, {"CARGO_MANIFEST_DIR": os.path.dirname(manifest),
                        "CARGO_MANIFEST_PATH": manifest}  # as `cargo run` does


def read_rust_samples(profile, executable, exit_code, reader):
    lines = []
    if os.path.isfile(profile):
        with open(profile) as source:
            lines = split_lines(source.read())
    if not lines or not lines[0].startswith("load "):
        if exit_code != 0:
            sys.exit(exit_code)
        fail("the sampler could not start inside the program. Is it statically linked?")
    load_address = int(lines[0].split()[1], 16)
    samples = []
    is_finished = lines[-1].startswith("end ")
    if is_finished:
        sampler_seconds = int(lines.pop().split()[1]) / 1e9
        reader.total = max(0.0, reader.total - sampler_seconds)
    waits = []
    for line in lines[1:]:
        fields = line.split(" ")
        if fields[0] == "w" and len(fields) > 2:
            waits.append((int(fields[1]), [int(field, 16) for field in fields[2:]]))
        elif len(fields) > 1:
            samples.append((int(fields[0]), [int(field, 16) for field in fields[1:]]))
    if not is_finished and samples:
        samples.pop()  # cut off when the program was stopped
    addresses = sorted({address for _cost, frames in samples + waits for address in frames})
    calls_at = rust_lines(executable, load_address, addresses, os.path.dirname(profile))
    for found, record in ((samples, reader.charge), (waits, reader.wait)):
        for nanoseconds, frames in found:
            calls = [call for address in frames for call in calls_at.get(address, [])]
            record(calls, nanoseconds / 1e9)
    for calls in calls_at.values():
        reader.source_files.update(filename for filename, _line in calls)


def rust_lines(executable, load_address, addresses, folder):
    """Returns {address: [(filename, line)]}, with merged functions innermost first."""
    calls_at = {}
    if sys.platform == "darwin":
        # Given the program itself, atos can answer from a cache that macOS keeps by the
        # program's id. Two builds of the same code have the same id, so it may then name files
        # of another copy. Given a file with the line numbers, it reads that file.
        line_numbers = os.path.join(folder, "lines")
        extracted = subprocess.run(
            [find_program("dsymutil", "It comes with Xcode's command line tools."),
             "--flat", executable, "-o", line_numbers], capture_output=True)
        if extracted.returncode != 0:
            fail("could not read the line numbers of the program")
        command = [find_program("atos", "It comes with Xcode's command line tools."),
                   "-o", line_numbers, "-l", hex(load_address), "-i", "-fullPath"]
    else:
        command = [find_program("addr2line", "It is in the package binutils."),
                   "-e", executable, "-i", "-a"]
    for start in range(0, len(addresses), 2000):
        batch = addresses[start:start + 2000]
        offset = 0 if sys.platform == "darwin" else load_address
        texts = [hex(address - offset) for address in batch if address >= offset]
        result = subprocess.run([*command, *texts], capture_output=True, encoding="utf-8",
                                errors="replace")
        if sys.platform == "darwin":
            # One block per address, separated by empty lines.
            for address, block in zip(batch, result.stdout.split("\n\n")):
                found = re.findall(r"\((/[^\n]*):(\d+)\)$", block, re.MULTILINE)
                calls_at[address] = [(filename, int(line)) for filename, line in found]
        else:
            address = None
            for line in split_lines(result.stdout):
                if line.startswith("0x"):
                    address = int(line, 16) + offset
                    calls_at[address] = []
                    continue
                match = re.match(r"(/.*):(\d+|\?)(?: \(discriminator \d+\))?$", line)
                if match and address is not None:
                    line_number = int(match[2]) if match[2] != "?" else 0
                    calls_at[address].append((os.path.normpath(match[1]), line_number))
    return calls_at


def refuse_files_from(checkout, filenames):
    checkout_paths = RepoPaths(checkout, SKIPPED_FOLDERS - {"vendor"})
    for filename in sorted(filenames):
        path = checkout_paths.lookup(filename)
        if path is not None:
            fail(f"it loaded {path} from your current checkout instead of this commit")


def refuse_code_from(checkout):
    """Stops if the script imported today's code instead of the commit being measured."""
    checkout_paths = RepoPaths(checkout, SKIPPED_FOLDERS - {"vendor"})
    for module in list(sys.modules.values()):
        filename = getattr(module, "__dict__", {}).get("__file__")
        path = checkout_paths.lookup(filename) if isinstance(filename, str) else None
        if path is not None:
            fail(f"it loaded {path} from your current checkout instead of this commit "
                 "(often caused by `pip install -e` or PYTHONPATH)")


