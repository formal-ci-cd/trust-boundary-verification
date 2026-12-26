//! 複数の受信先を同じ保存世代内で束ねる．復元しない終了を権限差なしの復元に含めない．
use super::{Compiler, and, finished, or};

pub(super) struct Delivery {
    saved: String,
    receipts: Vec<String>,
    gains: Vec<String>,
}

impl Delivery {
    pub(super) fn new(saved: String) -> Self {
        Self {
            saved,
            receipts: Vec::new(),
            gains: Vec::new(),
        }
    }
    pub(super) fn add(&mut self, receipt: &str, gain: &str) {
        self.receipts.push(receipt.into());
        self.gains.push(gain.into());
    }
}

impl Compiler {
    pub(super) fn classify_delivery(&mut self, from: usize, to: usize, id: &str, d: Delivery) {
        let jobs = |run| {
            self.input
                .jobs
                .iter()
                .enumerate()
                .filter_map(move |(i, j)| (j.run == run).then_some(i))
        };
        let wait = and(jobs(to).map(|j| format!("pc_j{j} = waiting")));
        let sent = and(jobs(from).map(finished));
        let end = and([sent.clone(), and(jobs(to).map(finished))]);
        let p = format!("delivery_{id}");
        let saved = format!("{p}_saved");
        let sent_at = format!("{p}_sent");
        let gain = format!("{p}_gain");
        let plain = format!("{p}_plain");
        let missing = format!("{p}_missing");
        self.ts.defines.extend([
            (saved.clone(), and([d.saved, wait])),
            (sent_at.clone(), and([saved.clone(), sent])),
            (format!("{p}_end"), end),
            (format!("{p}_received"), or(d.receipts)),
            (format!("{p}_crossed"), or(d.gains)),
            (gain.clone(), format!("({p}_end & {p}_crossed)")),
            (
                plain.clone(),
                format!("({p}_end & {p}_received & !{p}_crossed)"),
            ),
            (missing.clone(), format!("({p}_end & !{p}_received)")),
        ]);
        for at in [saved, sent_at] {
            if self.restrictions.compare_initial_outcomes {
                // 初期点だけを共有し，保存・送信まで別の履歴を許す．未復元はplainに含めない．
                let name = format!("no_{at}_same_initial");
                let formula =
                    crate::smv::initial_outcome(&name).expect("numbered artifact generation");
                self.ts.properties.insert(name, formula);
            }
            self.ts
                .properties
                .extend(crate::smv::delivery_queries(&p, &at));
            if self.restrictions.exact_receipt_outcomes {
                self.ts
                    .properties
                    .extend(crate::smv::exact_delivery_queries(&p, &at));
            }
        }
    }
}
