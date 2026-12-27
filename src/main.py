

def move_commits_first(arguments):
    """Turns `app.py --commits 5 --yes` into `5 --yes app.py`."""
    position = next(n for n, word in enumerate(arguments) if word in COMMITS_WORDS[:2])
    program, options = arguments[:position], arguments[position + 1:]
    is_only_options = all(word.startswith("-") for word in options[1:])
    if options and not is_only_options:
        fail("put --commits first: git cost-blame --commits 5 [options] program ...")
    return options + program


def main():
    arguments = sys.argv[1:]
    if not arguments or arguments[0] in ("-h", "--help", "help"):
        print(__doc__.strip())
    elif arguments[0] == "--version":
        print(f"cost-blame {VERSION}")
    elif arguments[0] == "run":
        command_run(arguments[1:])
    elif arguments[0] == "machine":
        command_machine(arguments[1:])
    elif arguments[0] == "machines":
        command_machines(arguments[1:])
    elif arguments[0] in COMMITS_WORDS:
        command_commits(arguments[1:])
    elif arguments[0] == "read":
        command_read(arguments[1:])
    elif arguments[0] == "compare":
        command_compare(arguments[1:])
    elif arguments[0] == "setup":
        command_setup(arguments[1:])
    elif arguments[0] == "mcp":
        McpServer().serve()
    elif "--commits" in arguments or "-commits" in arguments:
        command_commits(move_commits_first(arguments))
    else:
        command_run(arguments)


if __name__ == "__main__":
    main()
