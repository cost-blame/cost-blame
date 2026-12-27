def split_off_startup(meter):
    """Takes what a server spent before it listened out of what it cost to do its work.

    Returns what was taken out, or None.
    """
    startup = getattr(meter, "startup", None)
    if startup is None or not meter.is_server_run:
        return None
    seconds, cost_by_line = startup
    for line, cost in cost_by_line.items():
        remaining = meter.cost_by_line.get(line, 0.0) - cost
        if remaining > 1e-9:
            meter.cost_by_line[line] = remaining
        else:
            meter.cost_by_line.pop(line, None)
    seconds = min(seconds, meter.total)
    meter.total -= seconds
    return seconds, cost_by_line


def save_profile(meter, root, destination, history_path, kind, version, script_path, options,
                 machine):
    startup = split_off_startup(meter)
    files = {}
    if script_path is not None:
        # Listed even if it was too quick to sample, so its cost shows as 0, not missing.
        full_path = os.path.join(root, script_path)
        if os.path.isfile(full_path):
            files[script_path] = {"hash": file_hash(full_path), "lines": {}}
    for (path, line_number), cost in meter.cost_by_line.items():
        full_path = os.path.join(root, path)
        if not os.path.isfile(full_path):
            continue
        if path not in files:
            files[path] = {"hash": file_hash(full_path), "lines": {}}
        files[path]["lines"][str(line_number)] = cost
    write_json(destination, {"total": meter.total, "files": files})
    version["missed_peak"] = meter.missed_peak
    save_to_history(history_path, kind, version, meter.total, files, root)
    if (options.while_command or options.stopped_is_done) and not any(meter.cost_by_line.values()):
        print("cost-blame: none of the time was on your files. If the program runs your code in "
              "another process, such as with auto-reload or workers, switch that off.",
              file=sys.stderr)
    result = summarize(meter, root, files)
    add_where_else(result, meter, root)
    if startup is not None:
        result["startup"] = startup_report(root, *startup)
    if machine is not None:
        result["dollars_per_second"] = dollars_per_cpu_second(machine) * machine["runs"]
        result["price_note"] = price_note(machine)
    if getattr(meter, "note", None):
        result["note"] = meter.note
    if getattr(meter, "waiting", None):
        result["waiting"] = meter.waiting
    if not options.copy_of:
        add_owners(root, result["lines"][:LINES_AFTER_RUN])
        page = save_run_page(os.path.dirname(destination), root, kind, version, meter.total, files,
                             script_path, options, result.get("waiting"))
        if page:
            result["page"] = page
    if options.scratch:
        # Tells --commits that this very run was measured, and not some earlier one.
        write_json(os.path.join(options.scratch, RESULT_FILE), result)
        return
    use_color = wants_color(sys.stderr)
    print("\n" + "\n".join(run_report(result, LINES_AFTER_RUN, use_color)), file=sys.stderr)


def add_where_else(result, meter, root):
    """For Python: the libraries behind the time on no line, and a server's busiest functions."""
    sampled_total = getattr(meter, "sampled_total", 0)
    if not sampled_total:
        return
    libraries = sorted(meter.seconds_by_library.items(), key=lambda item: -item[1])
    result["libraries"] = [{"name": name, "share": round(seconds / sampled_total, 4)}
                           for name, seconds in libraries[:3] if seconds >= 0.02 * sampled_total]
    if not getattr(meter, "is_server_run", False):
        return
    handlers = []
    ordered = sorted(meter.seconds_by_handler.items(), key=lambda item: -item[1])
    for (path, number, name), seconds in ordered[:LINES_AFTER_COMPARE]:
        full_path = os.path.join(root, path)
        if seconds < 0.02 * sampled_total or not os.path.isfile(full_path):
            continue
        with open(full_path, encoding="utf-8", errors="replace") as source:
            code_lines = split_lines(source.read())
        code = code_lines[number - 1].strip() if 0 < number <= len(code_lines) else ""
        handlers.append({"path": path, "line": number, "function": name,
                         "share": round(seconds / sampled_total, 4), "code": code})
    result["handlers"] = handlers


def startup_report(root, total, cost_by_line):
    """What starting a server took, and the lines that took most of it."""
    lines = []
    ordered = sorted(cost_by_line.items(), key=lambda item: -item[1])
    for (path, number), cost in ordered:
        full_path = os.path.join(root, path)
        if len(lines) == LINES_AFTER_COMPARE or cost < 0.05 * total or not os.path.isfile(full_path):
            break
        with open(full_path, encoding="utf-8", errors="replace") as source:
            code_lines = split_lines(source.read())
        code = code_lines[number - 1].strip() if number <= len(code_lines) else ""
        lines.append({"path": path, "line": number, "cost": cost, "code": code})
    return {"total": total, "lines": lines}


def save_run_page(folder, root, kind, version, total, files, script_path, options, waiting=None):
    """A heatmap of this run alone: one column. The file that cost the most comes first.

    It goes in the git folder, as nobody asked for a new file in theirs. Returns its path, or None.
    """
    if not files:
        return None
    cost_by_file = {name: sum(measured["lines"].values()) for name, measured in files.items()}
    paths = sorted(files, key=lambda name: (cost_by_file[name], name == script_path), reverse=True)
    # What the other kind measured, if it was measured on this very code.
    earlier = None
    other = "cpu" if kind == "mem" else "mem"
    other_path = os.path.join(folder, f"{other}.json")
    if os.path.isfile(other_path):
        with open(other_path) as source:
            earlier = json.load(source)
        shared = [name for name in files if name in earlier["files"]]
        if any(earlier["files"][name]["hash"] != files[name]["hash"] for name in shared):
            earlier = None

    def column_of(path):
        with open(os.path.join(root, path), encoding="utf-8", errors="replace") as source:
            code = source.read().replace("\r\n", "\n")
        column = new_version(version, code)
        column["lines"][kind] = files[path]["lines"]
        column["total"][kind] = total
        if earlier is not None and path in earlier["files"]:
            column["lines"][other] = earlier["files"][path]["lines"]
            column["total"][other] = earlier["total"]
        return [column]

    try:
        machine = choose_machine(root, options)
        data = map_data(root, paths[0], column_of(paths[0]), options, machine)
        add_other_files(data, root, paths[1:], column_of, options, machine)
        if waiting:
            data["waiting"] = waiting
        page = os.path.join(folder, "run.html")
        write_map(data, page)
    except OSError:
        return None  # the measurement is worth more than the page
    return page


def add_owners(root, lines):
    """Adds who last changed each line, and in which commit."""
    numbers_by_path = defaultdict(list)
    for line in lines:
        numbers_by_path[line["path"]].append(line["line"])
    for path, numbers in numbers_by_path.items():
        owners = blame(root, path, numbers=numbers)
        for line in lines:
            if line["path"] == path:
                commit, author = owners.get(line["line"], ("-" * 7, "untracked"))
                line["owner"] = f"{commit} {printable(author[:16])}"
                if commit.strip("-"):
                    line["commit"], line["author"] = commit, author


def run_report(result, limit, use_color=False):
    """What a run cost in total, and its most expensive lines."""
    total = format_cost(result["total"], result["unit"]) + missed_peak_note(result["missed_peak"])
    if "dollars_per_second" in result:
        dollars = format_dollars(result["total"] * result["dollars_per_second"])
        heading = f"cost-blame: {dollars}, from {total} of CPU time a run"
    elif result["unit"] == "bytes":
        heading = f"cost-blame: {total} held at the peak"
    else:
        heading = f"cost-blame: {total} of CPU time"
    rows = [heading, *line_report(result, limit, use_color)]
    if result.get("handlers"):
        rows += ["", "Which of your functions the work was for:"]
        for handler in result["handlers"]:
            rows.append(f"  {handler['share']:>4.0%}  {printable(handler['path'])}:{handler['line']}  "
                        f"{printable(handler['function'])}()  {printable(handler['code'])[:80]}")
    if result["unit"] == "seconds" and result["total"] < SHORT_RUN and not result["is_rough"]:
        rows.append("  This was a short run, so small lines are uncertain. Give it more work.")
    if "price_note" in result:
        rows += ["", result["price_note"]]
    if "startup" in result:
        rows += ["", f"Start-up took {format_cost(result['startup']['total'], 'seconds')} of CPU time "
                     "before the server listened. It is not counted above."]
        for line in result["startup"]["lines"]:
            rows.append(f"  {format_cost(line['cost'], 'seconds'):>8}  "
                        f"{printable(line['path'])}:{line['line']}  {printable(line['code'])[:100]}")
    if "waiting" in result:
        rows += ["", f"Also spent {format_cost(result['waiting']['total'], 'seconds')} waiting, "
                     "which is not CPU time:"]
        for line in result["waiting"]["lines"]:
            rows.append(f"  {format_cost(line['seconds'], 'seconds'):>8}  "
                        f"{printable(line['path'])}:{line['line']}  {printable(line['code'])[:100]}")
    if "note" in result:
        rows += ["", result["note"]]
    if "page" in result:
        rows += ["", f"Heatmap: {result['page']}"]
    return rows


def summarize(meter, root, files):
    lines = []
    for path, measured_file in files.items():
        with open(os.path.join(root, path), encoding="utf-8", errors="replace") as source:
            code_lines = split_lines(source.read())
        for number, cost in measured_file["lines"].items():
            code = code_lines[int(number) - 1] if int(number) <= len(code_lines) else ""
            if cost > 0:
                lines.append({"path": path, "line": int(number), "cost": cost, "code": code.strip()})
    lines.sort(key=lambda line: -line["cost"])
    return {"total": meter.total, "unit": meter.unit, "missed_peak": meter.missed_peak,
            "is_rough": getattr(meter, "is_rough", False),
            "placed": sum(line["cost"] for line in lines), "lines": lines[:MOST_LINES_REPORTED]}


def line_report(result, limit, use_color=False):
    """The most expensive lines, as rows of text."""
    total = max(result["total"], 1e-9)
    rate, unit = result.get("dollars_per_second", 1.0), result["unit"]
    colors = "mem" if unit == "bytes" else "cpu"
    if "dollars_per_second" in result:
        unit = colors = "dollars"
    highest = max([line["cost"] for line in result["lines"]], default=0)
    rows = []
    for line in result["lines"][:limit]:
        if line["cost"] < 0.005 * total:
            break
        place = f"{printable(line['path'])}:{line['line']}"
        rows.append((line["cost"], format_cost(line["cost"] * rate, unit),
                     f"{line['cost'] / total:.0%}", line.get("owner", ""), place,
                     printable(line["code"])[:100]))
    widths = [max((text_width(row[column]) for row in rows), default=0) for column in range(1, 5)]
    texts = []
    for cost, cost_text, share, owner, place, code in rows:
        heat = paint(f" {cost_text:>{widths[0]}}  {share:>{widths[1]}} ", cost / max(highest, 1e-9),
                     colors, use_color)
        who = fit(owner, widths[2]) + "  " if widths[2] else ""
        texts.append(f" {heat} {who}{place:<{widths[3]}}  {code}")
    elsewhere = result["total"] - result["placed"]
    if elsewhere > 0.05 * total:
        what = "not on a line of your files, such as starting up or clearing memory"
        if result.get("libraries"):
            named = ", ".join(f"{printable(library['name'])} {library['share']:.0%}"
                              for library in result["libraries"])
            what = f"not on a line of your files. Libraries seen there: {named}"
        texts.append(f"  {format_cost(elsewhere * rate, unit):>{widths[0]}}  "
                     f"{elsewhere / total:>{widths[1]}.0%}  {what}")
    if result.get("is_rough"):
        texts.append("  Go counts in steps of 10 ms, so this run was too short for exact lines. Give it "
                     "a second or more of work.")
    return texts


def missed_peak_note(missed_peak):
    if not missed_peak:
        return ""
    return f" (missed a short spike to {format_cost(missed_peak, 'bytes')})"


def save_to_history(history_path, kind, version, total, files, root):
    files_with_source = {}
    for path, measured_file in files.items():
        with open(os.path.join(root, path), encoding="utf-8", errors="replace") as source:
            code = source.read()
        files_with_source[path] = {**measured_file, "code": code}
    kept = []
    for entry in load_history(history_path):
        same_slot = entry["dirty"] and version["dirty"]
        if not entry["dirty"] and not version["dirty"]:
            same_slot = entry["commit"] == version["commit"]
        if not (entry["kind"] == kind and same_slot):
            kept.append(entry)
    kept.append({**version, "kind": kind, "total": total, "files": files_with_source})
    kept.sort(key=lambda entry: (entry["dirty"], entry["time"]))
    newest_versions = []
    for entry in reversed(kept):
        key = (entry["commit"], entry["dirty"])
        if key not in newest_versions:
            newest_versions.append(key)
    newest_versions = newest_versions[:VERSIONS_KEPT]
    kept = [entry for entry in kept if (entry["commit"], entry["dirty"]) in newest_versions]
    write_json(history_path, kept)


def format_cost(cost, unit):
    if unit == "dollars":
        return format_dollars(cost)
    if unit == "bytes":
        if cost >= 1024 * 1024:
            return f"{cost / 1024 / 1024:.1f} MB"
        if 0 < cost < 1024:
            return f"{cost:.0f} B"
        return f"{few_digits(cost / 1024)} KB"
    if cost >= 1:
        return f"{cost:.2f} s"
    return f"{few_digits(cost * 1000)} ms"


def few_digits(number):
    """A whole number from 10 up, and below that two digits, so that nothing small shows as 0."""
    if number >= 10 or number <= 0:
        return f"{number:.0f}"
    decimals = 1 - math.floor(math.log10(number))
    return f"{number:.{decimals}f}"


def format_dollars(cost):
    if cost >= 1 or cost <= 0:
        return f"${cost:,.2f}"
    if cost < 0.000001:
        return "<$0.000001"
    digits = max(2, 1 - math.floor(math.log10(cost)))  # two that are not zero
    return f"${cost:.{digits}f}"


