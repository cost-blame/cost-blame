# ---- Swift ----
#
# Built with line numbers, then measured with the same sampler as Rust.

SWIFT_FLAGS_WITH_VALUE = ("-c", "--configuration", "--package-path", "-Xswiftc", "-Xcc",
                          "-Xlinker", "--triple", "--sdk", "--toolchain", "--jobs", "-j")


def measure_swift(target, arguments, reader, folder):
    swift = find_program("swift", "It comes with Xcode, or from swift.org.")
    compiler = find_program("cc", "Swift needs a C compiler too.")
    library = build_sampler(compiler, folder)
    if target.endswith(".swift"):
        executable = build_swift_file(target, reader, folder)
        program_arguments = arguments
    elif arguments[:1] == ["run"]:
        executable, program_arguments = build_swift_package(swift, arguments[1:], reader)
    else:
        fail("for Swift, use `swift run` or a .swift file, such as: git cost-blame swift run")
    return run_sampled(library, executable, program_arguments, {}, reader, folder)


def build_swift_file(script, reader, folder):
    compiler = find_program("swiftc", "It comes with Xcode, or from swift.org.")
    if reader.checkout:
        refuse_files_from(reader.checkout, [os.path.realpath(script)])
    object_file = os.path.join(folder, "program.o")
    executable = os.path.join(folder, "program")
    # In two steps, as the line numbers are read from the object file, which must stay.
    for command in ([compiler, "-O", "-g", "-wmo", "-c", os.path.abspath(script), "-o", object_file],
                    [compiler, "-g", object_file, "-o", executable]):
        if subprocess.run(command, stdout=sys.stderr).returncode != 0:
            fail("swiftc could not build it")
    return executable


def split_swift_run(arguments):
    """Splits what follows `swift run` into (flags, product, program arguments)."""
    index = 0
    while index < len(arguments) and arguments[index].startswith("-"):
        index += 2 if arguments[index] in SWIFT_FLAGS_WITH_VALUE else 1
    product = arguments[index] if index < len(arguments) else None
    return arguments[:index], product, arguments[index + 1:]


def build_swift_package(swift, arguments, reader):
    """Builds the optimized program outside the user's folder. Returns it and its arguments."""
    flags, product, program_arguments = split_swift_run(arguments)
    if not any(flag == "-c" or flag.startswith("--configuration") for flag in flags):
        print("cost-blame: measuring the release build, as debug builds are far slower",
              file=sys.stderr)
        flags = ["-c", "release", *flags]
    workspace = swift_package_folder(flags)
    if reader.checkout:
        refuse_files_from(reader.checkout, [os.path.join(workspace, "Package.swift")])
    # One build folder for each copy of a project, as with Rust. Every swift command is told it,
    # or it would make a .build folder in the project.
    build_folder = rust_target_folder(workspace, reader.scratch if reader.checkout else None)
    described = subprocess.run(
        [swift, "package", "--package-path", workspace, "--scratch-path", build_folder, "describe",
         "--type", "json"], capture_output=True, encoding="utf-8")
    if described.returncode != 0:
        fail(f"swift could not read the package: {described.stderr.strip()}")
    package = json.loads(described.stdout)
    if product is None:
        programs = [target["name"] for target in package["targets"] if target["type"] == "executable"]
        if len(programs) != 1:
            fail("which program? Name it, as with swift run NAME")
        product = programs[0]
    command = [swift, "build", "--scratch-path", build_folder, *flags, "-Xswiftc", "-g"]
    resolved_path = os.path.join(workspace, "Package.resolved")
    had_resolved = os.path.lexists(resolved_path)
    try:
        built = subprocess.run([*command, "--product", product], stdout=sys.stderr)
    finally:
        if not had_resolved and os.path.exists(resolved_path):
            os.remove(resolved_path)  # swift just made it, and nobody asked for it
    if built.returncode != 0:
        fail("swift could not build it")
    shown = subprocess.run([*command, "--show-bin-path"], capture_output=True, encoding="utf-8")
    return os.path.join(shown.stdout.strip(), product), program_arguments


def swift_package_folder(flags):
    """The folder with Package.swift: the one named, or this one, or one above it."""
    for index, flag in enumerate(flags):
        if flag == "--package-path" and index + 1 < len(flags):
            return os.path.abspath(flags[index + 1])
        if flag.startswith("--package-path="):
            return os.path.abspath(flag.split("=", 1)[1])
    folder = os.getcwd()
    while not os.path.isfile(os.path.join(folder, "Package.swift")):
        parent = os.path.dirname(folder)
        if parent == folder:
            fail("there is no Package.swift here")
        folder = parent
    return folder
