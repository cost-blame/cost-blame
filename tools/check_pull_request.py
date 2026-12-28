"""The GitHub Action: compares a pull request with the code before it, on the same computer."""
import html
import json
import os
import shlex
import subprocess
import sys
import urllib.error
import urllib.request

COST_BLAME = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "git-cost-blame")
HEADINGS = {"cheaper": "🟢 Cheaper to run", "more expensive": "🔴 More expensive to run",
            "no clear difference": "⚪ No clear difference in cost"}
# Finds the comment again on the next push, so that there is only ever one.
COMMENT_MARKER = "<!-- cost-blame -->"
MOST_ROWS = 8


def main():
    command = shlex.split(os.environ["COST_BLAME_RUN"])
    # GitHub checks out a pull request as already merged, so the commit before is the code without it.
    has_parent = subprocess.run(["git", "rev-parse", "--verify", "--quiet", "HEAD^1"],
                                stdout=subprocess.DEVNULL)
    if has_parent.returncode != 0:
        fetched = subprocess.run(["git", "fetch", "--quiet", "--deepen=1"])
        if fetched.returncode != 0:
            stop("could not get the commit before this one. Set `fetch-depth: 2` on actions/checkout.")
    machine = os.environ.get("COST_BLAME_MACHINE", "")
    price = [f"--machine={machine}"] if machine else []
    monthly = os.environ.get("COST_BLAME_RUNS_A_MONTH", "").replace(",", "").replace("_", "").strip()
    if monthly and not (monthly.isdigit() and int(monthly) > 0):
        stop("runs-a-month must be a whole number, such as 5000000")
    if monthly and not machine:
        stop("runs-a-month also needs machine, such as: machine: m7i.large")
    measured = subprocess.run(
        [sys.executable, COST_BLAME, "compare", "--json", "--yes", "--with=HEAD^1", *price, *command],
        stdout=subprocess.PIPE, encoding="utf-8")
    if measured.returncode != 0:
        stop("could not compare. The reason is above.")
    result = json.loads(measured.stdout)

    description = describe(result, shlex.join(command), int(monthly or 0))
    with open(os.environ.get("GITHUB_STEP_SUMMARY", os.devnull), "a", encoding="utf-8") as summary:
        summary.write(description)
    if os.environ.get("COST_BLAME_COMMENT", "").lower() == "true":
        comment(description, result["verdict"])
    if result["verdict"] == "more expensive":
        is_error = os.environ.get("COST_BLAME_FAIL", "").lower() == "true"
        annotate("error" if is_error else "warning", result)
        if is_error:
            sys.exit(1)


def stop(reason):
    print(f"::error title=cost-blame::{escape(reason)}")
    sys.exit(1)


def a_month(result, monthly):
    """What the change means for the bill, from how often the user says the program runs."""
    old, new = (result[name]["dollars"] / result["priced_runs"] * monthly for name in ("before", "now"))
    word = "more" if new > old else "less"
    return (f"**About ${abs(new - old):,.2f} {word} a month** (estimate: {monthly:,} runs a month on "
            f"{html.escape(result['machine'])}, CPU time only).")


def describe(result, command, monthly=0):
    """The summary that GitHub shows on the page of the check."""
    before, now = result["before"], result["now"]
    rows = [f"## {HEADINGS[result['verdict']]}", "",
            f"**{milliseconds(before['total'])} → {milliseconds(now['total'])}** of CPU time "
            f"({result['change']:+.0%}), the middle of {result['runs']} runs each.", "",
            f"<code>{html.escape(command)}</code>", ""]
    if "dollars" in now:
        if monthly and result["verdict"] != "no clear difference":
            rows += [a_month(result, monthly), ""]
        rows += [f"In dollars: ${before['dollars']:,.4g} → ${now['dollars']:,.4g} for "
                 f"{result['priced_runs']:,.0f} runs on {html.escape(result['machine'])} (estimate).", ""]
    if result["verdict"] == "no clear difference":
        rows += ["Within noise.", ""]
    if result["same_output"] is False:
        rows += ["⚠️ It prints something else than before.", ""]
    rows += ["<table><tr><th>Before</th><th>Now</th><th>Line</th><th>Code</th></tr>"]
    rows += heatmap_rows(before, now)
    rows += ["</table>", "", "Measured by [cost-blame](https://github.com/cost-blame/cost-blame).", ""]
    return "\n".join(rows)


def heatmap_rows(before, now):
    """The lines that cost the most before or now, each with its heat in both."""
    costs = {}
    for column, measured in enumerate((before, now)):
        for line in measured["lines"]:
            # A line is matched by its text, as edits above it move its number.
            entry = costs.setdefault((line["path"], line["code"]), [0.0, 0.0, line["line"]])
            entry[column] += line["cost"]
            entry[2] = line["line"]
    highest = max((max(entry[:2]) for entry in costs.values()), default=0)
    smallest = 0.005 * max(before["total"], now["total"])
    ordered = sorted(costs.items(), key=lambda item: -max(item[1][:2]))
    rows = []
    for (path, code), (old_cost, new_cost, number) in ordered[:MOST_ROWS]:
        if max(old_cost, new_cost) < smallest:
            break
        rows.append(f"<tr><td>{heat(old_cost, highest)}</td><td>{heat(new_cost, highest)}</td>"
                    f"<td><code>{html.escape(f'{path}:{number}')}</code></td>"
                    f"<td><code>{html.escape(code[:80])}</code></td></tr>")
    return rows


def heat(cost, highest):
    """A square in the colors of the heatmap, from blue for little to orange for much."""
    if not cost:
        return "–"
    share = cost / highest
    square = "🟧" if share >= 0.5 else "🟫" if share >= 0.15 else "🟦"
    return f"{square}&nbsp;{milliseconds(cost)}"


def github(method, address, body=None):
    request = urllib.request.Request(
        address, method=method, data=json.dumps(body).encode() if body else None,
        headers={"Authorization": f"Bearer {os.environ['COST_BLAME_TOKEN']}",
                 "Accept": "application/vnd.github+json", "User-Agent": "cost-blame"})
    with urllib.request.urlopen(request, timeout=30) as answer:
        return json.load(answer)


def comment(description, verdict):
    """Writes the result on the pull request, or updates what was written there before."""
    try:
        with open(os.environ["GITHUB_EVENT_PATH"], encoding="utf-8") as source:
            number = json.load(source)["pull_request"]["number"]
    except (KeyError, OSError, ValueError):
        return  # not run for a pull request
    repository = f"{os.environ.get('GITHUB_API_URL', 'https://api.github.com')}/repos/" \
                 f"{os.environ['GITHUB_REPOSITORY']}"
    body = {"body": f"{COMMENT_MARKER}\n{description}"}
    try:
        earlier = github("GET", f"{repository}/issues/{number}/comments?per_page=100")
        ours = [entry for entry in earlier if entry["body"].startswith(COMMENT_MARKER)
                and entry["user"]["type"] == "Bot"]
        if ours:
            github("PATCH", f"{repository}/issues/comments/{ours[0]['id']}", body)
        elif verdict != "no clear difference":
            # Nothing changed is not worth a notification.
            github("POST", f"{repository}/issues/{number}/comments", body)
    except (urllib.error.URLError, OSError, ValueError, KeyError) as error:
        reason = (f"Could not comment on the pull request ({error}). Give the job permissions: "
                  "pull-requests: write. The result is in the job summary.")
        print(f"::notice title=cost-blame::{escape(reason)}")


def annotate(level, result):
    """Marks the line that rose the most, in the list of changed files."""
    old_costs = {(line["path"], line["code"]): line["cost"] for line in result["before"]["lines"]}
    rises = [(line["cost"] - old_costs.get((line["path"], line["code"]), 0), position)
             for position, line in enumerate(result["now"]["lines"])]
    place = ""
    if rises:
        line = result["now"]["lines"][max(rises, key=lambda rise: (rise[0], -rise[1]))[1]]
        place = f"file={escape(line['path'], True)},line={line['line']},"
    text = (f"{milliseconds(result['before']['total'])} -> {milliseconds(result['now']['total'])} of CPU "
            f"time ({result['change']:+.0%}), and this line rose the most.")
    print(f"::{level} {place}title=More expensive to run::{escape(text)}")


def escape(text, is_property=False):
    """As GitHub asks, so that a file name cannot add commands of its own."""
    text = text.replace("%", "%25").replace("\r", "%0D").replace("\n", "%0A")
    return text.replace(":", "%3A").replace(",", "%2C") if is_property else text


def milliseconds(seconds):
    return f"{seconds * 1000:,.0f} ms"


if __name__ == "__main__":
    main()
