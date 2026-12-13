//! restore 点飽和モデル M_sat^{pt,(i)⁺}(W) の代表登録（opt-in: compile --saturation）．
//! 本文定義9.6（C1′〜C5）と付録G7 定義A.19・A.21 を実装する．
//! restrictions.saturation=false（既定）ではこのモジュールは何もしない．
//! OFF のときの生成 SMV と map.json は --saturation 導入前とバイト同一である．
//!
//! 差分の所在:
//! - 代表登録（このファイル）: 初期 TRUE の id，宣言操作の version 記号への字面同一 DEFINE（C1′），
//!   宣言 run と同一 run・配置先 restore 手順より前 step・post=false の割当（C2′），
//!   配置先 restore 点の files_under から構築する member 領域（C3），
//!   epoch は宣言域内の共通値 INIT 0（A.5 前提）．
//! - 保存側ゲート差分（compiler.rs 側）: 衝突ゲート disjunction の範囲フィルタと
//!   combined armed の exact 読みを exact^dec へ置き換える（C5）．
//!   cache_save_count と post hook フィルタからの除外（C4）も compiler.rs 側．
use super::{Compiler, MemberSnapshot, SharedObject};
use crate::{artifact_path, ir::Operation, smv::atom};
use std::collections::BTreeSet;

/// SaveSig(W) の署名 σ = (宣言 run の scope 文脈, key, version 記号)．
/// A3-K・A3-V により，宣言 cache 保存操作の静的解決済み key と明示・有限候補 version から有限構成する．
struct Signature {
    run: usize,
    name: String,
    version_symbol: String,
    version: Option<String>,
    job: usize,
    step: usize,
}

impl Compiler {
    /// (σ, pt) ごとに代表 object を 1 組登録する（定義9.6 の restore 点飽和）．
    /// 代表へ save 呼び出しは配線しない（C4）．ゲート側の除外は compiler.rs のフィルタで行う．
    /// 配置不可能（C2′ 不成立）の restore 点が 1 つでもあれば Err: 非可視代表を置くのは
    /// 飽和移転（系 A.28）の非到達主張を偽って成立させる（単一 run・restore が step 0 の
    /// 構成で k=2 実行が transfer に到達する実例。Codex レビュー 2026-11-28）。
    pub(super) fn register_saturation_reps(&mut self) -> Result<(), String> {
        if !self.restrictions.saturation {
            return Ok(());
        }
        // SaveSig(W): 宣言 cache 保存 object（fn save 呼出形 2430 直接保存・2769 combined post-save）
        // の静的解決済み key のみ．Artifact 保存（2068）は衝突ゲートを持たないので対象外（A.19 末尾）．
        let mut signatures: Vec<Signature> = Vec::new();
        let mut seen = BTreeSet::new();
        // 初期 remote Cache 在庫は宣言 cache 保存操作でないので SaveSig(W) へ入れない。
        // saturation と非空在庫の併用は compile 入口で拒否するため、ここは空集合になる。
        for obj in self
            .objects
            .iter()
            .filter(|o| o.cache && !o.saturation_rep && !o.initial)
        {
            let owner = obj.job.expect("宣言 cache 保存 object は job を持つ");
            let version_symbol = format!("version_j{}_s{}", owner, obj.step.expect("同上"));
            if !seen.insert((
                self.input.jobs[owner].run,
                obj.name.clone(),
                version_symbol.clone(),
            )) {
                continue;
            }
            signatures.push(Signature {
                run: self.input.jobs[owner].run,
                name: obj.name.clone(),
                version_symbol,
                version: obj.version.clone(),
                job: owner,
                step: obj.step.expect("宣言 cache 保存 object は step を持つ"),
            });
        }
        // restore 点 pt: restore 手順を宣言する Cache 操作（combined の restore 手順を含む）．
        let mut points: Vec<(usize, usize, String)> = Vec::new();
        for (j, job) in self.input.jobs.iter().enumerate() {
            for (s, step) in job.steps.iter().enumerate() {
                for op in &step.operations {
                    if let Operation::Cache {
                        path,
                        restore: true,
                        ..
                    } = op
                    {
                        points.push((j, s, path.clone()));
                    }
                }
            }
        }
        // epoch 域は宣言操作ベース（930–947）で代表数に依存しない．共通値 INIT 0 は
        // 具体保存の最大 epoch（cache_save_count 上限）以下で全代表共通（A.5 前提）．
        let epoch_domain = self.cache_epoch_domain();
        let mut registered = 0;
        let mut unplaced: Vec<String> = Vec::new();
        for sig in &signatures {
            for (j, s, path) in &points {
                // C2′: (job, step, post=false) 割当は σ の宣言 run と同一 run（scope 式同式）で，
                // 候補フィルタ（2247–2251: o.job ≠ j または (!o.post ∧ o.step < s)）を通過する．
                let placement = if self.input.jobs[*j].run == sig.run {
                    if *s > 0 {
                        Some((*j, *s - 1))
                    } else {
                        // 配置先 restore 手順が step 0: 同じ run の別 job へ置く（o.job ≠ j で通過）．
                        self.input
                            .jobs
                            .iter()
                            .enumerate()
                            .find(|(k, job)| *k != *j && job.run == sig.run)
                            .map(|(k, _)| (k, 0))
                    }
                } else {
                    // 別 run の restore 点: 宣言操作の (job, step) へ置く（o.job ≠ j で通過）．
                    Some((sig.job, sig.step))
                };
                let (job, step) = match placement {
                    Some(pair) => pair,
                    None => {
                        // 同一 run に他 job がなく step 0 より前も取れない配置は，候補フィルタを
                        // 通過させる割当が存在しない。非可視代表を置いて非到達を演じさせるよりは
                        // 生成を拒否する（定義9.6 C2′ の実現可能性 = 付録 A.7.3 残務 #3）。
                        unplaced.push(format!(
                            "σ=({}, {}, {}) at restore (j{}, s{})",
                            sig.run, sig.name, sig.version_symbol, *j, *s
                        ));
                        continue;
                    }
                };
                let id = format!("object_{}", self.objects.len());
                let source = format!(
                    "saturation representative σ=({}, {}, {}) at restore (j{}, s{})",
                    sig.run, sig.name, sig.version_symbol, *j, *s
                );
                // C1′/A.19の1: 代表の id は初期 TRUE（初期在庫）．宣言 object の初期 FALSE と区別する．
                self.ts.boolean(&id, true, &source);
                // 由来旗 U は INIT で自由（定義9.6「member 存在と由来旗 U は INIT 自由」）．
                self.ts
                    .declare(&format!("{id}_untrusted"), "VAR", "boolean", None, &source);
                // C1′: version DEFINE は自らの配置 (job, step) ではなく σ の宣言操作の version 記号へ
                // 字面同一（A.19 の 4 の C1′）．available の version 連言が当該点で同式になる．
                self.ts
                    .defines
                    .insert(format!("{id}_version"), sig.version_symbol.clone());
                self.ts.declare(
                    &format!("{id}_epoch"),
                    "VAR",
                    &format!("0..{epoch_domain}"),
                    Some("0"),
                    "Cache保存時刻",
                );
                // C3（反例A.17で反証レベルの必要条件）: member 領域は σ の保存側ではなく
                // 配置先 restore 点の files_under(j, path) の相対パス集合から構築する．
                // present/untrusted は INIT 自由 boolean（更新遷移は配線しない）．
                for (file, _) in self.files_under(*j, path) {
                    let relative = artifact_path::relative_to(&file, path);
                    let prefix = format!("{id}_member_{}", atom(&relative));
                    let presence = format!("{prefix}_present");
                    let origin = format!("{prefix}_untrusted");
                    self.ts.declare(&presence, "VAR", "boolean", None, &id);
                    self.ts.declare(&origin, "VAR", "boolean", None, &id);
                    self.members.push(MemberSnapshot {
                        object: id.clone(),
                        relative_path: relative,
                        presence,
                        origin,
                        source_file: None,
                        ws_file: None,
                        initial: false,
                        contents: Vec::new(),
                    });
                }
                // C4: cache_save_count（1807–1814相当）と post hook フィルタ（2418–2420相当）の
                // 対象にしない．save 呼び出しの配線は行わない．
                self.objects.push(SharedObject {
                    id,
                    job: Some(job),
                    step: Some(step),
                    name: sig.name.clone(),
                    path: path.clone(),
                    // 飽和代表は Cache なので，検索 pattern も単一 path を 1 件として揃える．
                    patterns: vec![path.clone()],
                    // 飽和代表は SaveSig の version 記号で同一性を決めるため、宣言時の path 列は
                    // 未把握扱い（空）にして CPS-2 の列比較の対象にしない．
                    cache_version_paths: Vec::new(),
                    cache: true,
                    version: sig.version.clone(),
                    post: false,
                    include_hidden_files: false,
                    saturation_rep: true,
                    initial: false,
                    inventory_id: None,
                    merge: None,
                });
                registered += 1;
            }
        }
        if !unplaced.is_empty() {
            return Err(format!(
                "--saturation 生成中止: 代表の候補フィルタ通過割当が存在しない restore 点が {} 件（定義9.6 C2′ 不成立。非可視代表による非到達主張は飽和移転の一般化根拠にならない）。該当: {}",
                unplaced.len(),
                unplaced.join("; ")
            ));
        }
        self.input.diagnostic(
            "saturation",
            "model",
            &format!(
                "restore点飽和モデル（変種(i)⁺）: 代表 {registered} 組を登録（|SaveSig|={} × restore点数={}）",
                signatures.len(),
                points.len()
            ),
        );
        Ok(())
    }
}
