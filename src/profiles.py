# ---- Profiles from a running service ----
#
# `git cost-blame read cpu.pprof` shows a profile that another tool took, such as Go's own,
# Pyroscope or Datadog, on the lines of this repo. Nothing is run.

# Code under these is a library's, even where a file of the repo has the same name.
LIBRARY_PATHS = ("/site-packages/", "/dist-packages/", "/node_modules/", "/pkg/mod/",
                 "/usr/local/go/", "/usr/lib/", "/usr/local/lib/")


class DeployedPaths:
    """Finds the file of the repo that a path from another computer stands for."""

    def __init__(self, root):
        self.root = root
        self.files_by_name = defaultdict(list)
        for path in git("-C", root, "ls-files", "-z").split("\0"):
            if path and not SKIPPED_FOLDERS & set(path.split("/")):
                self.files_by_name[path.rsplit("/", 1)[-1]].append(path.split("/"))
        self.known = {}

    def lookup(self, filename):
        if filename not in self.known:
            self.known[filename] = self._resolve(filename.replace("\\", "/"))
        return self.known[filename]

    def _resolve(self, filename):
        if any(part in "/" + filename for part in LIBRARY_PATHS):
            return None
        parts = filename.split("/")
        best_length, best = 0, []
        for candidate in self.files_by_name.get(parts[-1], []):
            length = 0
            while (length < min(len(parts), len(candidate))
                   and parts[-1 - length] == candidate[-1 - length]):
                length += 1
            if length > best_length:
                best_length, best = length, [candidate]
            elif length == best_length:
                best.append(candidate)
        # Two files that fit equally well: better to place nothing than to guess.
        if len(best) != 1:
            return None
        return "/".join(best[0])


def read_profile(profile_file, root):
    """Returns the result of one profile, and the heatmap page made from it."""
    try:
        with open(profile_file, "rb") as source:
            data = source.read()
    except OSError as error:
        fail(f"could not read {profile_file}: {error.strerror}")
    reader = ProfileReader(DeployedPaths(root))
    try:
        read_pprof(data, reader)
    except (ValueError, IndexError, KeyError, TypeError, AttributeError, OSError, EOFError):
        fail(f"{profile_file} is not a CPU profile in the pprof format")
    files = {}
    for (path, line_number), cost in reader.cost_by_line.items():
        full_path = os.path.join(root, path)
        if os.path.isfile(full_path):
            files.setdefault(path, {"hash": file_hash(full_path), "lines": {}})
            files[path]["lines"][str(line_number)] = cost
    result = summarize(reader, root, files)
    add_owners(root, result["lines"][:LINES_AFTER_RUN])
    folder = os.path.join(os.path.dirname(profile_path("cpu")), "profile")
    os.makedirs(folder, exist_ok=True)
    no_price = argparse.Namespace(machine="none", dollars=False)
    page = save_run_page(folder, root, "cpu", current_version(root), reader.total, files, None,
                         no_price)
    if page:
        result["page"] = page
    return result


def profile_report(result, use_color=False):
    total = format_cost(result["total"], "seconds")
    rows = [f"cost-blame: {total} of CPU time in this profile",
            *line_report(result, LINES_AFTER_RUN, use_color)]
    if not result["lines"]:
        rows.append("  None of it was on files of this repo. Run this inside the repo that the "
                    "service was built from.")
    rows += ["", "Line numbers are matched to your files as they are now, so check out the version "
                 "that was running."]
    if "page" in result:
        rows += ["", f"Heatmap: {result['page']}"]
    return rows


def command_read(arguments):
    parser = argparse.ArgumentParser(
        prog="cost-blame read", usage="git cost-blame read [--json] cpu.pprof",
        description="Shows a CPU profile in the pprof format on the lines of this repo.")
    parser.add_argument("profile", help="a CPU profile in the pprof format")
    add_json_option(parser)
    options = parser.parse_args(arguments)
    result = read_profile(options.profile, repo_root())
    if options.json:
        print(json.dumps(result_for_json(result), indent=2))
        return
    print("\n".join(profile_report(result, wants_color(sys.stdout))))
