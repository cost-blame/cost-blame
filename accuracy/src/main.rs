// Each line that does work is also timed by the program itself. See check.py.
use std::{collections::HashMap, time::{Duration, Instant}};

fn main() {
    let rows: Vec<(u64, String)> = (0..40_000u64).map(|n| (n, format!("n{}", n * 7919 % 50_021))).collect();
    let (mut truth, mut out) = (vec![], 0usize); let text: String = rows.iter().map(|r| r.1.as_str()).collect();
    let mut t = Instant::now(); let mut done = |line: u32| { truth.push((line - 1, t.elapsed())); t = Instant::now(); };
    for _ in 0..60 { out += rows.iter().map(|r| format!("{}:{}", r.0, r.1).len()).sum::<usize>(); }
    done(line!());
    for _ in 0..60 { let mut c = rows.clone(); c.sort_by(|a, b| a.1.cmp(&b.1)); out += c.len(); }
    done(line!());
    for _ in 0..90 { out += rows.iter().map(|r| (r.1.as_str(), r.0)).collect::<HashMap<_, _>>().len(); }
    done(line!());
    for _ in 0..900 { out += text.bytes().filter(|b| *b == b'9').count(); }
    done(line!());
    for _ in 0..400 { out += text.matches("n1").count(); }
    done(line!());
    let mut x = 1u64; for n in 0..250_000_000u64 { x = std::hint::black_box(x ^ n); }
    done(line!());
    std::thread::sleep(Duration::from_millis(400));
    truth.push((line!() - 1, Duration::ZERO));
    let lines: Vec<String> = truth.iter().map(|(l, d)| format!("\"{l}\": {}", d.as_secs_f64() * 1000.0)).collect();
    std::fs::write(std::env::var("TRUTH").unwrap(), format!("{{{}}}", lines.join(","))).unwrap(); println!("{out} {x}");
}
