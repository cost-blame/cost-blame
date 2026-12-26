#!/bin/sh
# Builds a throwaway repo with invented authors, then measures its four commits.
# Add --mem to measure memory too, which takes about a minute.
set -e
here=$(cd "$(dirname "$0")" && pwd)
export PATH="$here:$PATH"
demo=$(mktemp -d)
cd "$demo"
git init -q
day=1
save() {
  git add shop.py
  GIT_COMMITTER_DATE="2026-12-0${day}T12:00:00" git -c user.name="$1" -c user.email=demo@example.com \
    commit -qm "$2" --date "2026-12-0${day}T12:00:00"
  day=$((day + 1))
}

cat > shop.py <<'PY'
import hashlib
import json


def load_orders():
    return [{"id": n, "user": n % 4000, "total": n % 97} for n in range(150000)]


def main():
    orders = load_orders()
    print(len(orders), "orders")


main()
PY
save "Ana" "Load orders"

cat > shop.py <<'PY'
import hashlib
import json


def load_orders():
    return [{"id": n, "user": n % 4000, "total": n % 97} for n in range(150000)]


def find_vips(orders):
    vips = []
    for order in orders:
        if order["total"] > 60 and order["user"] not in vips:
            vips.append(order["user"])
    return vips


def main():
    orders = load_orders()
    vips = find_vips(orders)
    print(len(orders), "orders", len(vips), "vips")


main()
PY
save "Ben" "Find VIP customers"

cat > shop.py <<'PY'
import hashlib
import json


def load_orders():
    return [{"id": n, "user": n % 4000, "total": n % 97} for n in range(150000)]


def find_vips(orders):
    vips = []
    for order in orders:
        if order["total"] > 60 and order["user"] not in vips:
            vips.append(order["user"])
    return vips


def sign(orders):
    signatures = []
    for order in orders:
        body = json.dumps(order, indent=2)
        signatures.append(hashlib.sha256(body.encode()).hexdigest())
    return signatures


def main():
    orders = load_orders()
    vips = find_vips(orders)
    signatures = sign(orders)
    print(len(orders), "orders", len(vips), "vips", len(signatures), "signed")


main()
PY
save "Chloe" "Sign every order"

sed -i.bak -e 's/    vips = \[\]/    vips = set()/' -e 's/vips.append(/vips.add(/' shop.py
save "Ana" "Use a set for VIPs"

git cost-blame --commits 4 --yes --machine m7i.large "$@" shop.py
echo
git cost-blame --machine m7i.large shop.py
