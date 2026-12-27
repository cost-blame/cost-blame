def command_compare(arguments):
    parser = argparse.ArgumentParser(
        prog="git cost-blame compare",
        description="Runs your program as it is now and as it was in a commit, taking turns, and "
                    "says whether it really got cheaper. Options go before the program.")
    parser.add_argument("--with", dest="commit", default="HEAD",
                        help="the commit to compare with (default: the last one, HEAD)")
    parser.add_argument("--runs", type=int, default=5, help="runs of each version (default: 5)")
    parser.add_argument("--yes", action="store_true", help="do not ask before running")
    parser.add_argument("-m", dest="module", action="store_true", help="run a module")
    add_price_options(parser)
    add_while_option(parser)
    add_json_option(parser)
    parser.add_argument("target")
    parser.add_argument("target_arguments", nargs=argparse.REMAINDER)
    options = parser.parse_args(arguments)
    json_output = keep_output_for_json() if options.json else None
    if not FEWEST_RUNS_TO_COMPARE <= options.runs <= 50:
        parser.error(f"--runs must be between {FEWEST_RUNS_TO_COMPARE} and 50")
    python = choose_python(options) or sys.executable
    language = "python" if options.module else language_of(options.target)

    root = forget_git_variables()
    commit = git("rev-parse", "--verify", "--quiet", "--end-of-options",
                 options.commit + "^{commit}", check=False).strip()
    if not commit:
        fail(f"no such commit: {options.commit}")
    changed = git("-C", root, "diff", "--name-only", commit, "--", check=False).strip()
    untracked = git("-C", root, "ls-files", "--others", "--exclude-standard").strip()
    if not changed and not untracked:
        fail(f"your files are the same as in {options.commit}. Use --with to pick an earlier commit")
    script = None
    script_path = None
    if not options.module:
        script = script_among(options.target, options.target_arguments)
        if script is not None:
            script_path = path_in_repo(root, script)
            if not os.path.isfile(script):
                fail(f"no such script: {script}")
    is_new_script = script_path is not None and not git(
        "-C", root, "ls-tree", "--name-only", commit, "--", script_path, check=False).strip()

    module_flag = ["-m"] if options.module else []
    shown_command = shlex.join([*module_flag, options.target, *options.target_arguments])
    if not options.yes:
        ask_once_for_machine(root)
    machine = choose_machine(root, options) if shows_dollars(root, options) else None
    print(f"This runs your program {2 * options.runs} times, half of them in a copy of "
          f"{commit[:7]}:\n\n  {shown_command}\n\nEvery run is real.")
    if not options.yes:
        ask_to_continue()

    clean_up_when_stopped()
    session = os.path.realpath(tempfile.mkdtemp(prefix="cost-blame-"))
    folder = os.path.join(session, commit[:12])
    os.makedirs(folder)
    worktree = copy_path_for(root, folder)
    results = {"before": [], "now": []}
    printed = {"before": set(), "now": set()}
    try:
        start_folder, command_words, problem = prepare_copy(
            root, commit, language, script, script_path, options, is_new_script, worktree)
        if problem is not None:
            fail(f"cannot run {commit[:7]}: {problem}")
        run = [python, os.path.realpath(__file__), "run", "--python-chosen", "--scratch", session]
        if options.while_command:
            run.append(f"--while={options.while_command}")
        plans = {
            "before": ([*run, "--copy-of", root, *module_flag, *command_words], start_folder),
            "now": ([*run, *module_flag, options.target, *options.target_arguments], os.getcwd())}
        for turn in range(options.runs):
            print(f"[{turn + 1}/{options.runs}]", end=" ", flush=True)
            for name in in_turn(["before", "now"], turn):
                command, run_folder = plans[name]
                printed_path = os.path.join(session, "printed.txt")
                result, problem = run_and_measure(command, run_folder, session, printed_path)
                if problem is not None:
                    print(flush=True)
                    version = commit[:7] if name == "before" else "your current files"
                    fail(f"the run of {version} failed: {printable(problem)}")
                results[name].append(result)
                printed[name].add(file_hash(printed_path))
                print(f"{name} {format_cost(result['total'], 'seconds')}  ", end="", flush=True)
            print(flush=True)
    except KeyboardInterrupt:
        print("\ncost-blame: stopped. The temporary copy was removed.", file=sys.stderr)
        sys.exit(130)
    finally:
        remove_worktree(root, worktree, folder)
        remove_folder(session)

    use_color = wants_color(sys.stdout)
    verdict = comparison_verdict(results["before"], results["now"])
    verdict_word, rest = verdict.split(":", 1)
    if compare_runs(results["before"], results["now"]) != "no clear difference":
        went_up = compare_runs(results["before"], results["now"]) == "more expensive"
        colors = "dollars" if machine else "cpu"  # the same as the lines below
        verdict_word = mark_change(verdict_word, went_up, colors, use_color)
    print(f"\n{verdict_word}:{rest}")
    if machine:
        rate = dollars_per_cpu_second(machine) * machine["runs"]
        for name in results:
            for result in results[name]:
                result["dollars_per_second"] = rate
                result["price_note"] = price_note(machine)
        old, new = middle_run(results["before"])["total"], middle_run(results["now"])["total"]
        print(f"In dollars: {format_dollars(old * rate)} -> {format_dollars(new * rate)} for "
              f"{machine['runs']:,.0f} runs on {machine['name']} (estimate).")
    if is_new_script:
        print(f"{script_path} is not in {commit[:7]}, so both used today's copy.")
    if options.while_command:
        same_output = None
        print("Check yourself that it still answers the same: a server's output is not compared.")
    elif len(printed["before"]) > 1 or len(printed["now"]) > 1:
        same_output = None
        print("What it prints differs from run to run, so it cannot tell whether that changed.")
    elif printed["before"] == printed["now"]:
        same_output = True
        print("Both print exactly the same.")
    else:
        same_output = False
        print("WARNING: they print different things. Check that the change is still correct.")
    print(f"\nBefore, in {commit[:7]}:")
    print("\n".join(line_report(middle_run(results["before"]), LINES_AFTER_COMPARE, use_color)))
    print("\nNow:")
    print("\n".join(line_report(middle_run(results["now"]), LINES_AFTER_COMPARE, use_color)))
    if options.json:
        before, now = middle_run(results["before"]), middle_run(results["now"])
        print(json.dumps({
            "verdict": compare_runs(results["before"], results["now"]),
            "change": round(now["total"] / max(before["total"], 1e-9) - 1, 4),
            "same_output": same_output, "compared_with": commit, "runs": options.runs,
            **({"priced_runs": machine["runs"], "machine": machine["name"]} if machine else {}),
            "before": result_for_json(before, LINES_AFTER_RUN),
            "now": result_for_json(now, LINES_AFTER_RUN)}, indent=2), file=json_output, flush=True)


def middle_run(results):
    return sorted(results, key=lambda result: result["total"])[len(results) // 2]


def compare_runs(before, now):
    """Only claims a difference if every run of one version beat every run of the other."""
    old_totals = [result["total"] for result in before]
    new_totals = [result["total"] for result in now]
    old, new = middle_run(before)["total"], middle_run(now)["total"]
    is_big = abs(new - old) >= SMALLEST_REAL_CHANGE * old
    if max(new_totals) < min(old_totals) and is_big:
        return "cheaper"
    if min(new_totals) > max(old_totals) and is_big:
        return "more expensive"
    return "no clear difference"


def comparison_verdict(before, now):
    old, new = middle_run(before)["total"], middle_run(now)["total"]
    change = f"{format_cost(old, 'seconds')} -> {format_cost(new, 'seconds')} of CPU time"
    verdict = compare_runs(before, now)
    if verdict == "cheaper":
        return f"CHEAPER: {1 - new / old:.0%} less, {change}. True in every run."
    if verdict == "more expensive":
        return (f"MORE EXPENSIVE: {new / max(old, 1e-9) - 1:.0%} more, {change}. True in every run.")
    return f"NO CLEAR DIFFERENCE: {change}, but the runs overlap or are under 3% apart."


