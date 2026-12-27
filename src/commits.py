def command_commits(arguments):
    parser = argparse.ArgumentParser(
        prog="git cost-blame --commits", usage="git cost-blame --commits [COUNT] [options] program ...",
        description=f"Measures the last COUNT commits (default: {COMMITS_BY_DEFAULT}) and writes a "
                    "heatmap. Options go before the program; anything after it is passed to it. "
                    f"To change the default: git config --global {COMMITS_SETTING} 10")
    parser.add_argument("--mem", action="store_true", help="also measure memory (Python only, slower)")
    parser.add_argument("--yes", action="store_true", help="do not ask before running")
    add_price_options(parser)
    add_while_option(parser)
    parser.add_argument("--file", help="draw this file, and measure the commits that changed it "
                                       "(default: draw the most expensive file)")
    parser.add_argument("--keep-script", action="store_true",
                        help="run today's copy of the script on every commit")
    parser.add_argument("--output", help=argparse.SUPPRESS)  # set by the MCP server
    add_json_option(parser)
    parser.add_argument("-m", dest="module", action="store_true", help="run a module")
    parser.add_argument("target")
    parser.add_argument("target_arguments", nargs=argparse.REMAINDER)
    options = parse_optional_count(parser, arguments)
    json_output = keep_output_for_json() if options.json else None
    if options.count is not None and not 1 <= options.count <= VERSIONS_KEPT:
        parser.error(f"count must be between 1 and {VERSIONS_KEPT}")
    python = choose_python(options) or sys.executable
    if options.keep_script and options.module:
        parser.error("--keep-script needs a script file, not -m")
    language = "python" if options.module else language_of(options.target)
    if options.mem and language != "python":
        parser.error("--mem only works with Python for now")

    root = forget_git_variables()
    if not options.yes:
        ask_once_for_machine(root)
    machine = choose_machine(root, options)
    script = None
    script_path = None
    if not options.module:
        script = script_among(options.target, options.target_arguments)
        if script is not None:
            script_path = path_in_repo(root, script)
    if options.keep_script and script_path is None:
        parser.error("--keep-script needs a script file")
    is_untracked = script_path is not None and not git(
        "-C", root, "ls-tree", "--name-only", "HEAD", "--", script_path, check=False).strip()
    if is_untracked and os.path.isfile(script):
        options.keep_script = True  # such as a new benchmark: no commit has it
        print(f"{script_path} is not in git yet, so every commit runs today's copy.\n")
    file_to_draw = path_in_repo(root, options.file) if options.file else None
    if options.keep_script and not os.path.isfile(script):
        fail(f"no such script: {script}")
    if options.keep_script and file_to_draw == script_path:
        fail("--keep-script runs the same script every time, so there is no history to draw")
    commits = recent_commits(root, options.count or usual_commit_count(root), file_to_draw)
    confirm_commits(options, root, commits)

    clean_up_when_stopped()

    measured = []
    biggest_rise = None
    session = os.path.realpath(tempfile.mkdtemp(prefix="cost-blame-"))
    lacks_script = False
    use_color = wants_color(sys.stdout)
    try:
        for position, (commit, subject) in enumerate(commits, start=1):
            print(f"[{position:>{len(str(len(commits)))}}/{len(commits)}] {commit[:7]} "
                  f"{printable(subject[:40]):<40} ", end="", flush=True)
            costs, problem = measure_commit(
                root, commit, language, python, script, script_path, options, session)
            if costs:
                measured.append(commit)
            elif problem.endswith("is not in this commit"):
                lacks_script = True
            print(", ".join(filter(None, [*costs, problem])), flush=True)
        rise = find_biggest_rise(measured)
        if rise is not None:
            name = f"{rise[1]['commit'][:7]} {printable(rise[1]['subject'][:60])}"
            print(f"\nChecking the biggest rise: {name}", flush=True)
            cpu_only = argparse.Namespace(**{**vars(options), "mem": False})
            before, after, is_real = check_rise(*rise, lambda commit: measure_commit(
                root, commit, language, python, script, script_path, cpu_only, session))
            if is_real:
                price = None
                if shows_dollars(root, options):
                    price = dollars_per_cpu_second(machine) * machine["runs"]
                biggest_rise = describe_rise(before, after, price)
            else:
                biggest_rise = (
                    f"No clear rise: {rise[1]['commit'][:7]} did not look more expensive when run again."
                    "\nFor a cleaner heatmap, close other programs.")
    except KeyboardInterrupt:
        print("\ncost-blame: stopped. The temporary copy was removed.", file=sys.stderr)
        sys.exit(130)
    finally:
        remove_folder(session)

    if len(measured) < len(commits):
        print("\nSkipped commits ran without untracked files, such as .env, and with today's packages.")
    if lacks_script and script_path is not None and os.path.isfile(script):
        print("To run today's copy of the script on every commit, add --keep-script.")
    if not measured:
        fail("no commit could be measured")

    cost_by_file = cost_of_files(measured)
    if file_to_draw is None:
        if script_path is not None and not options.keep_script:
            cost_by_file.setdefault(script_path, 0.0)
        if not cost_by_file:
            fail("it ran too quickly to measure any line of your code")
        file_to_draw = max(cost_by_file, key=lambda path: (cost_by_file[path], path == script_path))
    kinds = ["cpu", "mem"] if options.mem else ["cpu"]
    versions = versions_at(root, file_to_draw, measured, kinds)
    if not any(version["code"] for version in versions):
        fail(f"{file_to_draw} is not in any measured commit")
    output_path = os.path.abspath(
        options.output or os.path.basename(file_to_draw) + ".cost.html")
    data = map_data(root, file_to_draw, versions, options, machine)
    others = sorted((path for path in cost_by_file if path != file_to_draw and cost_by_file[path] > 0),
                    key=cost_by_file.get, reverse=True)
    add_other_files(data, root, others, lambda path: versions_at(root, path, measured, kinds),
                    options, machine)
    write_map(data, output_path)
    if file_to_draw != script_path and not options.file:
        print(f"\nDrawing {file_to_draw}, the most expensive file. Use --file to pick another.")
    print_map(data)
    if biggest_rise:
        heading, separator, details = biggest_rise.partition(":")
        if is_real:
            colors = "dollars" if price else "cpu"
            heading = mark_change(heading, True, colors, use_color)
        print("\n" + heading + separator + details)
    print(f"\nWeb page with {len(measured)} commit(s): {output_path}")
    if options.mem and options.note:
        print("\n" + options.note)
    if options.json:
        commits_measured = [
            {"commit": entry["commit"], "subject": entry["subject"], "author": entry["author"],
             "total": entry["total"]} for entry in cpu_entries(measured)]
        confirmed = None
        if rise is not None and is_real:
            confirmed = {"commit": after["commit"], "added": after["total"] - before["total"],
                         "description": biggest_rise}
        print(json.dumps({"unit": "seconds", "commits": commits_measured, "biggest_rise": confirmed,
                          "page": output_path}, indent=2), file=json_output, flush=True)


def cpu_entries(commits):
    entries = {entry["commit"]: entry for entry in load_history()
               if entry["kind"] == "cpu" and not entry["dirty"]}
    return [entries[commit] for commit in commits if commit in entries]


def find_biggest_rise(commits):
    """Returns the measurements before and after the commit that added the most, or None."""
    entries = cpu_entries(commits)
    biggest = None
    for before, after in zip(entries, entries[1:]):
        rise = after["total"] - before["total"]
        if rise > 0.1 * before["total"] and (biggest is None or rise > biggest[0]):
            biggest = (rise, before, after)
    return biggest[1:] if biggest else None


def check_rise(before, after, measure_again):
    """Runs both commits again, taking turns, because one slow run is often just a busy computer.
    Keeps the middle run of each. Returns them, and whether the rise is real."""
    old_commit, new_commit = before["commit"], after["commit"]
    entries = {old_commit: [], new_commit: []}
    for turn in range(RUNS_TO_CHECK_A_RISE):
        for commit in in_turn([old_commit, new_commit], turn):
            costs, _ = measure_again(commit)
            if not costs:
                return before, after, False
            entries[commit] += cpu_entries([commit])
        cheapest_new = min(entry["total"] for entry in entries[new_commit])
        if cheapest_new <= max(entry["total"] for entry in entries[old_commit]):
            break  # more runs cannot confirm it any more
    before, after = middle_run(entries[old_commit]), middle_run(entries[new_commit])
    keep_entry(before)
    keep_entry(after)
    verdict = comparison_verdict(entries[old_commit], entries[new_commit])
    return before, after, verdict.startswith("MORE EXPENSIVE")


def in_turn(pair, turn):
    """Swaps who goes first, so that a computer that warms up is not unfair to one of them."""
    return pair if turn % 2 == 0 else pair[::-1]


def keep_entry(kept):
    """Puts one measurement back in place of the newest one of the same commit."""
    history = load_history()
    for position, entry in enumerate(history):
        if (entry["commit"], entry["kind"], entry["dirty"]) == (kept["commit"], kept["kind"], False):
            history[position] = kept
    write_json(profile_path("history"), history)


def describe_rise(before, after, dollars_per_second=None):
    """Names the commit, and its line, that made the program more expensive."""
    rise = after["total"] - before["total"]
    old_costs = defaultdict(float)
    for path, measured_file in before["files"].items():
        code_lines = split_lines(measured_file["code"])
        for number, cost in measured_file["lines"].items():
            old_costs[path, code_lines[int(number) - 1].strip()] += cost
    line_rises = []
    for path, measured_file in after["files"].items():
        code_lines = split_lines(measured_file["code"])
        for number, cost in measured_file["lines"].items():
            code = code_lines[int(number) - 1].strip()
            line_rises.append((cost - old_costs[path, code], path, int(number), code))
    text = (f"Biggest rise: {after['commit'][:7]} {printable(after['subject'][:60])}, "
            f"+{format_cost(rise, 'seconds')}")
    if dollars_per_second:
        text += f" ({format_dollars(rise * dollars_per_second)} more for a million runs)"
    if line_rises:
        line_rise, path, number, code = max(line_rises)
        if line_rise > 0.2 * rise:
            text += f"\n  mostly {printable(path)}:{number}  {printable(code)[:100]}"
    return text


def forget_git_variables():
    """Git sets variables for hooks. They would point its commands at the user's own files."""
    root = repo_root()
    for name in git("rev-parse", "--local-env-vars").split():
        os.environ.pop(name, None)
    if repo_root() != root:
        fail("GIT_DIR points at another repo")
    return root


def clean_up_when_stopped():
    """Turns a polite kill or a closed terminal into an exit that still cleans up."""
    for signal_number in (signal.SIGTERM, signal.SIGHUP):
        if signal.getsignal(signal_number) != signal.SIG_IGN:
            signal.signal(signal_number, lambda number, _frame: sys.exit(128 + number))


def path_in_repo(root, filename):
    full_path = os.path.realpath(filename)
    if not full_path.startswith(root + os.sep):
        fail(f"{filename} is not inside this repo")
    return os.path.relpath(full_path, root)


def parse_optional_count(parser, arguments):
    """Reads [COUNT] program ..., where the first word is only a count if it is a number."""
    options = parser.parse_args(arguments)
    count = None
    if options.target.isdecimal():
        count = int(options.target)
        position = len(arguments) - len(options.target_arguments) - 1
        options = parser.parse_args(arguments[:position] + arguments[position + 1:])
    options.count = count
    return options


def usual_commit_count(root):
    setting = git_setting(root, COMMITS_SETTING)
    if not setting:
        return COMMITS_BY_DEFAULT
    if not setting.isdecimal() or not 1 <= int(setting) <= VERSIONS_KEPT:
        fail(f"the git setting {COMMITS_SETTING} is {printable(setting)}, but must be a number "
             f"between 1 and {VERSIONS_KEPT}")
    return int(setting)


def recent_commits(root, count, changed_file):
    """Returns [(commit, subject)], oldest first, following the main line through merges."""
    only_file = [f":(top,literal){changed_file}"] if changed_file else []
    output = git("-C", root, "log", "--first-parent", f"--max-count={count}",
                 "--format=%H%x00%s", "HEAD", "--", *only_file, check=False)
    commits = [tuple(line.split("\0")) for line in split_lines(output)] if output else []
    if not commits:
        fail(f"no commit changed {changed_file}" if changed_file else "this repo has no commits yet")
    return commits[::-1]


def confirm_commits(options, root, commits):
    runs = len(commits) * (2 if options.mem else 1)
    module_flag = ["-m"] if options.module else []
    command = shlex.join([*module_flag, options.target, *options.target_arguments])
    which = f"last {len(commits)} commit(s)"
    if options.file:
        which += f" that changed {options.file}"
    print(f"This runs your program {runs} time(s) across the {which}:\n\n"
          f"  {command}\n\n"
          "Anything it sends or deletes happens every run.")
    if options.count is None:
        print("More commits: git cost-blame --commits 10 ...")
    if len(commits) > 1:
        print(f"Up to {2 * RUNS_TO_CHECK_A_RISE} more runs confirm a rise.")
    if options.mem:
        print("Memory runs can be up to 10 times slower than normal.")
    if git("-C", root, "status", "--porcelain", "--untracked-files=no").strip():
        print("Your uncommitted edits are not included.")
    if not options.yes:
        ask_to_continue()
    print()


def ask_to_continue():
    if not sys.stdin.isatty():
        fail("add --yes to run without being asked")
    try:
        answer = input("Continue? [y/N] ")
    except (EOFError, KeyboardInterrupt):
        answer = ""
    if answer.strip().lower() not in ("y", "yes"):
        fail("nothing was run")


def measure_commit(root, commit, language, python, script, script_path, options, session):
    """Runs the program in a temporary copy of one commit. Returns (costs, problem)."""
    folder = os.path.join(session, commit[:12])
    os.makedirs(folder)
    worktree = copy_path_for(root, folder)
    costs = []
    try:
        start_folder, command_words, problem = prepare_copy(
            root, commit, language, script, script_path, options, options.keep_script, worktree)
        if problem is not None:
            return costs, f"skipped: {problem}"
        for kind in (["cpu", "mem"] if options.mem else ["cpu"]):
            command = command_for_copy(python, root, session, kind, options, command_words)
            result, problem = run_and_measure(command, start_folder, session)
            if problem is None:
                cost = format_cost(result["total"], result["unit"])
                costs.append(cost + missed_peak_note(result["missed_peak"]))
                options.note = result.get("note")
            else:
                problem = printable(problem)
                return costs, f"memory failed: {problem}" if costs else f"skipped: {problem}"
        return costs, None
    finally:
        remove_worktree(root, worktree, folder)


def command_for_copy(python, root, scratch, kind, options, command_words):
    command = [python, os.path.realpath(__file__), "run", "--python-chosen",
               "--copy-of", root, "--scratch", scratch]
    if kind == "mem":
        command.append("--mem")
    if options.keep_script:
        command.append("--hide-script")
    if options.while_command:
        command.append(f"--while={options.while_command}")
    if options.module:
        command.append("-m")
    return command + command_words


def copy_path_for(root, folder):
    # Keeps the project's folder name, in case the program looks at it.
    return os.path.join(folder, os.path.basename(root))


def prepare_copy(root, commit, language, script, script_path, options, use_todays_script, worktree):
    """Checks out a commit into a temporary folder.

    Returns the folder to start in, the program's command there, and a problem or None.
    """
    added = subprocess.run(
        ["git", "-C", root, *GIT_WITHOUT_HOOKS,
         "worktree", "add", "--quiet", "--detach", worktree, commit],
        capture_output=True, encoding="utf-8", errors="replace")
    if added.returncode != 0:
        return None, None, last_line(added.stderr) or "git could not check it out"
    # Start from the same subfolder the user is in.
    start_folder = os.path.join(worktree, os.path.relpath(os.path.realpath(os.getcwd()), root))
    start_folder = os.path.normpath(start_folder)
    if use_todays_script:
        copied_script = os.path.join(worktree, script_path)
        script_folder = os.path.dirname(copied_script)
        # In an old commit, this may be a link to somewhere outside the copy.
        if not is_inside(script_folder, worktree):
            return None, None, f"{os.path.dirname(script_path)} is a link in this commit"
        os.makedirs(script_folder, exist_ok=True)
        if os.path.lexists(copied_script):
            os.remove(copied_script)
        shutil.copyfile(os.path.join(root, script_path), copied_script)
    if script_path is not None and not os.path.isfile(os.path.join(worktree, script_path)):
        return None, None, f"{script_path} is not in this commit"
    if not os.path.isdir(start_folder):
        return None, None, "the folder you are in is not in this commit"
    if language == "node":
        problem = copy_node_packages(root, worktree)
        if problem is not None:
            return None, None, problem

    command_words = []
    for word in [options.target, *options.target_arguments]:
        if word == script and script_path is not None:
            word = os.path.relpath(os.path.join(worktree, script_path), start_folder)
        command_words.append(word_for_copy(word, root, worktree))
    return start_folder, command_words, None


def is_inside(path, folder):
    real_path = os.path.realpath(path)
    real_folder = os.path.realpath(folder)
    return real_path == real_folder or real_path.startswith(real_folder + os.sep)


def word_for_copy(word, root, worktree):
    """Points a full path to a file of the project at the commit's own version of that file."""
    before, equals, path = word.partition("=") if word.startswith("-") else ("", "", word)
    if os.path.isabs(path) and is_inside(path, root):
        in_copy = os.path.join(worktree, os.path.relpath(os.path.realpath(path), root))
        if os.path.exists(in_copy):
            return before + equals + in_copy
    return word


def node_package_folders(root):
    """The folders of the project, relative to it, that have a node_modules folder."""
    listed = git("-C", root, "ls-files", "-z", "--", "package.json", "*/package.json")
    folders = {os.path.dirname(path) for path in listed.split("\0") if path} | {""}
    return sorted(
        folder for folder in folders if os.path.isdir(os.path.join(root, folder, "node_modules")))


def copy_node_packages(root, worktree):
    """Git does not store installed packages, so every commit gets a copy of today's.

    A copy, not a link: a program can then change its packages without changing the user's.
    Links to packages that are part of the project lead to the commit's own version, as they
    are relative. Returns a problem, or None.
    """
    for folder in node_package_folders(root):
        installed = os.path.realpath(os.path.join(root, folder, "node_modules"))
        copied = os.path.join(worktree, folder, "node_modules")
        if not os.path.isdir(os.path.dirname(copied)) or os.path.lexists(copied):
            continue
        if sys.platform == "darwin":
            # Instant, and takes no space, if both are on the same disk.
            system = ctypes.CDLL(None)
            if system.clonefile(os.fsencode(installed), os.fsencode(copied), 0) == 0:
                continue
            command = ["cp", "-R", installed, copied]
        else:
            command = ["cp", "-R", "--reflink=auto", installed, copied]
        result = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace")
        if result.returncode != 0:
            return f"could not copy node_modules: {last_line(result.stderr)}"
    return None


def run_quietly(command, folder, output_path, printed_path=os.devnull):
    """Returns None if the command worked, or a short reason why it did not."""
    environment = {**os.environ, "PWD": folder}
    for name in ("OLDPWD", "INIT_CWD"):
        environment.pop(name, None)  # these would point at the user's own files
    with open(output_path, "w+", encoding="utf-8", errors="replace") as output, \
            open(printed_path, "wb") as printed:
        # In its own group, so that everything it starts can be stopped with it.
        process = subprocess.Popen(command, cwd=folder, env=environment, start_new_session=True,
                                   stdin=subprocess.DEVNULL, stdout=printed, stderr=output)
        try:
            exit_code = process.wait()
        finally:
            stop_group(process)
        if exit_code == 0:
            return None
        output.seek(0)
        reason = main_error(output.read())
    return reason or f"it exited with code {exit_code}"


def run_and_measure(command, folder, scratch, printed_path=os.devnull):
    """Runs cost-blame on one version of the program. Returns (result, problem)."""
    result_path = os.path.join(scratch, RESULT_FILE)
    if os.path.exists(result_path):
        os.remove(result_path)
    problem = run_quietly(command, folder, os.path.join(scratch, "output.txt"), printed_path)
    if problem is None and not os.path.isfile(result_path):
        problem = "it ended before it could be measured"
    if problem is not None:
        return None, problem
    with open(result_path) as source:
        return json.load(source), None


def stop_group(process):
    """Stops a program and whatever it left running, before its folder is removed."""
    with IgnoredSignals():
        for signal_number in (signal.SIGTERM, signal.SIGKILL):
            try:
                os.killpg(process.pid, signal_number)
            except (ProcessLookupError, PermissionError):
                break  # nothing is left
            deadline = time.monotonic() + SECONDS_TO_STOP
            while time.monotonic() < deadline:
                process.poll()  # collects it, so that it no longer counts as running
                try:
                    os.killpg(process.pid, 0)
                except (ProcessLookupError, PermissionError):
                    break
                time.sleep(0.02)
        process.wait()


class IgnoredSignals:
    """Cleaning up must not be interrupted, for example by a second Ctrl-C."""

    def __enter__(self):
        self.handlers = {
            number: signal.signal(number, signal.SIG_IGN)
            for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}

    def __exit__(self, *_error):
        for number, handler in self.handlers.items():
            signal.signal(number, handler)


def main_error(text):
    """The most telling line of an error message. Python puts it last; others do not."""
    lines = [line.strip() for line in text.splitlines()]
    for pattern in (r"error(\[E\d+\])?: .*", r"panic: .*", r"(Uncaught )?\w*Error( \[\w+\])?: .*"):
        for line in lines:
            if re.fullmatch(pattern, line):
                return line[:200]
    for index, line in enumerate(lines[:-1]):
        if re.match(r"thread '.*' .*panicked at ", line):
            return f"panicked: {lines[index + 1]}"[:200]
    for line in lines:
        if re.match(r"\S+\.go:\d+:\d+: ", line):
            return line[:200]
    return last_line(text)


def last_line(text):
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines:
        return ""
    return lines[-1].replace("cost-blame: ", "", 1)[:200]


def cost_of_files(commits):
    cost_by_file = defaultdict(float)
    for entry in load_history():
        if entry["kind"] == "cpu" and not entry["dirty"] and entry["commit"] in commits:
            for path, measured_file in entry["files"].items():
                cost_by_file[path] += sum(measured_file["lines"].values())
    return cost_by_file


def remove_worktree(root, worktree, folder):
    with IgnoredSignals():
        remove_command = ["git", "-C", root, *GIT_WITHOUT_HOOKS,
                          "worktree", "remove", "--force", worktree]
        subprocess.run(remove_command, capture_output=True)
        if os.path.lexists(worktree):
            shutil.rmtree(worktree, ignore_errors=True)
            subprocess.run(remove_command, capture_output=True)
        remove_folder(folder)


def remove_folder(folder):
    with IgnoredSignals():
        shutil.rmtree(folder, ignore_errors=True)
        if os.path.exists(folder):
            print(f"\ncost-blame: could not remove {folder}", file=sys.stderr)


