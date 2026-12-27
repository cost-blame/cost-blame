"""Writes the list of memray files into git-cost-blame.

    python3 tools/update_memray.py 1.21.0 4.16.0      (versions of memray and typing_extensions)

cost-blame downloads one of these the first time it measures memory. PyPI names the folder of a file
after its BLAKE2b hash, so the address is also the fingerprint that cost-blame checks.
"""
import json
import os
import re
import subprocess
import sys
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PART = os.path.join(ROOT, "src", "memray_pins.py")
BEGIN = "# --- memray, written by tools/update_memray.py ---\n"
END = "# --- End of memray ---\n"
WANTED = re.compile(r"cp3\d+-cp(3\d+)t?-(macosx_\d+_\d+_(arm64|x86_64)|manylinux2014_x86_64\..*"
                    r"|manylinux_2_26_aarch64\..*|musllinux_1_2_x86_64)|py3-none-any")



def build():
    subprocess.run([sys.executable, os.path.join(ROOT, "tools", "build.py")], check=True)

def files_of(package, version):
    with urllib.request.urlopen(f"https://pypi.org/pypi/{package}/{version}/json") as answer:
        files = json.load(answer)["urls"]
    found = []
    for file in files:
        kind = file["filename"][len(f"{package}-{version}-"):-len(".whl")]
        match = WANTED.fullmatch(kind)
        if file["packagetype"] == "bdist_wheel" and match and int(match[1] or 311) >= 311:
            found.append((kind, file["digests"]["blake2b_256"]))
    return found


def main():
    memray_version, helper_version = sys.argv[1:]
    [(_kind, helper_hash)] = files_of("typing_extensions", helper_version)
    table = [f'MEMRAY_VERSION = "{memray_version}"\n',
             f'MEMRAY_HELPER = ("{helper_version}", "{helper_hash}")\n',
             'MEMRAY_FILES = """\n',
             *[f"{kind} {digest}\n" for kind, digest in sorted(files_of("memray", memray_version))],
             '"""\n']
    with open(PART, encoding="utf-8") as source:
        before, rest = source.read().split(BEGIN)
    with open(PART, "w", encoding="utf-8") as output:
        output.write(before + BEGIN + "".join(table) + END + rest.split(END)[1])
    build()


if __name__ == "__main__":
    main()
