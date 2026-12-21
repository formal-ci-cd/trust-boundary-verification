// Offline benchmark. Build with cargo build --release --example path_cost.
use std::{hint::black_box, time::Instant};
use workflow_smv::artifact_path::{is_within, matches, relative_to};
fn main() {
    if std::env::args().nth(1).as_deref() == Some("paths") {
        let root = "/workspace/dist/";
        for file in ["/workspace/dist/abc", "/workspace/dist/青"] {
            println!(
                "{file} {} {}",
                is_within(file, root),
                relative_to(file, root)
            );
        }
        return;
    }
    for (name, pattern, file, want) in [
        (
            "fixed",
            "/workspace/log/report.txt",
            "/workspace/log/report.txt",
            true,
        ),
        (
            "extension",
            "/workspace/log/*.txt",
            "/workspace/log/report.txt",
            true,
        ),
        (
            "directory",
            "/workspace/**/r[ae]port.?xt",
            "/workspace/log/report.txt",
            true,
        ),
        (
            "parts_hit",
            "/workspace/*_a*_a*_a*_a*_a*.txt",
            "/workspace/a_a_a_a_a_a_a_a_a_a_a_a.txt",
            true,
        ),
        (
            "parts_miss",
            "/workspace/*_a*_a*_a*_a*_a*.txt",
            "/workspace/a_a_a_a_a_a_a_a_a_a_a_a.csv",
            false,
        ),
    ] {
        let mut count = 1u64;
        loop {
            let t = Instant::now();
            for _ in 0..count {
                assert_eq!(
                    black_box(matches(black_box(pattern), black_box(file))),
                    Some(want)
                );
            }
            let elapsed = t.elapsed().as_nanos();
            if elapsed > 20_000_000 || count >= 1 << 19 {
                println!("{name},{count},{elapsed}");
                break;
            }
            count *= 2;
        }
    }
}
