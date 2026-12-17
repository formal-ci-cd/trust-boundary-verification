//! 保存対象の非空性を実行直前に観測する．仮定は遷移だけを絞り，
//! ファイル，保存成功，実行順を生成しない．
use super::{Compiler, SharedObject, and, atom, not, or};
use serde::Serialize;

#[derive(Serialize)]
pub struct UploadPresence {
    pub job: usize,
    pub step: usize,
    pub source: String,
    pub objects: Vec<String>,
    pub assumed: bool,
    /// 実行位置・ifが成立した時の対象あり，対象なし，名前未解決．
    pub available: String,
    pub empty: String,
    pub unresolved: String,
    /// 生の outcome が success 又は failure になった履歴（skip を除く）．
    pub attempted: String,
}

impl Compiler {
    pub(super) fn upload_presence(
        &mut self,
        j: usize,
        s: usize,
        enabled: &str,
        candidates: &[(SharedObject, Option<String>)],
    ) {
        let assumed = self.restrictions.assume_upload_present;
        if !assumed && !self.restrictions.trace_upload_presence {
            return;
        }
        let source = self.input.jobs[j].steps[s].source.clone();
        let stem = format!("upload_j{j}_s{s}");
        let at = format!("(pc_j{j} = s{s} & {enabled})");
        let mut selected = vec![];
        let mut found = vec![];
        for (object, selector) in candidates {
            let guard = selector.as_deref().unwrap_or("TRUE").to_owned();
            selected.push(guard.clone());
            found.push(and([guard, self.save_present(j, object)]));
        }
        // 候補は同じ upload の step 出力の排他的なリテラル値．
        // 動的名の未解決は空集合と区別し，元の失敗経路を保存する．
        let resolved = format!("{stem}_resolved");
        self.upload_defines.insert(resolved.clone(), or(selected));
        let available = format!("{stem}_available");
        let empty = format!("{stem}_empty");
        let unresolved = format!("{stem}_unresolved");
        let attempted = format!("{stem}_attempted");
        let outcome = format!("outcome_j{j}_s{s}");
        self.upload_defines
            .insert(available.clone(), and([at.clone(), or(found)]));
        self.upload_defines.insert(
            empty.clone(),
            and([at.clone(), resolved.clone(), not(&available)]),
        );
        self.upload_defines
            .insert(unresolved.clone(), and([at, not(&resolved)]));
        self.upload_defines.insert(
            attempted.clone(),
            format!(
                "({outcome} = {} | {outcome} = {})",
                atom("success"),
                atom("failure")
            ),
        );
        // actor を含めるのは TRANS だけ．空のとき他のjob，idle，cancelを妨げない．
        if assumed {
            self.ts
                .constraints
                .push(format!("actor = {} -> !{empty}", j + 1));
            self.input.diagnostic("assumed-upload-present", &source,
                "対象を解決できたuploadの実行直前に，除外後の対象が1つ以上存在すると仮定．実行・保存成功・特定の子は保証しない．前提の成立と実行到達を別途確認する");
        }
        for symbol in [&available, &empty, &unresolved, &attempted] {
            self.ts
                .properties
                .insert(format!("no_{symbol}"), format!("AG !{symbol}"));
        }
        self.upload_presence.push(UploadPresence {
            job: j,
            step: s,
            source,
            assumed,
            available,
            empty,
            unresolved,
            attempted,
            objects: candidates.iter().map(|(o, _)| o.id.clone()).collect(),
        });
    }
}
