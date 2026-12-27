def agent_setups():
    """The coding agents on this computer, and how each of them adds a plugin."""
    cost_blame = shutil.which("git-cost-blame") or os.path.realpath(__file__)
    server = {"command": cost_blame, "args": ["mcp"]}
    repo = os.environ.get("COST_BLAME_REPO", GITHUB_REPO)
    if os.path.isdir(repo):
        repo = os.path.abspath(repo)
    repo_address = repo if os.path.isdir(repo) else f"https://github.com/{repo}"
    commands_by_agent = {
        "Claude": [["claude", "plugin", "marketplace", "add", repo],
                   ["claude", "plugin", "install", "cost-blame@cost-blame"]],
        "Codex": [["codex", "plugin", "marketplace", "add", repo],
                  ["codex", "plugin", "add", "cost-blame@cost-blame"]],
        "GitHub Copilot": [["copilot", "plugin", "marketplace", "add", repo],
                           ["copilot", "plugin", "install", "cost-blame@cost-blame"]],
        # Gemini refuses to install what is already there, so then it is updated.
        "Gemini": [["gemini", "extensions", "update", "cost-blame"]]
                  if os.path.isdir(os.path.expanduser("~/.gemini/extensions/cost-blame"))
                  else [["gemini", "extensions", "install", repo_address]],
        "VS Code": [["code", "--add-mcp", json.dumps({"name": "cost-blame", **server})]]}
    found = {agent: commands for agent, commands in commands_by_agent.items()
             if shutil.which(commands[0][0])}
    cursor_folder = os.path.expanduser("~/.cursor")
    cursor_settings = os.path.join(cursor_folder, "mcp.json") if os.path.isdir(cursor_folder) else None
    return found, cursor_settings, server


def command_setup(arguments):
    parser = argparse.ArgumentParser(
        prog="git cost-blame setup",
        description="Adds cost-blame to the coding agents on this computer: Claude, Codex, GitHub "
                    "Copilot, Gemini, VS Code and Cursor.")
    parser.add_argument("--yes", action="store_true", help="do not ask first")
    parser.add_argument("--machine", help="the machine your code runs on, such as m7i.large")
    options = parser.parse_args(arguments)
    if options.machine:
        problem = remember_machine(options.machine)
        if problem:
            fail(problem)
    elif not options.yes:
        ask_once_for_machine(".")
    if not git("config", "--get", MACHINE_SETTING, check=False).strip():
        print(f"Ask the user which machine their code runs on, then: git cost-blame machine NAME\n"
              f"Until then dollars are not shown. This computer: {default_machine()[0]}\n")
    found, cursor_settings, server = agent_setups()
    if not found and cursor_settings is None:
        fail(f"found no coding agent here. For others, see https://github.com/{GITHUB_REPO}#agents")
    print("This adds cost-blame to the coding agents on this computer:\n")
    for agent, commands in found.items():
        for command in commands:
            print(f"  {agent}: {shlex.join(command)}")
    if cursor_settings is not None:
        print(f"  Cursor: adds it to {cursor_settings}")
    print(flush=True)
    if not options.yes:
        ask_to_continue()

    problems = {}
    # From an empty folder, so that no agent takes the user's project for something to set up or trust.
    with tempfile.TemporaryDirectory(prefix="cost-blame-") as empty_folder:
        for agent, commands in found.items():
            # Only the last command counts: adding a marketplace that is already there can fail.
            for command in commands:
                if options.yes and agent == "Gemini" and command[2] == "install":
                    command = [*command, "--consent"]  # or it asks again
                print(f"\n> {shlex.join(command)}", flush=True)
                exit_code = subprocess.run(command, cwd=empty_folder).returncode
            problems[agent] = f"exit code {exit_code}, see above" if exit_code else None
    if cursor_settings is not None:
        problems["Cursor"] = add_to_cursor(cursor_settings, server)
    print()
    for agent, problem in problems.items():
        print(f"{agent}: {'did not work: ' + problem if problem else 'ready'}")
    if None in problems.values():
        print('\nStart a new chat there, and ask: "Find the slowest line of app.py and make it cheaper."')
    if any(problems.values()):
        sys.exit(1)


def add_to_cursor(settings_path, server):
    """Adds one server and keeps everything else. Returns what went wrong, or None."""
    settings = {}
    if os.path.exists(settings_path):
        try:
            with open(settings_path, encoding="utf-8") as source:
                settings = json.load(source)
            settings.setdefault("mcpServers", {})["cost-blame"] = server
        except (OSError, ValueError, AttributeError, TypeError):
            return f"{settings_path} could not be read, so it was not changed"
    settings.setdefault("mcpServers", {})["cost-blame"] = server
    settings_path = os.path.realpath(settings_path)
    descriptor, new_path = tempfile.mkstemp(dir=os.path.dirname(settings_path))  # only for this user
    with os.fdopen(descriptor, "w", encoding="utf-8") as output:
        json.dump(settings, output, indent=2)
        output.write("\n")
    if os.path.exists(settings_path):
        shutil.copymode(settings_path, new_path)
    os.replace(new_path, settings_path)
    return None


