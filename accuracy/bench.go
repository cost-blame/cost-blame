// Each line that does work is also timed by the program itself. See check.py.
package main

import ("crypto/sha256"; "encoding/json"; "fmt"; "os"; "runtime"; "sort"; "strings"; "time")

type Row struct { ID int; Name string; Tags []int }

var truth = map[int]float64{}
var last time.Time

func done() { _, _, line, _ := runtime.Caller(1); truth[line-1] = float64(time.Since(last).Microseconds()) / 1000; runtime.GC(); last = time.Now() }

func main() {
	rows, ids, out := []Row{}, []int{}, 0
	for n := 0; n < 40_000; n++ { rows = append(rows, Row{n, fmt.Sprintf("n%d", n*7919%50_021), []int{n % 7, n % 11}}); ids = append(ids, n) }
	text, _ := json.Marshal(rows); words := string(text); runtime.GC(); last = time.Now()
	for k := 0; k < 60; k++ { b, _ := json.Marshal(rows); out += len(b) }
	done()
	for k := 0; k < 12; k++ { var back []Row; json.Unmarshal(text, &back); out += len(back) }
	done()
	for k := 0; k < 500; k++ { sum := sha256.Sum256(text); out += int(sum[0]) }
	done()
	for k := 0; k < 30_000; k++ { out += sort.SearchInts(ids, k) + strings.Count(words[:2000], "9") }
	done()
	for k := 0; k < 40; k++ { c := append([]Row{}, rows...); sort.Slice(c, func(a, b int) bool { return c[a].Name < c[b].Name }) }
	done()
	for k := 0; k < 700_000_000; k++ { out += k % 7 }
	done()
	time.Sleep(400 * time.Millisecond)
	truth[29] = 0
	b, _ := json.Marshal(truth); os.WriteFile(os.Getenv("TRUTH"), b, 0o644); fmt.Println(out)
}
