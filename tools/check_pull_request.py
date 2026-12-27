"""The GitHub Action: compares a pull request with the code before it, on the same computer."""
import html
import json
import os
import shlex
import subprocess
import sys

COST_BLAME = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "git-cost-blame")
HEADINGS = {"cheaper": "🟢 Cheaper to run", "more expensive": "🔴 More expensive to run",
            "no clear difference": "⚪ No clear difference in cost"}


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

    with open(os.environ.get("GITHUB_STEP_SUMMARY", os.devnull), "a", encoding="utf-8") as summary:
        summary.write(describe(result, shlex.join(command), int(monthly or 0)))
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
    rows += ["<table><tr><th>Now</th><th>Share</th><th>Line</th><th>Code</th></tr>"]
    for line in now["lines"][:5]:
        if line["share"] < 0.005:
            break
        place = html.escape(f"{line['path']}:{line['line']}")
        rows.append(f"<tr><td>{milliseconds(line['cost'])}</td><td>{line['share']:.0%}</td>"
                    f"<td><code>{place}</code></td><td><code>{html.escape(line['code'][:100])}</code></td></tr>")
    rows += ["</table>", "", "Measured by [cost-blame](https://github.com/cost-blame/cost-blame).", ""]
    return "\n".join(rows)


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
