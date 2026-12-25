# Each line that does work is also timed by the program itself. See check.py.
import hashlib, json, os, re, time
rows = [{"id": n, "name": f"n{n * 7919 % 50_021}", "tags": [n % 7, n % 11]} for n in range(40_000)]
text = json.dumps(rows); ids = [row["id"] for row in rows]; body = text.encode(); truth = {}; out = 0
clock = time.process_time
t = clock()
for _ in range(3): out += len(json.dumps(rows, indent=1))
truth[7] = clock() - t; t = clock()
for _ in range(4): out += len(json.loads(text))
truth[9] = clock() - t; t = clock()
for _ in range(80): out += hashlib.sha256(body).digest()[0]
truth[11] = clock() - t; t = clock()
for n in range(400): out += ids.index(39_999 - n)
truth[13] = clock() - t; t = clock()
for _ in range(12): out += len(sorted(rows, key=lambda row: row["name"]))
truth[15] = clock() - t; t = clock()
for n in range(2_000_000): out += n % 7
truth[17] = clock() - t; t = clock()
for _ in range(20): out += len(re.findall(r'"id": \d+9,', text))
truth[19] = clock() - t; t = clock()
time.sleep(0.4)
truth[21] = clock() - t
json.dump({line: seconds * 1000 for line, seconds in truth.items()}, open(os.environ["TRUTH"], "w"))
