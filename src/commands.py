def choose_python(options):
    """Finds the Python that has the project's packages. Returns None for other languages.

    cost-blame may be installed with a Python of its own, which does not have them. Also takes the
    word `python` off the command, as in `cost-blame python app.py`.
    """
    use_typed_command(options)
    named_python = None
    if re.fullmatch(r"python[\d.]*", os.path.basename(options.target)):
        named_python = options.target
        words = options.target_arguments
        if words[:1] == ["-m"]:
            options.module = True
            words = words[1:]
        if not words or words[0].startswith("-"):
            fail("after python, give a script or -m and a module, without other options")
        options.target, options.target_arguments = words[0], words[1:]
    if not options.module and language_of(options.target) != "python":
        return None
    keep_in_one_process(options)

    python = None
    if named_python is not None and os.sep in named_python:
        python = os.path.abspath(named_python)
    environment_folder = project_environment([os.getcwd(), repo_root()])
    if python is None and environment_folder is not None:
        python = os.path.join(environment_folder, "python")
    if python is None and (named_python is not None or has_own_environment()):
        own_folder = os.path.dirname(sys.executable) if has_own_environment() else None
        search = [folder for folder in os.environ.get("PATH", "").split(os.pathsep)
                  if folder != own_folder]
        python = shutil.which(named_python or "python3", path=os.pathsep.join(search))
        if python is None and named_python == "python":  # macOS only has python3
            python = shutil.which("python3", path=os.pathsep.join(search))
        if python is None and named_python is not None:
            fail(f"could not find {named_python}")
    if python is None and options.module and options.target in PYTHON_COMMANDS.values():
        commands = {module: command for command, module in PYTHON_COMMANDS.items()}
        python = python_of_program(commands[options.target])
    if python is None or python == sys.executable:
        return sys.executable
    checked = subprocess.run([python, "-c", "import sys; print(sys.version_info >= (3, 9))"],
                             capture_output=True, encoding="utf-8")
    if checked.stdout.strip() != "True":
        fail(f"{python} does not work, or is older than Python 3.9")
    return python


PACKAGE_RUNNERS = ("npm", "pnpm", "yarn")
SHELL_SYNTAX = re.compile(r"&&|\|\||[;|<>`$*]")
# Test runners that start more processes by default. Only the first one can be measured.
ONE_PROCESS_FLAGS = {"jest": ["--runInBand"], "vitest": ["--pool=threads"]}


# Commands that start a Python app. Each is run as the module behind it, so that it gets measured.
PYTHON_COMMANDS = {
    "pytest": "pytest", "uvicorn": "uvicorn", "flask": "flask", "fastapi": "fastapi",
    "hypercorn": "hypercorn", "django-admin": "django"}
# These start other processes to run your code, and only the process that is started is measured.
WORKER_SERVERS = {"gunicorn", "uwsgi"}


def project_environment(folders):
    """The folder with `python` of the virtual environment in use here, or None."""
    environments = [os.environ.get("VIRTUAL_ENV")]
    environments += [os.path.join(folder, name) for folder in folders for name in (".venv", "venv")]
    for environment in environments:
        if environment:
            programs = os.path.join(os.path.abspath(environment), "bin")
            if os.path.exists(os.path.join(programs, "python")):
                return programs
    return None


def use_typed_command(options):
    """Turns what people type, such as `pytest` or `npm test`, into something to measure."""
    if options.module:
        return
    is_command = not os.path.exists(options.target)
    if options.target in PYTHON_COMMANDS and is_command:
        options.target = PYTHON_COMMANDS[options.target]
        options.module = True
    elif options.target in WORKER_SERVERS and is_command:
        fail(f"{options.target} runs your code in worker processes, which are not measured. Start "
             "the app with one process instead, such as `uvicorn app:app`, `flask --app app run` "
             "or `python app.py`")
    elif options.target in PACKAGE_RUNNERS and not os.path.exists(options.target):
        words = package_script_command(options.target, options.target_arguments)
        options.target, options.target_arguments = words[0], words[1:]


def is_flask_debug_set():
    """Whether debug mode, which reloads, is switched on outside the command."""
    values = [os.environ.get("FLASK_DEBUG", "")]
    for name in (".flaskenv", ".env"):
        if os.path.isfile(name):
            with open(name, encoding="utf-8", errors="replace") as source:
                values += re.findall(r"^\s*(?:export\s+)?FLASK_DEBUG\s*=\s*(\S+)", source.read(), re.MULTILINE)
    return any(value.strip("\"'").lower() in ("1", "true", "yes", "on") for value in values)


def keep_in_one_process(options):
    """Switches off automatic reloading, which would run your code in a process not measured."""
    words = list(options.target_arguments)
    name = options.target if options.module else os.path.basename(options.target)
    if name == "uvicorn":
        words = [word for word in words if word != "--reload"]
    elif name == "flask" and "run" in words:
        # Debug mode can also be on in a .flaskenv file, so this is always said.
        is_reload_asked_for = "--reload" in words or "--debug" in words or is_flask_debug_set()
        words = [word for word in words if word != "--reload"]
        if "--no-reload" not in words:
            words.append("--no-reload")
        if not is_reload_asked_for:
            options.target_arguments = words
    elif name == "fastapi" and words[:1] == ["dev"] and "--no-reload" not in words:
        words = [*(word for word in words if word != "--reload"), "--no-reload"]
    elif name in ("django", "manage.py") and words[:1] == ["runserver"]:
        if "--noreload" not in words:
            words.append("--noreload")
    if words != options.target_arguments:
        options.target_arguments = words
        print("cost-blame: auto-reload is off while measuring, so that your code runs here",
              file=sys.stderr)


def package_script_command(runner, arguments):
    """The Node command behind `npm test` or `npm run name`, from package.json."""
    if arguments[:1] == ["run"]:
        arguments = arguments[1:]
    name, extra = (arguments[0], arguments[1:]) if arguments else ("", [])
    try:
        with open("package.json", encoding="utf-8") as source:
            script = json.load(source)["scripts"][name]
        words = shlex.split(script)
    except (OSError, ValueError, KeyError, TypeError):
        fail(f"there is no script called {printable(name) or 'that'} in package.json here")
    while words and re.fullmatch(r"[A-Za-z_]\w*=.*", words[0]):
        variable, _equals, value = words.pop(0).partition("=")
        os.environ[variable] = value
    if extra[:1] == ["--"]:
        extra = extra[1:]
    hint = f"`{runner} {name}` runs: {printable(script)}\n  Give the part to measure, such as: " \
           "git cost-blame node app.js"
    if not words or SHELL_SYNTAX.search(script):
        fail(hint)
    program, rest = words[0], words[1:]
    # nodemon restarts the file when it changes, in a process of its own.
    if program == "nodemon" and len(rest) == 1 and rest[0].endswith(JAVASCRIPT_ENDINGS):
        program = "node"
    if program == "node":
        if "--test" in rest:
            rest = [*node_test_flags(), *rest]
        return ["node", *rest, *extra]
    installed = os.path.join("node_modules", ".bin", program)
    if not os.path.exists(installed) or not is_node_script(installed):
        fail(hint)
    path = os.path.relpath(os.path.realpath(installed))
    return ["node", path, *rest, *ONE_PROCESS_FLAGS.get(program, []), *extra]


def node_test_flags():
    """Makes `node --test` run the tests itself, instead of in processes that are not measured."""
    for flag in ("--test-isolation=none", "--experimental-test-isolation=none"):
        if subprocess.run(["node", flag, "--version"], capture_output=True).returncode == 0:
            return [flag]
    return []


def is_node_script(path):
    return os.path.realpath(path).endswith(JAVASCRIPT_ENDINGS) or "node" in read_first_line(path)


def python_of_program(name):
    """The Python that an installed command such as pytest starts with, or None."""
    program = shutil.which(name)
    first_line = read_first_line(program) if program else ""
    words = str(first_line).lstrip("#!").split()
    if words and os.path.isabs(words[0]) and "python" in os.path.basename(words[0]):
        return words[0]
    return None


def has_own_environment():
    """Whether cost-blame was installed on its own, with pipx, `uv tool` or uvx."""
    is_tool = any(os.path.exists(os.path.join(sys.prefix, name))
                  for name in ("pipx_metadata.json", "uv-receipt.toml"))
    return is_tool or os.path.join("uv", "archive-") in sys.prefix


JAVASCRIPT_ENDINGS = (".js", ".mjs", ".cjs", ".ts", ".mts", ".cts")
# Flags of `go run` whose value is a separate word, so that it is not taken for the package.
GO_FLAGS_WITH_VALUE = {
    "-p", "-asmflags", "-buildmode", "-compiler", "-covermode", "-coverpkg", "-gccgoflags",
    "-gcflags", "-installsuffix", "-ldflags", "-mod", "-modfile", "-pgo", "-pkgdir", "-tags"}
GO_FLAGS_REFUSED = {"-C", "-exec", "-o", "-overlay", "-toolexec"}
FEW_GO_SAMPLES = 20
UNSUPPORTED_RUNNERS = {
    "npm", "npx", "yarn", "pnpm", "bun", "deno", "tsx", "ts-node", "uv", "uvx", "poetry", "make",
    "gradle", "gradlew", "mvn", "mvnw", "ruby", "docker"}


def language_of(target):
    if target in UNSUPPORTED_RUNNERS and not os.path.exists(target):
        fail(f"cannot measure `{target}`. Give the file it runs instead, such as: "
             "git cost-blame app.ts")
    if target == "node" or target.endswith(JAVASCRIPT_ENDINGS):
        return "node"
    if target == "go" or target.endswith(".go"):
        return "go"
    if target == "cargo":
        return "rust"
    if target == "swift" or target.endswith(".swift"):
        return "swift"
    if target == "java" or target.endswith(".kt"):
        return "jvm"
    if os.path.isdir(target):
        if os.path.isfile(os.path.join(target, "Cargo.toml")):
            fail("for Rust, type what you would normally run, such as: git cost-blame cargo run")
        if any(name.endswith(".go") for name in os.listdir(target)):
            return "go"
    return "python"


NODE_FLAGS_WITH_VALUE = {
    "-r", "--require", "--import", "--loader", "--experimental-loader", "-C", "--conditions",
    "--env-file", "--env-file-if-exists", "--input-type", "--title", "--test-reporter",
    "--test-reporter-destination", "--test-name-pattern", "--test-skip-pattern"}


def script_among(target, arguments):
    """The script file in a command such as `node --flag app.js`, or None if there is none."""
    language = language_of(target)
    if language == "python" or target.endswith((*JAVASCRIPT_ENDINGS, ".go", ".swift", ".kt")):
        return target
    if language == "node":
        endings = JAVASCRIPT_ENDINGS
    elif language == "go" and arguments[:1] == ["run"]:
        endings = (".go",)
    else:
        return None
    is_value = False
    for argument in arguments:
        if is_value:
            is_value = False
            continue
        is_value = language == "node" and argument in NODE_FLAGS_WITH_VALUE
        if argument.endswith(endings) and not argument.startswith("-"):
            return argument
    return None


