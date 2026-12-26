//! NuSMVの宣言・初期条件・更新規則を保持し，最後に文字列へ出力する．
//! ここでは到達可能性を計算しない．候補の探索は生成後のNuSMVが行う．
//! compilerから受けた変数・式・更新列を入力とし，NuSMVへ渡すモデル文字列を出力する．
use serde::Serialize;
use std::collections::{BTreeMap, BTreeSet};

/// 文字列を16進数の識別子へ変換し，SMV予約語・空白・記号との衝突を避ける．
pub fn atom(text: &str) -> String {
    // 同じ入力文字列から必ず同じ記号を作り，異なるArtifact名などが衝突しないようにする．
    let mut s = String::from("v");
    for b in text.bytes() {
        s.push_str(&format!("{b:02x}"));
    }
    s
}
pub fn and(items: impl IntoIterator<Item = String>) -> String {
    // 受け取った条件列を1つの配列へ集めてから，SMVの論理積として結合する．
    let v: Vec<_> = items.into_iter().collect();
    if v.is_empty() {
        // 条件が1つもない論理積はTRUEとする．例えばneedsなしのjobを余計に禁止しない．
        "TRUE".into()
    } else {
        format!("({})", v.join(" & "))
    }
}
pub fn or(items: impl IntoIterator<Item = String>) -> String {
    let v: Vec<_> = items.into_iter().collect();
    if v.is_empty() {
        // 候補が1つもない論理和はFALSEとする．取得候補なしを成功扱いにしない．
        "FALSE".into()
    } else {
        format!("({})", v.join(" | "))
    }
}
pub fn not(value: &str) -> String {
    format!("!({value})")
}

/// 同一初期状態を問う式はAGを付けずに出力し，単独検査でも同じ表記と照合する．
pub(crate) fn initial_outcome(name: &str) -> Option<String> {
    let at = name.strip_prefix("no_")?.strip_suffix("_same_initial")?;
    let (prefix, phase) = at.rsplit_once('_')?;
    if !matches!(phase, "saved" | "sent") {
        return None;
    }
    let (yes, no) = match prefix {
        "pr_outcome" | "denied_outcome" => ("yes", "no"),
        _ => {
            let number = prefix.strip_prefix("delivery_object_")?;
            if number.parse::<usize>().ok()?.to_string() != number {
                return None;
            }
            ("gain", "plain")
        }
    };
    Some(format!(
        "!(EF ({at} & EF {prefix}_{yes}) & EF ({at} & EF {prefix}_{no}))"
    ))
}

pub(crate) const RECEIPT_ENDINGS: [&str; 3] = ["gain", "plain", "missing"];

/// 進入直後から到達可能な終了の集合を一つに限定する．空集合と全集合は既存式を再利用．
pub(crate) fn exact_delivery_queries(p: &str, at: &str) -> impl Iterator<Item = (String, String)> {
    (1u8..7).map(move |mask| {
        let mut body = at.to_string();
        let mut suffix = String::new();
        for (i, label) in RECEIPT_ENDINGS.iter().enumerate() {
            let term = if mask & (1 << i) != 0 {
                suffix.push('_');
                suffix.push_str(label);
                format!("EF {p}_{label}")
            } else {
                format!("!(EF {p}_{label})")
            };
            body = format!("({body} & {term})");
        }
        (
            format!("no_{at}_entry_exact{suffix}"),
            format!("AG !(!{at} & EX {body})"),
        )
    })
}

/// 世代別に，同じ進入状態から異なる終了へ進めるかを問う．
/// 生成時と，NuSMVの回答を名前に対応付けるときに同じ宣言を使用する．
pub(crate) fn delivery_queries(p: &str, at: &str) -> Vec<(String, String)> {
    let g = format!("EF {p}_gain");
    let r = format!("EF {p}_plain");
    let m = format!("EF {p}_missing");
    let mut queries = vec![(format!("no_{at}"), format!("AG !{at}"))];
    for (label, body) in [
        ("gain", format!("({at} & {g})")),
        ("plain", format!("({at} & {r})")),
        ("missing", format!("({at} & {m})")),
        ("both_received", format!("(({at} & {g}) & {r})")),
        ("gain_missing", format!("(({at} & {g}) & {m})")),
        ("plain_missing", format!("(({at} & {r}) & {m})")),
        ("three", format!("((({at} & {g}) & {r}) & {m})")),
        ("stuck", format!("({at} & !(EF {p}_end))")),
    ] {
        queries.push((
            format!("no_{at}_entry_{label}"),
            format!("AG !(!{at} & EX {body})"),
        ));
    }
    queries
}

/// 検査時にも同じ式名と本文を照合する．終端に至る経路が一つ以上あるときだけ
/// 「終了するなら一方だけ」が成立する．entryは !at からatに入る遷移の直後．
pub(crate) fn outcome_queries(
    prefix: &str,
    at: &str,
    classify: bool,
) -> Vec<(&'static str, String)> {
    let yes = format!("{prefix}_yes");
    let no = format!("{prefix}_no");
    let end = format!("{prefix}_end");
    let branch = format!("(({at} & EF {yes}) & EF {no})");
    let stuck = format!("({at} & !(EF {end}))");
    let mut queries = vec![
        ("", format!("AG !{at}")),
        ("_yes", format!("AG !({at} & EF {yes})")),
        ("_no", format!("AG !({at} & EF {no})")),
        ("_branch", format!("AG !{branch}")),
        ("_stuck", format!("AG !{stuck}")),
    ];
    if classify {
        let y = format!("(({at} & EF {yes}) & !(EF {no}))");
        let n = format!("(({at} & EF {no}) & !(EF {yes}))");
        queries.extend([
            ("_entry_only_yes", format!("AG !(!{at} & EX {y})")),
            ("_entry_only_no", format!("AG !(!{at} & EX {n})")),
            ("_entry_branch", format!("AG !(!{at} & EX {branch})")),
            ("_entry_stuck", format!("AG !(!{at} & EX {stuck})")),
            ("_only_yes", format!("AG !{y}")),
            ("_only_no", format!("AG !{n}")),
            ("_may_block", format!("AG !({at} & EF !(EF {end}))")),
            ("_may_diverge", format!("AG !({at} & EG !{end})")),
        ]);
    }
    queries
}

#[derive(Debug, Clone, Serialize)]
pub struct Variable {
    pub kind: String,
    pub domain: String,
    pub initial: Option<String>,
    pub source: String,
}
#[derive(Default)]
pub struct TransitionSystem {
    /// 状態ではない文字列の列挙値を宣言し，未定義記号になることを防ぐ．
    pub constants: BTreeSet<String>,
    pub variables: BTreeMap<String, Variable>,
    pub defines: BTreeMap<String, String>,
    pub initial: Vec<String>,
    pub constraints: Vec<String>,
    pub updates: BTreeMap<String, Vec<(String, String)>>,
    pub properties: BTreeMap<String, String>,
}
impl TransitionSystem {
    pub fn declare(
        &mut self,
        name: &str,
        kind: &str,
        domain: &str,
        initial: Option<&str>,
        source: &str,
    ) {
        // 同じ記号を複数回参照しても，最初に宣言した同じ変数を使う．
        self.variables.entry(name.into()).or_insert(Variable {
            kind: kind.into(),
            domain: domain.into(),
            initial: initial.map(str::to_string),
            source: source.into(),
        });
    }
    // 更新されるBooleanのVARを，指定された初期値で宣言するための補助関数である．
    pub fn boolean(&mut self, name: &str, initial: bool, source: &str) {
        self.declare(
            name,
            "VAR",
            "boolean",
            Some(if initial { "TRUE" } else { "FALSE" }),
            source,
        );
    }
    // FROZENVARは初期状態ごとに候補を選ぶが，同じ実行経路では値を変更しない．
    pub fn frozen(&mut self, name: &str, domain: &str, source: &str) {
        self.declare(name, "FROZENVAR", domain, None, source);
    }
    // IVARは遷移ごとに選べる入力であり，actorや操作成否などを表す．
    pub fn input(&mut self, name: &str, domain: &str) {
        self.declare(name, "IVAR", domain, None, "scheduler/operation input");
    }
    pub fn update(&mut self, name: &str, guard: String, value: String) {
        // 更新対象ごとにguardと次の値を並べ，後でnext変数のcaseへ変換する．
        self.updates
            .entry(name.into())
            .or_default()
            .push((guard, value));
    }
    pub fn latch(&mut self, name: &str, guard: String) {
        // latchは一度成立した履歴をTRUEのまま保持する．現在のfile由来とは別の状態である．
        self.update(name, guard, "TRUE".into());
    }
    pub fn render(&self) -> String {
        let mut s =
            String::from("-- Rust YAML-to-SMV: finite official shared-state model\nMODULE main\n");
        if !self.constants.is_empty() {
            s.push_str(&format!(
                "CONSTANTS {};\n",
                self.constants
                    .iter()
                    .cloned()
                    .collect::<Vec<_>>()
                    .join(", ")
            ));
        }
        // 外部固定条件，遷移入力，更新状態を別の宣言区画へ出力する．
        for kind in ["FROZENVAR", "IVAR", "VAR"] {
            let vars: Vec<_> = self
                .variables
                .iter()
                .filter(|(_, v)| v.kind == kind)
                .collect();
            // その種類の変数が存在する場合だけ区画を出力し，空の宣言を避ける．
            if !vars.is_empty() {
                s.push_str(&format!("{kind}\n"));
                for (n, v) in vars {
                    s.push_str(&format!("  {n} : {};\n", v.domain));
                }
            }
        }
        // DEFINEは他の変数から計算できる式に使い，独立した状態数を増やさない．
        if !self.defines.is_empty() {
            s.push_str("DEFINE\n");
            for (n, v) in &self.defines {
                s.push_str(&format!("  {n} := {v};\n"));
            }
        }
        // INITは複数runの共有設定やevent/forkの整合性を初期状態へ課す．
        for condition in &self.initial {
            s.push_str(&format!("INIT {condition}\n"));
        }
        // ASSIGN内で，各VARの初期値と次状態をまとめて生成する．
        s.push_str("ASSIGN\n");
        for (name, v) in self.variables.iter().filter(|(_, v)| v.kind == "VAR") {
            // 初期値が定義された状態だけinitを出力する．外部候補はこのVARの処理へ入れない．
            if let Some(initial) = &v.initial {
                s.push_str(&format!("  init({name}) := {initial};\n"));
            }
            // caseは上から最初に成立するguardを採用し，該当しなければ状態を保持する．
            if let Some(updates) = self.updates.get(name) {
                s.push_str(&format!("  next({name}) := case\n"));
                for (g, value) in updates {
                    s.push_str(&format!("    {g} : {value};\n"));
                }
                s.push_str(&format!("    TRUE : {name};\n  esac;\n"));
            // 更新規則がないVARは自己保持し，勝手に値が変わる非決定状態にしない．
            } else {
                s.push_str(&format!("  next({name}) := {name};\n"));
            }
        }
        // TRANSはschedulerや取得候補の選択を制約し，不可能な操作の組合せを排除する．
        for c in &self.constraints {
            s.push_str(&format!("TRANS {c}\n"));
        }
        // CTLSPECへ検査式を出力する．真偽の判定そのものはここでは行わない．
        for (name, expr) in &self.properties {
            s.push_str(&format!("CTLSPEC NAME {name} := {expr};\n"));
        }
        s
    }
}
