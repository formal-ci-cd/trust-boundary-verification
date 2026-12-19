use super::*;

fn options() -> Restrictions {
    Restrictions {
        trace_lineage: Some("object_0:result.txt".into()),
        lineage_receipt: Some([1, 0]),
        l2_site: Some([1, 1]),
        trace_write_scopes: vec!["contents".into()],
        ..auto_success()
    }
}

#[test]
fn explicit_target_combines_the_selected_receipt_and_right_at_read_time() {
    for (event, write, read, want) in [
        ("pull_request", true, "cat payload/result.txt", true),
        ("pull_request", false, "cat payload/result.txt", false),
        ("push", true, "cat payload/result.txt", false),
        (
            "pull_request",
            true,
            "|\n          echo blue > payload/result.txt\n          cat payload/result.txt",
            false,
        ),
        (
            "pull_request",
            true,
            "|\n          cat payload/result.txt\n          exit 1",
            true,
        ),
    ] {
        let f = Fixture::new();
        let pair = f.pair(event, read, write);
        let text = fs::read_to_string(&pair[0]).unwrap();
        fs::write(
            &pair[0],
            text.replace("python build.py", "echo blue > result.txt"),
        )
        .unwrap();
        let (c, r) = f.check(&pair, options());
        assert_eq!(c.manifest.primary_property, "no_l2_target");
        let l2 = c.manifest.l2_target.as_ref().unwrap();
        assert_eq!(l2.receipt.destination, "/workspace/payload/result.txt");
        assert!(!l2.initial_inventory);
        assert!(c.manifest.lineage.as_ref().unwrap().require_untrusted);
        assert_eq!(!property(&r, "l2_target"), want, "{event} {write} {read}");
        if read.contains("exit 1") {
            assert!(!additional_property(
                &f,
                &c,
                "AG !(l2_target & pc_j1 = failed)"
            ));
        }
    }
}

#[test]
fn absent_ambiguous_or_earlier_read_is_not_scored_as_unreachable() {
    for (read, site) in [
        ("echo blue", [1, 1]),
        ("cat payload/result.txt", [1, 0]),
        ("cat payload/result.txt", [0, 1]),
        (
            "|\n          cat payload/result.txt\n          cat payload/result.txt",
            [1, 1],
        ),
    ] {
        let f = Fixture::new();
        let files = f.pair("pull_request", read, true);
        let text = fs::read_to_string(&files[0]).unwrap();
        fs::write(
            &files[0],
            text.replace("python build.py", "echo blue > result.txt"),
        )
        .unwrap();
        let ir = parser::parse_workflows(&files).unwrap();
        let err = compiler::compile(
            ir,
            Restrictions {
                l2_site: Some(site),
                ..options()
            },
        )
        .err()
        .expect("reject unexpressible read");
        assert!(err.contains("l2-site"), "{err}");
    }
}

#[test]
fn selecting_the_wrong_receipt_does_not_inherit_the_other_delivery() {
    for index in 0..2 {
        let f = Fixture::new();
        let files = f.pair("pull_request", "cat payload/result.txt", true);
        let file = &files[1];
        let yaml = fs::read_to_string(file).unwrap();
        let block = yaml
            .split("    steps:\n")
            .nth(1)
            .unwrap()
            .split("      - run:")
            .next()
            .unwrap();
        fs::write(file, yaml.replace(block, &block.repeat(2))).unwrap();
        let (c, r) = f.check(
            &files,
            Restrictions {
                lineage_receipt: Some([1, index]),
                l2_site: Some([1, 2]),
                ..options()
            },
        );
        assert_eq!(!property(&r, "l2_target"), index == 1);
        assert_eq!(c.manifest.l2_target.unwrap().receipt.step, index);
    }
}
