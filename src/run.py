def command_run(arguments):
    with measured_run(arguments) as run:
        run()


@contextlib.contextmanager
def measured_run(arguments):
    """Gives a function that runs the script, and measures while it is used."""
    parser = argparse.ArgumentParser(
        prog="cost-blame", usage="git cost-blame [options] program ...",
        description="Runs your program and lists the lines that cost the most. Options go before "
                    "the program; anything after it is passed to it.")
    parser.add_argument("--mem", action="store_true",
                        help="memory held at the peak, instead of CPU time (Python only, slower)")
    add_price_options(parser)
    add_while_option(parser)
    # Set by --while: it stops the program itself, so a stopped run is a finished one.
    parser.add_argument("--stopped-is-done", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("-m", dest="module", action="store_true", help="run a module")
    # Set by --commits: the user's own checkout, which this run must not load code from.
    parser.add_argument("--copy-of", help=argparse.SUPPRESS)
    # Set by --commits: a temporary folder it removes afterwards, even if this run is killed.
    parser.add_argument("--scratch", help=argparse.SUPPRESS)
    # Set by --commits --keep-script: the script is not part of the commit being measured.
    parser.add_argument("--hide-script", action="store_true", help=argparse.SUPPRESS)
    # Set by cost-blame itself, after it chose which Python to use.
    parser.add_argument("--python-chosen", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("target")
    parser.add_argument("target_arguments", nargs=argparse.REMAINDER)
    add_json_option(parser)
    options = parser.parse_args(arguments)
    if options.mem and (options.dollars or options.machine):
        parser.error("dollars come from CPU time, so they do not work with --mem")
    if options.json:
        run_for_json(options)
    if options.while_command:
        run_while(options)
        sys.exit(0)
    python = None if options.python_chosen else choose_python(options)
    if options.mem and __name__ == "__main__":
        python = python or sys.executable
        os.execv(python, [python, "-c", MEMORY_LAUNCHER, os.path.realpath(__file__),
                          *run_arguments(options)])
    if python is not None and python != sys.executable:
        os.execv(python, [python, os.path.realpath(__file__), *run_arguments(options)])

    paths = RepoPaths(repo_root())
    # Before the script runs, so that a typing mistake shows right away.
    if not options.scratch and not options.copy_of:
        ask_once_for_machine(paths.root)
    is_priced = not options.mem and shows_dollars(paths.root, options)
    machine = choose_machine(paths.root, options) if is_priced else None
    kind = "mem" if options.mem else "cpu"
    # Looked up before the script runs, in case it changes the current folder.
    destination = profile_path(kind)
    history_path = profile_path("history")
    language = language_of(options.target)
    if language != "python" and not options.module:
        run_other_language(language, options, paths, destination, history_path, machine)
    meter = choose_memory_meter(paths, options.scratch) if options.mem else CpuMeter(paths)

    script_path = None
    if options.module:
        sys.path[0] = os.getcwd()
        sys.argv = [options.target, *options.target_arguments]
    else:
        script = os.path.realpath(options.target)
        if not os.path.isfile(script):
            fail(f"no such script: {options.target}")
        script_path = paths.lookup(script)
        sys.path[0] = os.path.dirname(script)
        sys.argv = [script, *options.target_arguments]

    # Read before the script runs, in case it edits files or commits.
    version = current_version(paths.root)
    if options.copy_of:
        # A fresh checkout can look edited, for example because of line-ending settings.
        version["dirty"] = False

    # Runs even if the script raises or calls sys.exit, which then carry on as normal.
    succeeded = False
    stopped_by = None
    catch_stop_requests()
    watcher = None if options.mem or options.copy_of else WaitWatcher(paths)
    if watcher:
        watcher.start()
    meter.start()
    try:
        if options.module:
            yield functools.partial(
                runpy.run_module, options.target, run_name="__main__", alter_sys=True)
        else:
            yield functools.partial(runpy.run_path, script, run_name="__main__")
        succeeded = True
    except KeyboardInterrupt as stop:
        stopped_by = getattr(stop, "signal_number", signal.SIGINT)
        succeeded = options.stopped_is_done
        for signal_number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            signal.signal(signal_number, signal.SIG_IGN)  # so that saving is not cut short
        if not options.stopped_is_done:
            print("\ncost-blame: stopped. This is what was measured until then.", file=sys.stderr)
    except SystemExit as exit_request:
        succeeded = exit_request.code in (None, 0)
        raise
    finally:
        meter.stop()
        if watcher:
            watcher.stop()
            meter.waiting = watcher.report(paths.root)
        if options.copy_of and succeeded:
            refuse_code_from(options.copy_of)
        # --commits leaves out failed runs: half a run would look like a cheap commit.
        if succeeded or not options.copy_of:
            meter.is_server_run = options.stopped_is_done or stopped_by is not None
            if options.hide_script:
                # Its line numbers are today's, so they must not be matched to old code.
                meter.cost_by_line = {
                    (path, line): cost for (path, line), cost in meter.cost_by_line.items()
                    if path != script_path}
                script_path = None
            save_profile(meter, paths.root, destination, history_path, kind, version, script_path,
                         options, machine)
    if stopped_by and not options.stopped_is_done:
        sys.exit(128 + stopped_by)


def add_json_option(parser):
    parser.add_argument("--json", action="store_true",
                        help="print the result as JSON; all other output goes to standard error")


def keep_output_for_json():
    """Returns the real standard output. All else that is printed goes to standard error."""
    sys.stdout.flush()
    json_output = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)
    return json_output


def run_for_json(options):
    """Measures in a separate process, so that what the program prints cannot mix with the JSON."""
    with tempfile.TemporaryDirectory(prefix="cost-blame-") as folder:
        options.scratch = folder
        arguments = [word for word in run_arguments(options) if word != "--python-chosen"]
        finished = subprocess.run([sys.executable, os.path.realpath(__file__), *arguments], stdout=2)
        result_path = os.path.join(folder, RESULT_FILE)
        if not os.path.isfile(result_path):
            sys.exit(finished.returncode or "cost-blame: the program ended before it could be measured")
        with open(result_path, encoding="utf-8") as source:
            result = json.load(source)
    print(json.dumps(result_for_json(result), indent=2))
    sys.exit(finished.returncode)


def result_for_json(result, limit=MOST_LINES_REPORTED):
    """One measurement, with the names that scripts can count on."""
    total = max(result["total"], 1e-9)
    lines = []
    for line in result["lines"][:limit]:
        lines.append({"path": line["path"], "line": line["line"], "cost": line["cost"],
                      "share": round(line["cost"] / total, 4), "code": line["code"],
                      "commit": line.get("commit"), "author": line.get("author")})
    answer = {"unit": result["unit"], "total": result["total"],
              "elsewhere": max(0, result["total"] - result["placed"]), "lines": lines}
    if "dollars_per_second" in result:
        answer["dollars"] = result["total"] * result["dollars_per_second"]
        answer["dollars_note"] = result["price_note"]
    if "note" in result:
        answer["note"] = result["note"]
    if "startup" in result:
        answer["startup"] = result["startup"]
    for name in ("libraries", "handlers"):
        if result.get(name):
            answer[name] = result[name]
    if "waiting" in result:
        answer["waiting"] = result["waiting"]
    if "page" in result:
        answer["page"] = result["page"]
    return answer


def run_arguments(options):
    """Builds the same `run` command again, for the Python that was chosen."""
    arguments = ["run", "--python-chosen"]
    if options.mem:
        arguments.append("--mem")
    if options.dollars:
        arguments.append("--dollars")
    if options.machine:
        arguments += ["--machine", options.machine]
    if options.scratch:
        arguments += ["--scratch", options.scratch]
    if options.copy_of:
        arguments += ["--copy-of", options.copy_of]
    if options.hide_script:
        arguments.append("--hide-script")
    if options.module:
        arguments.append("-m")
    if options.while_command:
        arguments.append(f"--while={options.while_command}")
    if options.stopped_is_done:
        arguments.append("--stopped-is-done")
    return [*arguments, options.target, *options.target_arguments]


