#!/bin/sh
# Builds a throwaway repo with invented authors for each language you have installed, then
# measures its three commits. Usage: ./demo-languages.sh [typescript] [go] [rust]
set -e
here=$(cd "$(dirname "$0")" && pwd)
export PATH="$here:$PATH"
all=$(mktemp -d)
[ $# -gt 0 ] || set -- typescript go rust

save() {
  git add .
  git -c user.name="$1" -c user.email=demo@example.com commit -qm "$2"
}

typescript() {
  cat > carts.ts <<'TS'
type Cart = { user: number; items: string[] };

function loadCarts(): Cart[] {
  return Array.from({ length: 120_000 }, (_, n) => ({ user: (n * 7) % 40_000, items: [`sku-${n % 50}`] }));
}

function activeUsers(carts: Cart[]): number {
  const seen: number[] = [];
  for (const cart of carts) {
    if (!seen.includes(cart.user)) seen.push(cart.user);
  }
  return seen.length;
}

const carts = loadCarts();
console.log(carts.length, "carts");
TS
  save Ana "Load carts"
  echo 'console.log(activeUsers(carts), "users");' >> carts.ts
  save Ben "Count active users"
  sed -i.bak -e 's/seen: number\[\] = \[\]/seen = new Set<number>()/' \
    -e 's/if (!seen.includes(cart.user)) seen.push(cart.user)/seen.add(cart.user)/' \
    -e 's/seen.length/seen.size/' carts.ts
  rm carts.ts.bak
  save Ana "Use a set"
  git cost-blame --commits 3 --yes carts.ts
}

go_demo() {
  cat > go.mod <<'MOD'
module demo

go 1.21
MOD
  cat > report.go <<'GO'
package main

import (
	"fmt"
	"sort"
	"strings"
)

func scores() []int {
	list := make([]int, 6_000_000)
	for n := range list {
		list[n] = n * 7919 % 1_000_003
	}
	sort.Ints(list)
	return list
}

func report(list []int) string {
	var out strings.Builder
	for _, score := range list[:90_000] {
		out.WriteString(fmt.Sprintf("%d,", score))
	}
	return out.String()
}

func main() {
	fmt.Println(len(report(scores())), "bytes")
}
GO
  save Chloe "Write the report"
  sed -i.bak -e 's/var out strings.Builder/out := ""/' -e 's/out.WriteString(\(.*\))$/out += \1/' \
    -e 's/return out.String()/return out/' -e '/^	"strings"$/d' report.go
  rm report.go.bak
  save Ben "Simplify"
  git show HEAD~1:report.go > report.go
  save Chloe "Bring the builder back"
  git cost-blame --commits 3 --yes go run .
}

rust() {
  mkdir src
  printf '[package]\nname = "demo"\nversion = "0.1.0"\nedition = "2021"\n' > Cargo.toml
  cat > src/main.rs <<'RS'
struct Order {
    id: u64,
    notes: Vec<String>,
}

fn load() -> Vec<Order> {
    (0..20_000).map(|id| Order { id, notes: vec![format!("note {id}"); 20] }).collect()
}

fn longest(orders: &[Order]) -> usize {
    let mut longest = 0;
    for order in orders {
        let notes = order.notes.clone();
        longest = longest.max(notes.iter().map(|note| note.len()).sum());
    }
    longest
}

fn main() {
    let orders = load();
    let mut total = 0;
    for _ in 0..60 {
        total += longest(&orders);
    }
    println!("{total} {}", orders[0].id);
}
RS
  save Dev "Find the longest order"
  sed -i.bak 's/order.notes.clone()/\&order.notes/' src/main.rs
  rm src/main.rs.bak
  save Ana "Borrow, do not clone"
  git cost-blame --commits 2 --yes cargo run
}

for language in "$@"; do
  mkdir "$all/$language"
  cd "$all/$language"
  git init -q
  case $language in
    typescript) command -v node > /dev/null && typescript || echo "skipped: needs Node" ;;
    go) command -v go > /dev/null && go_demo || echo "skipped: needs Go" ;;
    rust) command -v cargo > /dev/null && rust || echo "skipped: needs Rust" ;;
  esac
done
echo "The heatmaps are in $all"
