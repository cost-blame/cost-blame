def blame(root, path, commit=None, numbers=()):
    """Returns {line number: (short commit, author)} for the file on disk, or at a commit."""
    revision = [commit] if commit else []
    revision += [f"-L{number},{number}" for number in numbers]  # all lines, if none are named
    output = git("-C", root, "blame", "--line-porcelain", *revision, "--", path, check=False)
    owners = {}
    commit = author = ""
    line_number = 0
    expecting_header = True
    for line in split_lines(output):
        if expecting_header:
            fields = line.split()
            commit = fields[0]
            line_number = int(fields[2])
            expecting_header = False
        elif line.startswith("author "):
            author = line[len("author "):]
        elif line.startswith("\t"):
            if set(commit) == {"0"}:
                owners[line_number] = ("-" * 7, "uncommitted")
            else:
                owners[line_number] = (commit[:7], author)
            expecting_header = True
    return owners


def add_price_options(parser):
    parser.add_argument("--dollars", action="store_true",
                        help=f"what {RUNS_PRICED_BY_DEFAULT:,} runs cost on this computer")
    parser.add_argument("--machine", help="dollars on this machine, such as m7i.large "
                                          "(to see them all: git cost-blame machines)")


def new_version(entry, code):
    return {
        "label": "edits" if entry["dirty"] else entry["commit"][:7],
        "commit": "" if entry["dirty"] else entry["commit"],
        "subject": "Uncommitted edits" if entry["dirty"] else entry["subject"],
        "author": "" if entry["dirty"] else entry["author"],
        "code": split_lines(code),
        "lines": {},
        "total": {},
    }


def versions_at(root, path, commits, kinds):
    """One column per commit, in the order given, even where the file cost nothing."""
    entries_by_commit = defaultdict(list)
    for entry in load_history():
        if not entry["dirty"] and entry["kind"] in kinds:
            entries_by_commit[entry["commit"]].append(entry)
    versions = []
    for commit in commits:
        # Empty if the file did not exist yet, which the map draws as stripes.
        code = git("-C", root, "show", f"{commit}:{path}", check=False)
        version = new_version(entries_by_commit[commit][0], code.replace("\r\n", "\n"))
        for entry in entries_by_commit[commit]:
            measured_file = entry["files"].get(path, {"lines": {}})
            version["lines"][entry["kind"]] = measured_file["lines"]
            version["total"][entry["kind"]] = entry["total"]
        versions.append(version)
    return versions


def align_versions(versions):
    """Merges every version into one list of rows. A row holds its line number per version."""
    rows = []
    previous_code = []
    previous_rows = []
    for index, version in enumerate(versions):
        code = version["code"]
        version_rows = [None] * len(code)
        matcher = difflib.SequenceMatcher(None, previous_code, code, autojunk=False)
        for tag, old_start, old_end, new_start, new_end in matcher.get_opcodes():
            if tag == "equal":
                for offset in range(old_end - old_start):
                    version_rows[new_start + offset] = previous_rows[old_start + offset]
                continue
            # Added lines go right after whatever they replaced or followed.
            position = 0
            if old_end > 0:
                last_old_row = previous_rows[old_end - 1]
                position = next(n for n, row in enumerate(rows) if row is last_old_row) + 1
            for new_line in range(new_start, new_end):
                row = {"code": code[new_line], "numbers": {}}
                rows.insert(position, row)
                position += 1
                version_rows[new_line] = row
        for line_index, row in enumerate(version_rows):
            row["numbers"][index] = line_index + 1
        previous_code = code
        previous_rows = version_rows
    return rows


def map_data(root, path, versions, options, machine):
    rows = align_versions(versions)
    owners_by_version = [blame(root, path, version["commit"] or None) for version in versions]
    for row in rows:
        newest = max(row["numbers"])
        owner = owners_by_version[newest].get(row["numbers"][newest], ("", "untracked"))
        row["owner"] = f"{owner[1]} {owner[0]}".strip()
        for kind in ("cpu", "mem"):
            costs = []
            for index, version in enumerate(versions):
                number = row["numbers"].get(index)
                if kind not in version["lines"] or number is None:
                    costs.append(None)
                else:
                    costs.append(version["lines"][kind].get(str(number), 0))
            row[kind] = costs
        row["number"] = row["numbers"].get(len(versions) - 1)
        del row["numbers"]
    columns = []
    for version in versions:
        columns.append({key: version[key] for key in ("label", "subject", "author", "total")})
    return {"path": path, "project": os.path.basename(root), "versions": columns, "rows": rows,
            "machine": machine, "pricesReadOn": PRICES_READ_ON,
            "dollarsAsked": shows_dollars(root, options)}


def add_other_files(data, root, paths, versions_of, options, machine):
    """Puts more files on the page, so that the costliest lines of the project can be found."""
    data["otherFiles"] = []
    for path in paths[:FILES_ON_PAGE - 1]:
        other = map_data(root, path, versions_of(path), options, machine)
        data["otherFiles"].append({key: other[key] for key in ("path", "project", "versions", "rows")})


def write_map(data, output_path):
    embedded = json.dumps(data).replace("<", "\\u003c")
    with open(output_path, "w", encoding="utf-8") as output:
        output.write(MAP_PAGE.replace("__RAMPS__", json.dumps(RAMPS)).replace("__CHEAPER_STEP__", str(CHEAPER_STEP))
                     .replace("__DATA__", embedded))


def print_map(data):
    """Draws the heatmap in the terminal: lines go down, commits go across."""
    width = min(shutil.get_terminal_size((100, 24)).columns, 160)
    kinds = [kind for kind in ("cpu", "mem")
             if any(kind in version["total"] for version in data["versions"])]
    for kind in kinds:
        print("\n" + "\n".join(terminal_map(data, kind, width, wants_color(sys.stdout))))


