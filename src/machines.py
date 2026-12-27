def machine_groups(electricity):
    """Every machine with a price, as {provider: {family: [[name, CPUs, dollars an hour, watts]]}}.

    A Mac or PC costs its electricity at full load. Watts are 0 for machines that are rented.
    """
    def owned(prefix, chips):
        return {"": [[prefix + chip, cpus, watts / 1000 * electricity, watts]
                     for chip, cpus, watts in chips]}
    groups = {"Mac": owned("Apple ", MACS), "PC": owned("", PCS)}
    for provider, table in CLOUDS.items():
        groups[provider] = {}
        for line in table.strip().splitlines():
            family, *sizes = line.split(" ")
            machines = []
            for size in sizes:
                name, cpus, hourly = size.split(":")
                machines.append([family.replace("*", name), int(cpus), float(hourly), 0])
            groups[provider][family.replace("*", "").strip(".-")] = machines
    groups["Serverless"] = {"": [[name, 1, hourly, 0] for name, hourly in SERVERLESS.items()]}
    return groups


def machine_key(name):
    """What to type for a machine: `apple-m4-pro`, `m7i.large`, `aws-lambda`."""
    return re.sub(r"^standard_", "", name.strip().lower().replace(" ", "-"))


def machines_by_key(groups):
    found = {}
    for provider, families in groups.items():
        for machines in families.values():
            for name, cpus, hourly, watts in machines:
                found[machine_key(name)] = {
                    "name": name, "provider": provider, "cpus": cpus, "hourly": hourly,
                    "watts": watts}
    return found


def read_first_line(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as source:
            return source.readline().strip()
    except OSError:
        return ""


def ask_cloud(path, header):
    """Asks the cloud machine this runs on for its own size. The address never leaves the machine."""
    import urllib.request
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    request = urllib.request.Request("http://169.254.169.254" + path, headers=header)
    try:
        with opener.open(request, timeout=1) as response:
            return response.read(200).decode("utf-8", "replace").strip()
    except (OSError, ValueError):
        return ""


def this_computer():
    """Returns (provider, name) of the computer this runs on. Either can be empty."""
    if sys.platform == "darwin":
        chip = subprocess.run(["/usr/sbin/sysctl", "-n", "machdep.cpu.brand_string"],
                              capture_output=True, encoding="utf-8").stdout.strip()
        return "Mac", chip.replace(" (Virtual)", "")
    hardware = "/sys/class/dmi/id/"
    maker = read_first_line(hardware + "sys_vendor")
    product = read_first_line(hardware + "product_name")
    if maker == "Amazon EC2":
        return "AWS", product
    if product == "Google Compute Engine":
        machine_type = ask_cloud("/computeMetadata/v1/instance/machine-type",
                                 {"Metadata-Flavor": "Google"})
        return "Google Cloud", machine_type.rpartition("/")[2]
    if read_first_line(hardware + "chassis_asset_tag") == "7783-7084-3265-9085-8269-3286-77":
        size = ask_cloud("/metadata/instance/compute/vmSize?api-version=2021-02-01&format=text",
                         {"Metadata": "true"})
        return "Azure", size.replace("Standard_", "")
    try:
        with open("/proc/cpuinfo", encoding="utf-8", errors="replace") as source:
            model = re.search(r"model name\s*: (.*)", source.read())
    except OSError:
        model = None
    if model is None:
        return "PC", ""
    chip = re.sub(r"\((R|TM)\)", "", model[1])
    for name, _threads, _watts in PCS:
        if re.search(rf"\b{re.escape(name)}\b", chip):
            return "PC", name
    return "PC", chip


def git_setting(root, name):
    return git("-C", root, "config", "--get", name, check=False).strip()


def positive_number(text, name):
    try:
        number = float(text)
    except ValueError:
        number = 0
    if not 0 < number < 1e15:
        fail(f"{name} is {printable(str(text))}, but must be a number above 0")
    return number


def wanted_machine(root, options):
    """The machine asked for now, or else the one the user chose. None means CPU time only."""
    wanted = options.machine or git_setting(root, MACHINE_SETTING)
    return None if wanted == NO_MACHINE else wanted or None


def shows_dollars(root, options):
    return bool(options.dollars or wanted_machine(root, options))


def default_machine():
    """The machine of this computer, or one like it if it has no price. Returns (key, is_this_one)."""
    provider, computer = this_computer()
    detected = machine_key(computer)
    if detected in machines_by_key(machine_groups(ELECTRICITY_PRICE)):
        return detected, True
    return STAND_INS.get(provider, STAND_INS["AWS"]), False


def remember_machine(name):
    """Saves the machine for every project of this user. Returns what is wrong with it, or None."""
    key = machine_key(name)
    machines = machines_by_key(machine_groups(ELECTRICITY_PRICE))
    if key != NO_MACHINE and key not in machines:
        close = difflib.get_close_matches(key, machines, n=3)
        hint = f" Did you mean {' or '.join(close)}?" if close else ""
        return f"there is no price for {printable(name)}.{hint} To see every machine: git cost-blame machines"
    saved = subprocess.run(["git", "config", "--global", MACHINE_SETTING, key], capture_output=True,
                           encoding="utf-8", errors="replace")
    if saved.returncode != 0:
        return f"could not save it: {last_line(saved.stderr)}"
    return None


def ask_for_machine():
    """Asks which machine the code runs on, and remembers it."""
    default, is_this_one = default_machine()
    looks = f"This computer: {default}." if is_this_one else (
        f"There is no price for this computer, so the closest is {default}.")
    print("\nWhich machine does your code run on?\n"
          f"{looks}\n\n"
          f"  Enter          {default}\n"
          "  a name         such as m7i.large or aws-lambda (all of them: git cost-blame machines)\n"
          "  none           CPU time only, no dollars\n", file=sys.stderr)
    for _attempt in range(3):
        print("Machine: ", end="", file=sys.stderr, flush=True)
        try:
            answer = input().strip() or default
        except (EOFError, KeyboardInterrupt):
            print(file=sys.stderr)
            return
        problem = remember_machine(answer)
        if problem is None:
            print("Saved. To change it: git cost-blame machine\n", file=sys.stderr)
            return
        print(problem, file=sys.stderr)


def ask_once_for_machine(root):
    """The first time somebody is there to answer, and no machine was chosen yet."""
    if sys.stdin.isatty() and sys.stderr.isatty() and not git_setting(root, MACHINE_SETTING):
        ask_for_machine()


def command_machine(arguments):
    parser = argparse.ArgumentParser(
        prog="git cost-blame machine",
        description="The machine your code runs on, which the dollars are worked out for. Saved for "
                    "all your projects. For one project only: git config "
                    f"{MACHINE_SETTING} m7i.large")
    parser.add_argument("name", nargs="?", help="such as m7i.large, aws-lambda or none")
    options = parser.parse_args(arguments)
    if options.name:
        problem = remember_machine(options.name)
        if problem:
            fail(problem)
        print(f"cost-blame now uses {machine_key(options.name)}.")
        return
    chosen = git("config", "--get", MACHINE_SETTING, check=False).strip()
    print(f"Chosen machine: {chosen}" if chosen else "No machine chosen yet.")
    if sys.stdin.isatty():
        ask_for_machine()


def choose_machine(root, options):
    """What dollars are based on: the machine asked for, the user's setting, or this computer."""
    electricity = ELECTRICITY_PRICE
    if git_setting(root, ELECTRICITY_SETTING):
        electricity = positive_number(git_setting(root, ELECTRICITY_SETTING),
                                      f"the git setting {ELECTRICITY_SETTING}")
    runs = positive_number(git_setting(root, RUNS_SETTING) or RUNS_PRICED_BY_DEFAULT,
                           f"the git setting {RUNS_SETTING}")
    groups = machine_groups(electricity)
    machines = machines_by_key(groups)
    provider, computer = this_computer()
    detected = machine_key(computer)
    if detected not in machines:
        detected = None
    wanted = wanted_machine(root, options)
    if wanted:
        key = machine_key(wanted)
        if key not in machines:
            close = difflib.get_close_matches(key, machines, n=3)
            hint = f" Did you mean {' or '.join(close)}?" if close else ""
            fail(f"there is no price for {printable(wanted)}.{hint} "
                 "To see every machine: git cost-blame machines")
    else:
        key = detected or STAND_INS.get(provider, STAND_INS["AWS"])
    return {"key": key, **machines[key], "detected": detected, "computer": computer,
            "runs": runs, "electricity": electricity, "groups": groups}


def dollars_per_cpu_second(machine):
    return machine["hourly"] / machine["cpus"] / 3600


def describe_price(machine):
    if machine["watts"]:
        return (f"electricity only: {machine['watts']} W at full load, {machine['cpus']} "
                f"{'cores' if machine['provider'] == 'Mac' else 'threads'}, "
                f"${machine['electricity']:g} a kWh")
    cpus = "one CPU" if machine["cpus"] == 1 else f"{machine['cpus']} CPUs"
    return f"${machine['hourly']:g} an hour for {cpus}"


def price_note(machine):
    note = (f"Estimate: {machine['runs']:,.0f} runs on {machine['name']} "
            f"({describe_price(machine)}).\nCPU time only, at this computer's speed.")
    if machine["detected"] is None:
        note += f"\nThere is no price for {printable(machine['computer'] or 'this computer')} itself."
    return note + "\nTo change the machine: git cost-blame machine"


def command_machines(arguments):
    parser = argparse.ArgumentParser(
        prog="git cost-blame machines", description="Lists the machines that --machine knows. "
        f"To always use one: git config --global {MACHINE_SETTING} m7i.large")
    parser.add_argument("words", nargs="*", help="only names that contain these")
    options = parser.parse_args(arguments)
    groups = machine_groups(ELECTRICITY_PRICE)
    _provider, computer = this_computer()
    detected = machine_key(computer)
    words = [machine_key(word) for word in options.words]
    if detected in machines_by_key(groups):
        print(f"This computer: {detected}")
    else:
        print(f"There is no price for this computer ({printable(computer) or 'unknown'}).")
    print("Dollars for an hour of one CPU, and of the whole machine:")
    found_any = False
    for provider, families in groups.items():
        rows = []
        for family, machines in families.items():
            for name, cpus, hourly, _watts in machines:
                key = machine_key(name)
                names = f"{key} {machine_key(family)} {machine_key(provider)}"
                if all(word in names for word in words):
                    mark = "   this computer" if key == detected else ""
                    rows.append(f"  {key:<22} {hourly / cpus:>8.4f} {hourly:>9.4f}{mark}")
        if not rows:
            continue
        found_any = True
        print(f"\n{provider}")
        if not words and provider in CLOUDS:
            print("\n".join(textwrap.wrap(" ".join(families), 78, initial_indent="  ",
                                          subsequent_indent="  ", break_on_hyphens=False)))
            print(f"  {len(rows)} machines. For their prices: "
                  f"git cost-blame machines {next(iter(families))}")
        else:
            print("\n".join(rows))
    if not found_any:
        fail("no machine with that name has a price")
    print(f"\nOfficial prices, read on {PRICES_READ_ON}: Linux, paid by the hour, in the eastern US "
          "(Google: Iowa).\nMacs and PCs: their electricity at full load.")


