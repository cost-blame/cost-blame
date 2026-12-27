#!/usr/bin/env python3
"""Rebuilds the price table inside git-cost-blame from the official price pages.

  python3 prices/update.py          read every source and rewrite the table
  python3 prices/update.py --check  read every source and only say what would change

cost-blame itself never goes online for prices. Run this before a release. It takes about a minute,
because Google's price page is 35 MB. Nothing is written if a source cannot be read.
"""
import concurrent.futures
import datetime
import gzip
import html
import json
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PART = os.path.join(ROOT, "src", "prices.py")
BEGIN = "# --- Prices, written by prices/update.py ---\n"
END = "# --- End of prices ---\n"
MOST_CPUS = 64

AWS_EC2 = ("https://b0.p.awsstatic.com/pricing/2.0/meteredUnitMaps/ec2/USD/current/"
           "ec2-ondemand-without-sec-sel/US%20East%20(N.%20Virginia)/Linux/index.json")
AWS_OFFERS = "https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/{}/current/us-east-1/index.json"
AWS_FAMILY = r"t3|t3a|t4g|[mcr][5-9](i|a|g)?d?"
AZURE = "https://prices.azure.com/api/retail/prices?"
AZURE_SIZE = r"Standard_((?:B|D|E|F)\d+[apl]{0,2}d?s_v[2-7])"
GOOGLE = "https://cloud.google.com/products/compute/pricing/"
GOOGLE_FAMILY = r"(?:e2|n1|n2|n2d|n4|n4a|n4d|c2|c2d|c3|c3d|c4|c4a|c4d|t2a|t2d)"
GOOGLE_RUN = "https://cloud.google.com/run/pricing"
CLOUDFLARE = "https://developers.cloudflare.com/workers/platform/pricing/index.md"
VERCEL = "https://vercel.com/docs/functions/usage-and-pricing.md"
MAC_MINI = "https://support.apple.com/en-us/103253"
MAC_STUDIO = "https://support.apple.com/en-us/102027"

# Apple's Mac mini table does not say how many cores it measured. These are from the tech specs. The
# Pro chips come in two sizes, and this assumes the larger one.
MAC_MINI_CORES = {"M1": 8, "M2": 8, "M2 Pro": 12, "M4": 10, "M4 Pro": 14, "M6": 12, "M5 Pro": 18}

# Dollars for a kilowatt-hour in the average US home in October 2026. Kept by hand, because the site
# turns scripts away: https://www.eia.gov/electricity/monthly/epm_table_grapher.php?t=epmt_5_6_a
ELECTRICITY_PRICE = 0.1864

# Name, threads, and base power in watts, from each chip's page on intel.com and amd.com. Those
# sites turn scripts away, so this list is kept by hand.
PC_CHIPS = [
    ("Core i5-14400", 16, 65),
    ("Core i9-14900K", 32, 125),
    ("Core Ultra 7 155H", 22, 28),
    ("Core Ultra 7 265K", 20, 125),
    ("Ryzen 7 9700X", 16, 65),
    ("Ryzen 9 9950X", 32, 170),
]



def build():
    subprocess.run([sys.executable, os.path.join(ROOT, "tools", "build.py")], check=True)

def read(url):
    request = urllib.request.Request(url, headers={"User-Agent": "price-table-update"})
    with urllib.request.urlopen(request, timeout=60) as response:
        body = response.read()
    if body[:2] == b"\x1f\x8b":
        body = gzip.decompress(body)
    return body.decode("utf-8", "replace")


def words_of(page):
    page = re.sub(r"(?s)<(script|style).*?</\1>", " ", page)
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html.unescape(page)))


def number_in(pattern, text):
    return float(re.search(pattern, text)[1])


def add_size(families, family, size, cpus, hourly):
    if cpus <= MOST_CPUS:
        families.setdefault(family, {})[size] = (cpus, round(hourly, 6))


def aws_machines():
    families = {}
    regions = json.loads(read(AWS_EC2))["regions"]
    for product in regions["US East (N. Virginia)"].values():
        family, size = product["Instance Type"].split(".")
        if re.fullmatch(AWS_FAMILY, family) and "metal" not in size:
            add_size(families, family + ".*", size, int(product["vCPU"]), float(product["price"]))
    return families


def azure_machines():
    families = {}
    for letter in "BDEF":
        url = AZURE + urllib.parse.urlencode({"$filter": (
            "serviceName eq 'Virtual Machines' and armRegionName eq 'eastus' and priceType eq "
            f"'Consumption' and startswith(armSkuName,'Standard_{letter}')")})
        while url:
            page = json.loads(read(url))
            url = page.get("NextPageLink")
            for item in page["Items"]:
                name = re.fullmatch(AZURE_SIZE, item["armSkuName"])
                is_linux = item["productName"].startswith("Virtual Machines") \
                    and "Windows" not in item["productName"]
                is_on_demand = not re.search("Spot|Low Priority", item["skuName"])
                if name and is_linux and is_on_demand and item["unitOfMeasure"] == "1 Hour":
                    letters, cpus, rest = re.fullmatch(r"([A-Z]+)(\d+)(\w+)", name[1]).groups()
                    add_size(families, f"{letters}*{rest}", cpus, int(cpus), item["retailPrice"])
    return families


def google_machines():
    families = {}
    for page in ("general-purpose", "compute-optimized"):
        text = words_of(read(GOOGLE + page))
        for row in re.finditer(
                rf"\b({GOOGLE_FAMILY}-(?:standard|highmem|highcpu))-(\d+) (\d+) [\d.,]+ GiB "
                r"\$([\d.]+) / 1 hour", text):
            add_size(families, row[1] + "-*", row[2], int(row[3]), float(row[4]))
    return families


def offer_price(service, usage_type):
    offers = json.loads(read(AWS_OFFERS.format(service)))
    for sku, product in offers["products"].items():
        if product["attributes"].get("usagetype") == usage_type:
            term = next(iter(offers["terms"]["OnDemand"][sku].values()))
            first = next(d for d in term["priceDimensions"].values() if d["beginRange"] == "0")
            return float(first["pricePerUnit"]["USD"])
    raise ValueError(f"{usage_type} is not in the {service} prices")


def serverless():
    """Dollars for one hour of one CPU."""
    # AWS documents 1,769 MB of memory as the size that comes with one whole CPU.
    lambda_hour = 3600 * 1769 / 1024
    run = words_of(read(GOOGLE_RUN))
    return {
        "AWS Lambda": offer_price("AWSLambda", "Lambda-GB-Second") * lambda_hour,
        "AWS Lambda Arm": offer_price("AWSLambda", "Lambda-GB-Second-ARM") * lambda_hour,
        "AWS Fargate": offer_price("AmazonECS", "USE1-Fargate-vCPU-Hours:perCPU"),
        "AWS Fargate Arm": offer_price("AmazonECS", "USE1-Fargate-ARM-vCPU-Hours:perCPU"),
        "Google Cloud Run": 3600 * number_in(r"CPU \(per vCPU-second\) Active time \$([\d.]+)", run),
        "Cloudflare Workers": 3600 * number_in(
            r"\+\$([\d.]+) per additional million CPU milliseconds", read(CLOUDFLARE)) / 1000,
        "Vercel Functions": number_in(r"\(iad1\) \| \$([\d.]+)", read(VERCEL)),
    }


def macs():
    found = {}
    studio = words_of(read(MAC_STUDIO))
    for row in re.finditer(r"(M\d (?:Max|Ultra)) (\d+)-Core CPU.*?(?:Idle|Max| )+[\d.]+ W ([\d.]+) W",
                           studio):
        found.setdefault(row[1], (int(row[2]), round(float(row[3]))))
    mini = words_of(read(MAC_MINI))
    for row in re.finditer(r"Apple (M\d(?: Pro)?) chip, .*?(?:Idle|CPU|Max| )+[\d.]+ W ([\d.]+) W", mini):
        found.setdefault(row[1], (MAC_MINI_CORES[row[1]], round(float(row[2]))))
    kinds = ["", "Pro", "Max", "Ultra"]
    return sorted(((name, cores, watts) for name, (cores, watts) in found.items()),
                  key=lambda mac: (mac[0][:2], kinds.index(mac[0][3:])))


def in_order(families):
    lines = []
    for family in sorted(families):
        sizes = sorted(families[family].items(), key=lambda item: item[1])
        texts = [f"{size}:{cpus}:{hourly:g}" for size, (cpus, hourly) in sizes]
        lines.append(" ".join([family, *texts]))
    return lines


def check(name, families, fewest):
    if len(families) < fewest:
        raise ValueError(f"{name}: only {len(families)} families found, so the page has changed")
    for family, sizes in families.items():
        for size, (cpus, hourly) in sizes.items():
            if not 0.001 < hourly / cpus < 0.5:
                raise ValueError(f"{name} {family} {size}: ${hourly} an hour cannot be right")


def main():
    with concurrent.futures.ThreadPoolExecutor() as pool:
        jobs = {job.__name__: pool.submit(job) for job in (
            aws_machines, azure_machines, google_machines, serverless, macs)}
        found = {name: job.result() for name, job in jobs.items()}
    clouds = {"AWS": found["aws_machines"], "Azure": found["azure_machines"],
              "Google Cloud": found["google_machines"]}
    for name, families in clouds.items():
        check(name, families, 20)
    if len(found["macs"]) < len(MAC_MINI_CORES) + 4:
        raise ValueError("Apple's power pages have changed")

    table = [f'PRICES_READ_ON = "{datetime.date.today()}"\n',
             "# Dollars for a kilowatt-hour: the average US home, from eia.gov.\n",
             f"ELECTRICITY_PRICE = {ELECTRICITY_PRICE}\n",
             "# Chip, cores, and watts at full load, from support.apple.com/103253 and /102027.\n",
             "MACS = [\n", *[f"    {mac!r},\n".replace("'", '"') for mac in found["macs"]], "]\n",
             "# Chip, threads, and base power in watts, from intel.com and amd.com.\n",
             "PCS = [\n", *[f"    {chip!r},\n".replace("'", '"') for chip in PC_CHIPS], "]\n",
             "# Dollars for an hour of one CPU.\n",
             "SERVERLESS = {\n",
             *[f'    "{name}": {round(price, 5)},\n' for name, price in found["serverless"].items()],
             "}\n",
             "# Linux, paid by the hour, in the eastern US (Google: Iowa). Each line is a family, then\n",
             "# size:CPUs:dollars an hour. The size goes where the * is.\n",
             "CLOUDS = {\n"]
    for name, families in clouds.items():
        table += [f'    "{name}": """\n', *[line + "\n" for line in in_order(families)], '""",\n']
    table.append("}\n")

    with open(PART, encoding="utf-8") as source:
        code = source.read()
    before, rest = code.split(BEGIN)
    old_table, after = rest.split(END)
    new_table = "".join(table)

    def without_date(text):
        return text.split("\n", 1)[-1].splitlines()
    changed = [line for line in without_date(new_table) if line not in without_date(old_table)]
    print("\n".join(changed) or "No price has changed.")
    if "--check" not in sys.argv:
        with open(PART, "w", encoding="utf-8") as output:
            output.write(before + BEGIN + new_table + END + after)
        build()


if __name__ == "__main__":
    main()
