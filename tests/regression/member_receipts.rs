//! 単一の受渡しで保存物，受信，権限，読取りを区別する．入力は実行しない．
use super::*;

fn observe(c: &compiler::Compiled, f: &Fixture, symbols: &[&str]) -> Vec<bool> {
    let mut model = c.smv.clone();
    for symbol in symbols {
        model += &format!("CTLSPEC AG !{symbol};\n");
    }
    let result =
        verification::verify(&f.put("probe.smv", &model), &f.root.join("check.log"), 40).unwrap();
    assert_eq!(result.exit_code, Some(0));
    assert_eq!(result.initial_states_nonempty, Some(true));
    assert!(
        fs::read_to_string(f.root.join("check.log"))
            .unwrap()
            .contains("No deadlock state exists")
    );
    symbols.iter().map(|s| !property(&result, s)).collect()
}

#[test]
fn named_member_without_reader_is_observable_and_scope_specific() {
    for write in [false, true] {
        let f = Fixture::new();
        let paths = f.pair("pull_request", "echo done", write);
        let producer = fs::read_to_string(&paths[0]).unwrap();
        fs::write(
            &paths[0],
            producer.replace("python build.py", "echo item > result.txt"),
        )
        .unwrap();
        let r = Restrictions {
            trace_write_scopes: vec!["contents".into()],
            ..fixed("pull_request")
        };
        let plain = compiler::compile(parser::parse_workflows(&paths).unwrap(), r.clone()).unwrap();
        assert!(!plain.smv.contains("member_receipt_"));
        assert!(
            serde_json::to_value(&plain.manifest)
                .unwrap()
                .get("member_receipts")
                .is_none()
        );
        let c = compiler::compile(
            parser::parse_workflows(&paths).unwrap(),
            Restrictions {
                trace_member_receipts: true,
                ..r
            },
        )
        .unwrap();
        let [m] = &c.manifest.member_receipts[..] else {
            panic!("expected one receipt")
        };
        assert_eq!(m.key.destination, "/workspace/payload/result.txt");
        assert_eq!((m.key.job, m.key.step), (1, 0));
        assert_eq!(
            observe(
                &c,
                &f,
                &[&m.received, &m.untrusted, &m.scoped_write["contents"]]
            ),
            [true, true, write]
        );
    }
}

#[test]
fn restore_without_member_or_skipped_step_is_not_a_receipt() {
    for skip in [false, true] {
        let f = Fixture::new();
        let paths = f.pair("pull_request", "echo done", true);
        let producer = fs::read_to_string(&paths[0]).unwrap();
        fs::write(
            &paths[0],
            producer.replace(
                "python build.py",
                if skip {
                    "echo item > result.txt"
                } else {
                    "echo done"
                },
            ),
        )
        .unwrap();
        if skip {
            let reader = fs::read_to_string(&paths[1]).unwrap();
            fs::write(
                &paths[1],
                reader.replace(
                    "- uses: actions/download",
                    "- if: false\n        uses: actions/download",
                ),
            )
            .unwrap();
        }
        let c = compiler::compile(
            parser::parse_workflows(&paths).unwrap(),
            Restrictions {
                trace_member_receipts: true,
                ..fixed("pull_request")
            },
        )
        .unwrap();
        let mut names = vec!["transfer"];
        for m in &c.manifest.member_receipts {
            names.extend([m.received.as_str(), m.untrusted.as_str()]);
        }
        if skip {
            assert_eq!(names.len(), 3);
        }
        assert!(!observe(&c, &f, &names).contains(&true));
    }
}

#[test]
fn cache_branches_share_an_observation_and_lookup_does_not_restore() {
    for lookup in [true, false] {
        let f = Fixture::new();
        let path=f.put("in.yml",&format!("on: push\njobs:\n  read:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/cache/restore@v4\n        with:\n          key: sample\n          path: restored\n          lookup-only: {lookup}\n"));
        let r: Restrictions = serde_json::from_str(
            r#"{
          "trace_member_receipts":true, "operation_outcome":true,
          "runs":[{"run":"run0","event":"push","default_branch":"main","base_branch":"main"}],
          "cache_inventory_complete":true,
          "cache_inventory":[{"id":"first","scope":{"branch":"main"},"created_order":1,
             "path":"/workspace/original","key":"sample","untrusted":false,
             "members":[{"relative_path":"entry.txt","contents":["item"]}]}]
        }"#,
        )
        .unwrap();
        let c = compiler::compile(parser::parse_workflows(&[path]).unwrap(), r).unwrap();
        if lookup {
            assert!(c.manifest.member_receipts.is_empty());
        } else {
            let [m] = &c.manifest.member_receipts[..] else {
                panic!("expected a single receipt")
            };
            assert_eq!(m.key.destination, "/workspace/original/entry.txt");
            assert_eq!(observe(&c, &f, &[&m.received, &m.untrusted]), [true, false]);
        }
    }
}
