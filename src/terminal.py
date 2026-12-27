def wants_color(output):
    if "NO_COLOR" in os.environ:
        return False
    return output.isatty() or "FORCE_COLOR" in os.environ


def terminal_map(data, kind, width, use_color):
    """Returns the heatmap of one kind of cost as lines of text."""
    room = (width - 7 - NARROWEST_CODE) // (CELL_WIDTH + 1)
    first = max(0, len(data["versions"]) - max(1, room))  # the newest commits matter most
    versions = data["versions"][first:]
    unit = "bytes" if kind == "mem" else "seconds"
    rate = 1.0
    if kind == "cpu" and data["dollarsAsked"]:
        rate, unit = dollars_per_cpu_second(data["machine"]) * data["machine"]["runs"], "dollars"
    colors = "dollars" if unit == "dollars" else kind
    totals = [version["total"].get(kind) for version in versions]
    rows = [(row, row[kind][first:]) for row in data["rows"]
            if any(number is not None for number in row[kind][first:])]
    columns = range(len(versions))
    heaviest = [max([costs[at] or 0 for _, costs in rows], default=0) for at in columns]
    highest = max([*heaviest, 1e-9])

    shown = list(range(len(rows)))
    if len(rows) > MOST_LINES_SHOWN_WHOLE:
        sizes = {index: size_of_node(costs, totals, heaviest)
                 for index, (_, costs) in enumerate(rows)}
        big = sorted((index for index in sizes if sizes[index] > 0), key=lambda n: -sizes[n])
        shown = sorted(big[:MOST_BIG_NODES])

    code_width = width - 7 - len(versions) * (CELL_WIDTH + 1)
    code_width = min(code_width, max([text_width(code_text(rows[index][0]["code"]))
                                      for index in shown], default=0) + 1)
    code_width = max(code_width, NARROWEST_CODE)
    labels = " ".join(cell(version["label"]) for version in versions)
    authors = " ".join(cell(version["author"]) for version in versions)
    title = "Memory" if kind == "mem" else "CPU time"
    if unit == "dollars":
        title = "Dollars"
    lines = [fit(data["path"], code_width + 6) + " " + labels,
             fit(title, code_width + 6) + " " + dim(authors, use_color)]
    previous = -1
    for index in shown:
        if index != previous + 1:
            lines.append(dim("    ⋮", use_color))
        previous = index
        row, costs = rows[index]
        number = "-" if row["number"] is None else str(row["number"])
        code = fit(code_text(row["code"]), code_width)
        cells = []
        for at in columns:
            if costs[at] is None:
                cells.append(" " * CELL_WIDTH)  # not in that commit
                continue
            text = short_cost(costs[at] * rate, unit) if costs[at] > 0 else not_caught(row["code"])
            if costs[at] > 0 and costs[at] == heaviest[at]:
                text = "★ " + text
            cells.append(paint(cell(text), costs[at] / highest, colors, use_color))
        is_removed = row["number"] is None
        lines.append(f"{dim(f'{number:>5}', use_color)} "
                     f"{dim(code, use_color) if is_removed else code} {' '.join(cells)}")
    if shown and shown[-1] != len(rows) - 1:
        lines.append(dim("    ⋮", use_color))

    def summary_row(name, costs):
        texts = ["-" if cost is None else short_cost(cost * rate, unit) for cost in costs]
        return fit("      " + name, code_width + 6) + " " + " ".join(cell(text) for text in texts)
    elsewhere = [None if totals[at] is None else
                 max(0, totals[at] - sum(costs[at] or 0 for _, costs in rows)) for at in columns]
    if any(cost is not None and cost > 0.05 * totals[at] for at, cost in enumerate(elsewhere)):
        lines.append(dim(summary_row("Not on a line of this file", elsewhere), use_color))
    lines.append(summary_row("Whole run", totals))
    notes = []
    if len(shown) < len(rows):
        notes.append(f"The {len(shown)} biggest of {len(rows):,} lines.")
    if first > 0:
        notes.append(f"The newest {len(versions)} of {len(data['versions'])} commits.")
    if notes:
        lines.append(dim(" ".join([*notes, "The web page has all of them."]), use_color))
    if unit == "dollars":
        lines += ["", *[dim(line, use_color) for line in price_note(data["machine"]).splitlines()]]
    return lines


def cell(text):
    return fit(text, CELL_WIDTH - 1, "right") + " "


def not_caught(code):
    """What a line with no time shows: a dash, or nothing if there is nothing on it to run."""
    stripped = code.strip()
    if not stripped or stripped.startswith(("#", "//")):
        return ""
    return "–"


def short_cost(cost, unit):
    if unit == "dollars" and 0 < cost < 0.001:
        return "<$0.001"
    return f"${cost:,.0f}" if unit == "dollars" and cost >= 100 else format_cost(cost, unit)


def size_of_node(costs, totals, heaviest):
    """The biggest share of a run this line took, or 0 if it was never big. As Focus on the page."""
    size = 0
    for cost, total, top in zip(costs, totals, heaviest):
        if cost and (cost >= 0.05 * total or (cost >= 0.01 * total and cost >= 0.25 * top)):
            size = max(size, cost / total)
    return size


def code_text(code):
    return printable(code.expandtabs(4).rstrip())


def text_width(text):
    return sum(2 if unicodedata.east_asian_width(character) in "WF" else 1 for character in text)


def fit(text, width, side="left"):
    """Cuts or fills text so that it takes exactly this many places in the terminal."""
    text = printable(text)
    if text_width(text) > width:
        while text_width(text) > width - 1:
            text = text[:-1]
        text += "…"
    filling = " " * (width - text_width(text))
    return filling + text if side == "right" else text + filling


def mark_change(text, went_up, colors, use_color):
    """Colors text for more expensive or cheaper: the top of that kind's ramp, or near the bottom."""
    if not use_color:
        return text
    position = len(RAMPS[colors]) - 1 if went_up else CHEAPER_STEP
    return f"\033[{color_code(colors, position, is_background=False)}m{text}\033[0m"


def color_code(colors, position, is_background):
    """The terminal code for one step of a ramp. Not every terminal knows more than 256 colors."""
    layer = 48 if is_background else 38
    if os.environ.get("COLORTERM") in ("truecolor", "24bit"):
        color = RAMPS[colors][position]
        red, green, blue = (int(color[start:start + 2], 16) for start in (1, 3, 5))
        return f"{layer};2;{red};{green};{blue}"
    return f"{layer};5;{RAMPS_256[colors][position]}"


def dim(text, use_color):
    return f"\033[2m{text}\033[0m" if use_color else text


def paint(text, share_of_highest, colors, use_color):
    """Puts text on its heat color. Not every terminal knows more than 256 colors."""
    if not use_color:
        return text
    # The square root keeps small costs distinguishable from zero, as on the page.
    ramp = RAMPS[colors]
    position = round(share_of_highest ** 0.5 * (len(ramp) - 1))
    color = ramp[position]
    red, green, blue = (int(color[start:start + 2], 16) for start in (1, 3, 5))
    is_light = 0.3 * red + 0.59 * green + 0.11 * blue > 120
    ink = "30" if is_light else "97"
    background = color_code(colors, position, is_background=True)
    return f"\033[{ink};{background}m{text}\033[0m"


