//! YAMLの見た目から独立して，workflow・job・stepと解析条件を保持する．
//! Serializeは，この構造をsource mapのJSONにも出力するための指定である．
//! parserが作ったデータをcompilerへ渡し，manifestへ保存する型をまとめる．
//! Optionは未指定と明示値，enumは操作の種類を区別し，未信頼性と権限を混ぜない．
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;

pub const DEFAULT_JOB_LIMIT: usize = 32;
pub const DEFAULT_STEP_LIMIT: usize = 64;

/// 未対応を到達性とは分けて記録し，モデル内の不達を安全保証として表示しない．
#[derive(Debug, Clone, Serialize)]
pub struct Diagnostic {
    /// 集計やテストで参照する診断コード．表示文の変更と識別を切り離す．
    pub code: String,
    /// 元YAMLのファイル名と論理path．実ファイルを変更するためのpathではない．
    pub source: String,
    /// 未対応の効果や条件を説明する文．CTLの真偽とは別の情報として残す．
    pub message: String,
}

/// `actions/download-artifact` が取得候補集合を選ぶ仕方（v8 の `pattern`・name 省略・
/// 閉じた形の `artifact-ids`）。
/// 単一 name 取得はこの欄が `None` で，[`Operation::Download`] の name 欄だけを照合する。
/// `merge-multiple: true` と、数値 literal および任意式の `artifact-ids` は未対応のまま。
#[derive(Debug, Clone, Serialize)]
#[serde(tag = "kind")]
pub enum ArtifactCollection {
    /// 静的 `pattern` による artifact 名の照合（意味は [`crate::artifact_name`]）。
    Pattern { pattern: String },
    /// `name` 省略による全件取得。
    All,
    /// `artifact-ids` の token が指す `${{ steps.<ID>.outputs.artifact-id }}` の step ID。
    /// 公式は取得元 run の一覧（latest: true）を server が採番した数値 ID で絞るため、**ID の値
    /// は保持しない**。同じ job の先行 upload step が作った object との対応関係だけを意味とし、
    /// 数値を object 番号や架空の文字列へ対応させない。parser が閉じた形と先行 upload 由来
    /// だけを透過する。
    Ids {
        steps: Vec<String>,
        /// 入力がカンマを含まない単一 token だったか。展開後に空文字になる token だけのとき、
        /// カンマが残らない入力は全体が空になるので L61 の `!!inputs.artifactIds` が falsy に
        /// なって全件取得へ落ちる。カンマが残る入力は展開後も空でないので L109-111 の throw
        /// （step 失敗）側になり、全件取得には落ちない。
        single_token: bool,
        /// 同じ呼出しに静的 `pattern` が併記されているか。公式は IDs 入力が空でなければ pattern を
        /// 読まないが、単一 token が空文字へ展開して入力全体が空になるときは一覧経路へ落ち、そこで
        /// `if (inputs.pattern)` が効く（L157-164）。pattern 無しの一覧経路＝全件取得との区別ため、
        /// 空文字展開し得る入力（`single_token`）のときだけ保持する。
        fallback_pattern: Option<String>,
    },
}

/// 文字列の辞書を各所へ渡す代わりに，対応する操作をenumの選択肢で表す．
#[derive(Debug, Clone, Serialize)]
#[serde(tag = "kind")]
pub enum Operation {
    /// 原本を確認したsetup Actionの内部Cache．compile開始時に観測値付きCacheかUnsupportedへ変換する．
    /// `manager` は `with.cache`（または公式の既定値）から決めた package manager 名，
    /// `read_only` は `cache-read-only` 指定（復元だけ行って post 保存をしない）．
    SetupCache {
        action: String,
        reference: String,
        manager: String,
        workflow_sha256: String,
        #[serde(default, skip_serializing_if = "is_false")]
        read_only: bool,
        /// setup-java の `cache-jdk` 入力状態（TD-2）。`cache` 入力が空でも
        /// `cache-jdk: true` なら JDK 単独の Cache 操作を作る判断に使う
        /// （原本 `util.ts:44-47` `isJdkCacheEnabled` + `cleanup-java.ts:35` の
        /// `if (!jobStatus || (!cache && !cacheJdk)) return;`）。
        #[serde(default, skip_serializing_if = "Option::is_none")]
        jdk_input: Option<SetupJdkInput>,
    },
    Write {
        path: String,
    },
    Copy {
        from: String,
        to: String,
    },
    Remove {
        path: String,
    },
    Read {
        path: String,
    },
    /// Opaque の観測点．本文全体の効果，必ず読んだという事実，出力値を表さない．
    FileCandidate {
        path: String,
        role: String,
    },
    Checkout,
    Upload {
        name: String,
        /// 非圧縮のファイルは指定された通常ファイル型と同じ位置でだけ扱う．
        #[serde(skip_serializing_if = "is_false")]
        raw_file: bool,
        /// 解決済みの検索 pattern 列。指定順を保ち，先頭 `!` は除外を表す。
        /// 1 回の upload は pattern 数にかかわらず 1 つの Artifact とする。
        paths: Vec<String>,
        include_hidden_files: bool,
        /// v4.3.5 は artifact-id と artifact-url だけを設定する．
        #[serde(skip_serializing_if = "is_false")]
        absent_artifact_digest: bool,
        /// 初期v4は artifact-id だけを設定する．
        #[serde(default, skip_serializing_if = "is_false")]
        absent_artifact_url: bool,
        if_no_files_found: String,
        overwrite: bool,
    },
    /// `actions/upload-artifact/merge`（v7.0.2 の merge サブAction）。公式は pattern に一致する
    /// Artifact を一時目录へ展開し、そのまま1つの Artifact に再保存する
    /// （`src/merge/merge-artifacts.ts` L21-75）。一時 dir は workspace の追跡対象ではない
    /// （`merge-artifacts.ts` L21・L89-95）ので、合成物が file 状態として現れることはない。
    MergeArtifacts {
        /// 合成後の Artifact 名（`name:`。既定は `merged-artifacts`）。
        name: String,
        /// 候補の artifact 名を選ぶ glob（`pattern:`。既定は `*`）。
        pattern: String,
        /// `separate-directories: true` は候補を `tmpDir/<artifact名>/` へ分ける。
        /// false は全候補を `tmpDir` 直下へ展開するので、候補同士が同じ member 相対パスに重なり得る。
        separate_directories: bool,
        /// `delete-merged: true` は再保存後に候補を name 単位で削除する。
        delete_merged: bool,
        /// `include-hidden-files`。false は dot 成分を持つ member を合成物に含めない。
        include_hidden_files: bool,
    },
    Download {
        /// 候補Artifactのname selector．
        name: String,
        /// 取得後のworkspace内の復元先．保存元pathと同じである必要はない．
        path: String,
        /// trueならworkflow_run.idで選ばれた上流run，falseなら同じrunを取得元にする．
        upstream: bool,
        source_run: Option<String>,
        /// 対応済みのGITHUB_TOKEN参照があるかを示し，実tokenは取得しない．
        authenticated: bool,
        /// v8は取得後のdigest不一致を既定で失敗にする．旧版のmanifestは変えない．
        #[serde(skip_serializing_if = "Option::is_none")]
        digest_mismatch: Option<String>,
        /// 候補集合の選び方．None は従来の単一 name 取得（name 欄だけを使う）で，
        /// Some のときだけ pattern または全件の集合選択になる．省略時の map は変えない．
        #[serde(skip_serializing_if = "Option::is_none")]
        collection: Option<ArtifactCollection>,
        /// `merge-multiple: true`。公式は候補をすべて `path` 直下へ展開する
        /// （`download-artifact.ts` L189-195 の path 式）。v5以降のfalse は 2件以上のときだけ
        /// `path/<artifact名>/` を作る。既定 false なので map には出さない（既存 map を変えない）。
        /// 単一 name 取得（`collection: None`）は公式も true/false 共通で `path` 直下なので、
        /// この旗は候補集合取得の意味を持つ `Some` のときだけ効く。
        #[serde(skip_serializing_if = "is_false")]
        merge_multiple: bool,
        /// download-artifact v4 の集合取得は1件でも名前別ディレクトリ．
        /// 明示名と merge-multiple は版に関係なく直下に置く．
        #[serde(skip_serializing_if = "is_false")]
        nested_single: bool,
    },
    Cache {
        /// setup-nodeはprefix hitでもcache-hit=trueを返す．保存抑止のexact判定とは別にする．
        #[serde(skip_serializing_if = "is_false")]
        hit_on_any: bool,
        /// 保存keyまたは主検索key．
        key: String,
        /// 保存元・復元先となる追跡領域の root．公式の保存単位は path **列**なので，
        /// 複数指定では here には共通祖先が入り，選択は [`Self::cache_paths`] の pattern 列で行う．
        /// 単一指定では従来どおりその path 自体であり，`cache_paths` は空（map・SMV を変えない）．
        path: String,
        /// 公式 `getInputAsArray(Inputs.Path)` の結果を解決した pattern 列（先頭 `!` は除外）．
        /// 2件以上・除外を含むときだけ立てる。空のときは `path` 1件と同じ意味で、IR 出力しない。
        #[serde(skip_serializing_if = "Vec::is_empty")]
        cache_paths: Vec<String>,
        /// `getCacheVersion` が hash へ入れる列（dist L43408-43422）は、**filesystem 解決前**の
        /// `getInputAsArray` 結果そのもの（改行分割・行 trim・空行除去・`!` 正規化まで）。
        /// [`Self::cache_paths`]（解決後の保存対象 pattern）とは別物で、`./dist` と `dist`、
        /// `dist/**` と `dist` は保存対象が同じでも別 version になる（CPS-2）。
        /// 入力の `with.path` から直接導く値なので map.json には出さない（`#[serde(skip)]`）。
        #[serde(skip)]
        cache_version_paths: Vec<String>,
        /// 主keyの検索で見つからない場合に，順に試すprefix列．
        restore_keys: Vec<String>,
        /// 明示saveまたはcombined Actionのpost-saveを持つかを示す．
        save: bool,
        /// main stepでCache検索を行うかを示す．
        restore: bool,
        /// trueなら検索結果だけを出力し，fileの復元・transfer履歴を更新しない．
        lookup: bool,
        /// 検索結果が空なら復元stepを失敗させる．前方一致は検索成功に含める．
        fail_on_miss: bool,
        /// 検証用のopaqueなversion同値性ラベル．実サービスのhashと混同しない．
        version: Option<String>,
        /// setup Action 由来で、かつ `Restrictions::setup_restore_failure` が on のときだけ立つ．
        /// restore API 失敗事象を自由入力として立て、公式の帰属（step 失敗／警告継続）を分ける．
        /// 既定（off）では None のままなので IR・map・SMV は不変．
        #[serde(default, skip_serializing_if = "Option::is_none")]
        restore_error: Option<SetupRestoreError>,
        /// setup Action 由来で、`Restrictions::setup_post_save_failure` が on のときだけ立つ。
        /// post 保存 API 失敗事象の公式帰属（上方 `SetupSaveError` の根拠）。on では保存試行
        /// latch を立て、失敗が立った実行では object を作らない。SetFailed 系は post で
        /// `had_failure` を立てる。既定 off では IR・map・SMV は現状と byte 同一。
        #[serde(default, skip_serializing_if = "Option::is_none")]
        save_api_failure: Option<SetupSaveError>,
        /// Cache API **以外** の post 例外（TD-1）。`--setup-post-save-failure` のときだけ
        /// step 単位の自由入力 `setup_post_other_failure_j<j>_s<s>` を立てる。
        /// `SetFailedBeforeSave` はその操作の保存試行を消し、`SetFailedIndependent` は
        /// 保存を試行させたまま job 失敗だけ立てる（帰属は列挙体の doc の原本）。
        /// 既定 off では None のままなので IR・map・SMV は現状と byte 同一。
        #[serde(default, skip_serializing_if = "Option::is_none")]
        post_other_error: Option<SetupPostOtherError>,
        /// setup-java の wrapper / JDK cache など、同一 step の **追加** Cache 操作。
        /// true の操作は `cache-hit` 出力と主 Cache の version/choice 記号を共有しない
        /// （操作ごとに `version_j<j>_s<s>_<key>` と `choice_j<j>_s<s>_<key>` を持つ）。
        /// 値・出典・適用時点は binding の additional 観測値で明示する（架空の既定値を作らない）。
        #[serde(default, skip_serializing_if = "is_false")]
        internal: bool,
        /// setup Action の明示 binding 由来の操作。公式の `cache-hit` 出力は Boolean で、
        /// miss でも false を書く（空文字にしない）: setup-python cache-distributor.ts:95、
        /// setup-java cache.ts:269、setup-go cache-restore.ts:41、setup-dotnet
        /// cache-restore.ts:27。actions/cache 本体は miss 時に空文字のまま。
        #[serde(default, skip_serializing_if = "is_false")]
        setup_binding: bool,
    },
    /// 閉じた契約を命令列として保持し，順序・分岐・output/env更新を失わない．
    Program {
        program: crate::shell::Program,
    },
    NoEffect,
    /// 本文を実行せず，追跡中のfileを生成・削除・保持し，読む可能性をモデル化する．
    Opaque {
        script: String,
    },
    /// 公式Action以外の転送を，公式Artifact/Cache経路として代用しない．
    Unsupported {
        action: String,
    },
}
fn is_false(value: &bool) -> bool {
    !*value
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
pub struct PathInput {
    #[serde(flatten)]
    pub source: PathSource,
    pub value: String,
}

#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(tag = "kind")]
pub enum PathSource {
    /// 同一出力の参照を共有する仮定．valueは実パスではなく記号．
    Symbolic {
        origin: String,
        owner: usize,
        step: Option<usize>,
        key: String,
        external: bool,
    },
    /// opt-in．問い合わせ結果の具体的な文字列・他のパスとの別名関係は未確定．
    DirectoryQuery {
        step: usize,
        key: String,
        channel: String,
        command: String,
    },
    Output {
        step: usize,
        key: String,
    },
    Environment {
        step: usize,
        key: String,
    },
    Needs {
        job: String,
        key: String,
    },
}

/// 全件待ちを保存群の最終遷移にまとめた場合の元の同期点．
#[derive(Debug, Clone, Copy, Serialize, PartialEq, Eq)]
#[serde(tag = "kind", rename_all = "kebab-case")]
pub enum UploadJoin {
    Wait { step: usize },
    WaitAll { step: usize },
    Implicit,
}

/// 同期する一群の展開済みstep番号は first..first+count．先行する前景操作は追い越せない．
#[derive(Debug, Clone, Copy, Serialize, PartialEq, Eq)]
pub struct ParallelUploads {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub join: Option<UploadJoin>,
    /// 下位ビットから順に，完了して初めて次の子を起動できる位置を示す．
    #[serde(skip_serializing_if = "Option::is_none")]
    pub foreground_mask: Option<u16>,
    pub first: usize,
    pub count: usize,
}

#[derive(Debug, Clone, Serialize)]
pub struct Step {
    #[serde(skip_serializing_if = "Option::is_none")]
    pub parallel: Option<ParallelUploads>,
    /// 同一Composite呼出しの内部ifだけに有効な匿名step位置．
    #[serde(skip)]
    pub private_guard_owner: Option<usize>,
    /// 明示した実験でのみ成功時に1行を同時出力する．
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub matrix_output_rows: Vec<BTreeMap<String, String>>,
    /// 型の感度分析に限り，mkdirの明示されたディレクトリを通常ファイル候補から外す．
    #[serde(skip)]
    pub directory_hints: Vec<String>,
    /// runner既定のShell用パスと既知のOS名．Actionsのenv contextへは公開しない．
    #[serde(default, skip_serializing_if = "BTreeMap::is_empty")]
    pub shell_roots: BTreeMap<String, String>,
    /// with.path に使った先行stepの出力・環境．呼出し時に実際の値を照合する．
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub path_inputs: Vec<PathInput>,
    /// 空でないとき i 番目の操作は i 番目の候補を選んだ場合だけ実行する．
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub path_cases: Vec<PathInput>,
    /// checkoutのrefに指定した式の照合用．値やtokenをmanifestへ複写しない．
    #[serde(skip)]
    pub checkout_ref: Option<String>,
    /// 外部履歴を要求する取得の入力記録．選択や復元が成立した根拠にはしない．
    #[serde(skip_serializing_if = "Option::is_none")]
    pub external_artifact_selector: Option<BTreeMap<String, String>>,
    /// opt-in の生成過程モデル専用．明示的な PR merge checkout をソースで照合．
    #[serde(skip)]
    pub pr_merge_checkout: bool,
    /// YAMLのstep id，または省略時に付ける内部ID．steps contextの参照に使う．
    pub id: String,
    /// idをYAMLで明示したか．steps contextのキーは明示したidだけなので，省略時に付けた内部ID
    /// （`index0`など）を名前に書いた参照は解決しない．map.jsonには出さない．
    #[serde(skip_serializing)]
    pub explicit_id: bool,
    /// workflow/jobのenvへstep指定を重ねた静的環境を保持する．
    pub env: BTreeMap<String, String>,
    pub env_overrides: BTreeMap<String, String>,
    /// 明示指定されたrunの作業directory．Noneの場合はworkspaceを使う．
    #[serde(skip_serializing_if = "Option::is_none")]
    pub working_directory: Option<String>,
    /// このstepを元YAMLへ戻すための位置情報．
    pub source: String,
    /// 元のif式．compilerがASTへ解析し，現在のcontextでSMVのguardへ変換する．
    pub condition: String,
    /// 失敗時のoutcomeを残したまま，conclusionを成功として扱うかを示す．
    pub continue_on_error: bool,
    /// このstepに対応する局所操作またはAction契約の効果列．
    pub operations: Vec<Operation>,
}

/// 再利用workflowの戻り待機点．子jobの失敗とskipを通常のneeds成功条件と分けて集約する．
#[derive(Debug, Clone, Serialize)]
pub struct CallCompletion {
    pub gate: String,
    pub children: Vec<String>,
}

#[derive(Debug, Clone, Serialize)]
pub struct Job {
    /// 外部再利用workflowの呼出し制御のみを表すための参照．
    #[serde(skip_serializing_if = "Option::is_none")]
    pub unresolved_call: Option<String>,
    /// 可視化用の元job位置．通常manifestの互換性を保つため別出力へ渡す．
    #[serde(skip)]
    pub source: String,
    /// 展開後の識別子．matrixの各組合せを別jobとして区別する．
    pub id: String,
    /// 元YAMLのjob ID．needsの参照を全matrixインスタンスへ展開するために保持する．
    pub original_id: String,
    /// このjobインスタンスに割り当てた静的matrix値．他候補とは別の実行状態を持つ．
    pub matrix: BTreeMap<String, String>,
    /// 展開候補と生成元outputの一致を，同一実行内で確認する．
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub matrix_conditions: Vec<(String, String)>,
    /// workflowとjobの宣言を重ねた静的env．stepの上書きはStep側へ保持する．
    pub env: BTreeMap<String, String>,
    /// 明示modeがなければNoneとし，政策版とイベントから既定値を導出する．
    pub cache_mode: Option<String>,
    /// job自身の失敗履歴は残し，依存先とrun全体に伝える失敗だけを抑制する．
    #[serde(skip_serializing_if = "is_false")]
    pub continue_on_error: bool,
    pub fail_fast: bool,
    pub max_parallel: Option<usize>,
    pub outputs: BTreeMap<String, String>,
    /// ModelInput.workflows配列の添字．同名jobでも所属runを区別する．
    pub run: usize,
    /// 依存先の展開後job ID．matrixの元job名はparserで全インスタンスへ展開する．
    pub needs: Vec<String>,
    /// job開始時に評価するif式．step内のifとは参照するstatusが異なる．
    pub condition: String,
    /// Noneは上位から継承，空mappingは明示的に権限なしという違いを保つ．
    pub permissions: Option<BTreeMap<String, String>>,
    /// runs-onから導出したOS．未確認のself-hosted labelはUnknownと診断する．
    pub runner_os: String,
    /// このjob内で順に実行するstep列．別jobのstepとはschedulerで交互に進み得る．
    pub steps: Vec<Step>,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub call_gates: Vec<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub call_completion: Option<CallCompletion>,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub permission_ceilings: Vec<Option<BTreeMap<String, String>>>,
}

#[derive(Debug, Clone, Serialize)]
pub struct Trigger {
    /// onに宣言されたイベント名．同じworkflowに複数のTriggerを保持できる．
    pub event: String,
    /// typesで指定されたactivity．省略時は対応するイベントの既定候補を使う．
    pub activities: Vec<String>,
    /// 順序を保持したbranch filter．!patternによる除外も元の位置で評価する．
    pub branches: Vec<String>,
    /// workflow_run.workflowsの名前列．run間の接続先を決める情報である．
    pub upstream_names: Vec<String>,
}

#[derive(Debug, Clone, Serialize)]
pub struct Workflow {
    #[serde(skip_serializing_if = "std::collections::BTreeSet::is_empty")]
    pub boolean_inputs: std::collections::BTreeSet<String>,
    /// workflow単位のconcurrency group．有限run間で競合し得るかを調べるために保持する．
    pub concurrency: Option<String>,
    pub cancel_in_progress: String,
    /// 入力順に付けるrun0などのID．workflow定義と，モデル内の有限な1実行を結び付ける．
    pub id: String,
    /// workflow_run.workflowsと照合するYAMLのname．
    pub name: String,
    /// 入力したYAMLの識別情報．
    pub source: String,
    /// 宣言された全イベントを保持し，最初のイベントだけへ固定しない．
    pub triggers: Vec<Trigger>,
    /// jobに指定がない場合に継承するworkflowレベルの権限．
    pub permissions: Option<BTreeMap<String, String>>,
    /// ModelInput.jobsの添字列．上流run全体の完了を調べるときに使う．
    pub jobs: Vec<usize>,
}

#[derive(Debug, Clone, Serialize)]
pub struct ModelInput {
    pub workflows: Vec<Workflow>,
    pub jobs: Vec<Job>,
    pub diagnostics: Vec<Diagnostic>,
}

/// 感度試験に限る外部仮定．job, step はIRでの0始まりの位置，nameも照合する．
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(tag = "kind", rename_all = "snake_case", deny_unknown_fields)]
pub enum ArtifactAssumption {
    UpstreamRead {
        job: usize,
        step: usize,
        name: String,
    },
    ForkMember {
        job: usize,
        step: usize,
        name: String,
        relative: String,
    },
}

/// このjobの当該パスを通常ファイルとする外部の型情報．stepは宣言元の照合用．
/// 存在・内容・出所はこの指定で変更しない．
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct UploadFileRoot {
    pub job: usize,
    pub step: usize,
    pub path: String,
}

/// 未知処理で生成された出力から，直前の共有由来への依存をどう許すか．
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum OpaqueFlow {
    All,
    PerOutput,
    PerEdge,
}

/// 外部forkからのpull_requestに由来する配置を絞る受信側の権限条件．
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "kebab-case")]
pub enum PrPlacement {
    Any,
    ContentsWrite,
    /// 権限不問の配置を主式にし，起点の成立・指定メンバーの保存も観測する．
    Stages,
    /// 指定した別run間で，ファイルを含む保存物の復元を4段階で観測する．
    Objects,
    /// 外部PRのArtifactを，送信側にないcontents書込み権限で受け取る経路を禁止する．
    Boundary,
    /// objectsと同じ状態遷移に，Artifactの生成箇所と受信先ごとのCTL式を追加する．
    Generations,
    /// objectsと同じ遷移で，保存後と生成側終了後に復元あり・なしの終了経路を問う．
    Outcomes,
}

impl PrPlacement {
    pub(crate) fn observes_objects(self) -> bool {
        matches!(
            self,
            Self::Objects | Self::Boundary | Self::Generations | Self::Outcomes
        )
    }
}

/// 数値は展開済みstepの0起算の位置，文字列はYAMLで明示したID．
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(untagged)]
pub enum RouteStep {
    Index(usize),
    Id(String),
}

impl RouteStep {
    pub(crate) fn resolve(&self, job: &Job) -> Result<usize, String> {
        let index = match self {
            Self::Index(i) if *i < job.steps.len() => Some(*i),
            Self::Id(id) if !id.trim().is_empty() => {
                // 文字種だけが異なる重複は曖昧として拒否し，指定そのものは完全一致とする．
                let mut matches = job
                    .steps
                    .iter()
                    .enumerate()
                    .filter(|(_, s)| s.explicit_id && s.id.eq_ignore_ascii_case(id));
                matches
                    .next()
                    .and_then(|(i, s)| (s.id == *id && matches.next().is_none()).then_some(i))
            }
            _ => None,
        };
        index.ok_or_else(|| {
            format!(
                "denied_artifact_route: job {} のstep {self:?} がないか一意に決まりません",
                job.id
            )
        })
    }
}

/// 受入れを禁止する1経路．runはtrace_run_pairから取得する．
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct DeniedArtifactRoute {
    pub from_job: String,
    pub from_step: RouteStep,
    pub to_job: String,
    pub to_step: RouteStep,
    pub name: String,
}

/// 明示したnullを規則なしとして処理すると，主式の意味が変わる．
fn read_route<'de, D: serde::Deserializer<'de>>(
    d: D,
) -> Result<Option<DeniedArtifactRoute>, D::Error> {
    DeniedArtifactRoute::deserialize(d).map(Some)
}

/// 部分scenarioもCLIもこの型へ正規化する．未知のフィールドは誤字を黙認せず拒否する．
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct Restrictions {
    /// 不透明な保存領域で観測したい member．存在の仮定とは独立．
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub observe_members: Vec<String>,
    /// 記号化した単一成分の等値比較を指定した有限集合に限定する実験．
    #[serde(default, skip_serializing_if = "std::collections::BTreeSet::is_empty")]
    pub path_values: std::collections::BTreeSet<String>,
    /// 展開後のjobごとの変換上限．シナリオの意味には含めず，呼出し側だけが変更する．
    #[serde(skip)]
    pub step_limit: Option<std::num::NonZeroUsize>,
    /// 型が分からない単一Artifactパスについて，通常ファイルと置く場合を別の初期条件にする．
    #[serde(default, skip_serializing_if = "is_false")]
    pub branch_upload_kind: bool,
    /// 単独Cacheの型は明示指定した場合だけ観測に反映し，領域の存在とは分ける．
    #[serde(default, skip_serializing_if = "is_false")]
    pub branch_cache_kind: bool,
    /// Cacheで取得側から逆引きする未知名を，選択可能な保存物に限定して比較する．
    #[serde(default, skip_serializing_if = "is_false")]
    pub match_cache_demands: bool,
    /// uploadの実行時に保存候補集合の非空性を仮定．Cacheには適用しない．
    #[serde(default, skip_serializing_if = "is_false")]
    pub assume_upload_present: bool,
    /// 正のパスに一致するファイルがあることだけを要求し，選択後に空となる場合を許す．
    #[serde(default, skip_serializing_if = "is_false")]
    pub assume_upload_input: bool,
    /// 対象stepのsourceを完全一致で指定する．展開後に一意に定まる場合に限る．
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub assume_upload_input_at: Vec<String>,
    #[serde(default, skip_serializing_if = "is_false")]
    pub trace_upload_presence: bool,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub upload_file_roots: Vec<UploadFileRoot>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub artifact_assumptions: Vec<ArtifactAssumption>,
    /// fork の merge checkout 成功後，同一jobでの生成過程にPRが影響し得ると仮定する．
    #[serde(default, skip_serializing_if = "is_false")]
    pub assume_pr_merge_checkout: bool,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    /// setup内部Cacheの実行時観測値．未指定時は推測で補わず診断を残す．
    pub setup_cache_bindings: Vec<crate::setup_cache::Binding>,
    #[serde(default)]
    /// runごとの部分制約．省略されたフィールドは候補探索を残す．
    pub runs: Vec<RunRestriction>,
    /// permissions未指定時のrepository既定write権限．全runで同じ値を参照する．
    pub repository_default_write: Option<bool>,
    /// 明示された場合のみ，モデル内の全runで共通の owner/repository．
    #[serde(skip_serializing_if = "Option::is_none")]
    pub github_repository: Option<String>,
    /// 公開範囲を明示した場合，公開repositoryで利用できないfork設定を排除する．
    #[serde(skip_serializing_if = "Option::is_none")]
    pub repository_visibility: Option<String>,
    /// fork PRへwrite tokenを提供するrepository設定．runごとに別の値にはしない．
    pub send_write_tokens: Option<bool>,
    /// true/falseなら操作の成否を固定し，省略時は各stepでNuSMVが選択する．
    pub operation_outcome: Option<bool>,
    /// 過去事例と現行modeの規則を混ぜないため，政策版を明示的に保持する．
    pub cache_policy: Option<String>,
    #[serde(default)]
    /// restore点飽和モデル M_sat^{pt,(i)⁺}(W) の生成を有効化するオプトイン．
    /// false（既定）では飽和代表を1つも登録せず，生成SMVとmap.jsonは現状と同一．
    pub saturation: bool,
    #[serde(default)]
    /// 利用箇所ごとの履歴と性質を追加し，照合・読取り・未知処理を個別に説明する．
    pub trace_uses: bool,
    /// None は従来の未信頼の共有読取りを全生成先へ伝搬する条件．
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub opaque_flow: Option<OpaqueFlow>,
    /// per-edgeを，現在の由来の寄与が等しい入力ごとにまとめる．
    #[serde(default, skip_serializing_if = "is_false")]
    pub group_opaque_edges: bool,
    /// 未知処理の読取り対象をパスごとに独立に選ぶ．
    #[serde(default, skip_serializing_if = "is_false")]
    pub per_path_opaque_reads: bool,
    /// 1回目の変換で列挙した受信先を2回目の作業領域の追跡パスに追加する．
    #[serde(default, skip_serializing_if = "is_false")]
    pub track_received_paths: bool,
    /// 未列挙の一致物を含むCacheを受け取ったときの処理順を観測する．
    #[serde(default, skip_serializing_if = "is_false")]
    pub trace_cache_residuals: bool,
    /// 同一jobの受信直後（途中のスキップを許す場合も別記）の読取り許可だけを観測する．
    #[serde(default, skip_serializing_if = "is_false")]
    pub trace_receipt_windows: bool,
    /// 信頼度を問わず共有由来の読取りを観測する．lineage併用で対象別にも記録する．
    #[serde(default, skip_serializing_if = "is_false")]
    pub trace_received_reads: bool,
    /// 復元由来の入力があるときに未知処理が読む場合と読まない場合を観測する．
    #[serde(default, skip_serializing_if = "is_false")]
    pub trace_opaque_reads: bool,
    /// 比較のため各遷移で未知処理の読取りを禁止する．明示的な読取りは残す．
    #[serde(default, skip_serializing_if = "is_false")]
    pub no_opaque_reads: bool,
    /// 読取り候補の直前のファイル更新がArtifactの具体的なmember復元かを記録する．
    #[serde(default, skip_serializing_if = "is_false")]
    pub trace_artifact_origins: bool,
    /// Cache復元効果と同じ遷移で選択されたobjectの番号を記録する．
    #[serde(default, skip_serializing_if = "is_false")]
    pub trace_cache_sources: bool,
    /// 復元時の具体的なメンバーごとに受信と未信頼な由来を観測する．
    #[serde(default, skip_serializing_if = "is_false")]
    pub trace_member_receipts: bool,
    /// 保存物単位の復元．個々のメンバーの存在や内容は保証しない．
    #[serde(default, skip_serializing_if = "is_false")]
    pub trace_object_receipts: bool,
    /// 異なるrun間で保存物の復元または具体メンバーの配置を観測する．[保存元run, 受信先run]．
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub trace_run_pair: Option<[usize; 2]>,
    /// trace_run_pair のうち，未信頼なメンバーまたは保存物に絞る．
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub trace_pr_placement: Option<PrPlacement>,
    /// 同じ初期状態から，outcomesは復元有無，boundaryは各世代の復元時の権限差を比較．
    #[serde(default, skip_serializing_if = "is_false")]
    pub compare_initial_outcomes: bool,
    /// 到達可能な各時点と，その時点に入る遷移の直後を区別して終端を分類する．
    #[serde(default, skip_serializing_if = "is_false")]
    pub classify_completions: bool,
    /// boundaryで，同じ世代の保存直後から復元の有無・権限差を区別する．
    #[serde(default, skip_serializing_if = "is_false")]
    pub classify_receipts: bool,
    /// 同じ進入状態で可能な終了分類の組合せを，それ以外が不能なことも含めて検査する．
    #[serde(default, skip_serializing_if = "is_false")]
    pub exact_receipt_outcomes: bool,
    /// 設定時だけ，指定したArtifact受渡しの禁止を主検査式にする．
    #[serde(
        default,
        deserialize_with = "read_route",
        skip_serializing_if = "Option::is_none"
    )]
    pub denied_artifact_route: Option<DeniedArtifactRoute>,
    /// jobの暗黙の成功条件とsuccess()を直接の依存先から全祖先へ広げる感度比較．
    #[serde(default, skip_serializing_if = "is_false")]
    pub require_successful_ancestors: bool,
    /// 固定名のArtifact上書きで削除と作成の間に他のjobを許す対照モデル．
    #[serde(default, skip_serializing_if = "is_false")]
    pub split_artifact_overwrite: bool,
    /// 上書きで実行する削除が成功する条件に限る感度比較．作成成功は別に判定する．
    #[serde(default, skip_serializing_if = "is_false")]
    pub assume_overwrite_delete: bool,
    /// 名前指定のArtifact取得で，通常成功・認可済み・候補ありなら未選択を認めない対照．
    #[serde(default, skip_serializing_if = "is_false")]
    pub require_artifact_selection: bool,
    /// 全jobへの外部取消し入力を禁止する．スキップや実行失敗は制約しない．
    #[serde(default, skip_serializing_if = "is_false")]
    pub disable_cancel_input: bool,
    /// モデル内の object 番号と具体メンバーの組を起点とする由来追跡．
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub trace_lineage: Option<String>,
    /// 指定メンバーを受け取る一つの地点 [job, step] からだけ由来を伝える．
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub lineage_receipt: Option<[usize; 2]>,
    /// 同じ受信地点に複数の配置先があるとき，対応表の絶対パスで対象を指定する．
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub lineage_destination: Option<String>,
    /// L2の確認対象となる展開後の明示読取り [job, step]．
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub l2_site: Option<[usize; 2]>,
    /// 起点のメンバー自体が未信頼のときだけ由来の印を付ける．
    #[serde(default, skip_serializing_if = "is_false")]
    pub lineage_require_untrusted: bool,
    /// 追跡する利用について，指定スコープのwrite権限を各jobに出力する．
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub trace_write_scopes: Vec<String>,
    #[serde(default, skip_serializing_if = "is_false")]
    pub trace_checkout_inputs: bool,
    /// 反復するCacheの選択条件をDEFINEで共有する．
    #[serde(default, skip_serializing_if = "is_false")]
    pub share_cache_guards: bool,
    /// Cacheの優先順位をグループ化し，最大epochの式を共有する．
    #[serde(default, skip_serializing_if = "is_false")]
    pub compact_cache_priority: bool,
    /// 最大epochを遷移ごとに一意に決まる補助入力で表す．
    #[serde(default, skip_serializing_if = "is_false")]
    pub constrain_cache_priority: bool,
    /// 同じ保存の条件をepochやmemberごとに展開しない．
    #[serde(default, skip_serializing_if = "is_false")]
    pub share_cache_save_guards: bool,
    #[serde(default)]
    pub files: Vec<FileRestriction>,
    #[serde(default)]
    /// 実行開始時点で remote に存在する Cache 在庫。既定は空で、その場合は実行内保存だけを候補にする。
    /// 入力にない在庫の実在は主張しない（`cache_inventory_complete` で網羅性を明示するまで開いている）。
    pub cache_inventory: Vec<CacheInventoryEntry>,
    #[serde(default)]
    /// 供給した在庫が、モデル領域内の初期 Cache 候補全体を網羅する明示前提。
    /// GitHub の全 cache についての主張ではなく、枚挙・LLM判断・変換の成否からは導かない。
    pub cache_inventory_complete: bool,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    /// `hashFiles()`/`runner.os` を含む key を評価点で解決するときの前提と突合材料。既定は空で、
    /// 空でも変換器が模型の構造から解決できるものは derived として解決する（入力を信任しない）。
    pub cache_keys: Vec<CacheKeyAssumption>,
    #[serde(default)]
    /// setup Action の restore API 失敗事象を自由入力として立てるオプトイン。
    /// false（既定）では失敗事変を1つも作らず、生成 SMV・map.json・診断は現状と byte 同一。
    /// on では公式の帰属に分ける: setup-node / setup-dotnet / setup-java は main step 失敗、
    /// setup-python は警告継続＋`cache-hit=false`、setup-go は警告継続＋`cache-hit` 未設定。
    /// 失敗事象そのものは模型の世界に無い入力（サービス側の挙動）なので、既定で開かない。
    pub setup_restore_failure: bool,
    #[serde(default)]
    /// setup Action の post 保存 API 失敗事象を自由入力として立てるオプトイン。
    /// false（既定）では事象を1つも作らず、生成 SMV・map.json・診断は現状と byte 同一。
    /// on では公式の帰属に分ける（`SetupSaveError` の根拠コメント）: node / python /
    /// dotnet / java は post setFailed、go は warning 継続。post が実行される条件
    /// （job 完了・非 cancelled・armed）自体は事象の有無と変えない。
    pub setup_post_save_failure: bool,
    #[serde(default)]
    /// Cache 復元が file を元場所へ配置した事実を `restore_placed_j<j>_<file>` latch で
    /// 観測可能にするオプトイン（群2 review: file 変数の初期値だけでは「復元による配置」と
    /// 「開始時点から在った」を区別できない）。意味は観察のみで、到達集合・object・転送の
    /// 効果は変えない。false（既定）では変数を1も作らず SMV・map は現状と byte 同一。
    pub observe_restore_placement: bool,
}

/// setup Action が公式に restore API 失敗をどう扱うか（`cases/contracts.json` の `restore_error`）。
/// 模型側は this を持つ Cache 操作だけで帰属を分け、Action 名のパターン照合はしない。
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "kebab-case")]
pub enum SetupRestoreError {
    /// restoreCache の例外が main の try に届き step 失敗（node: main.ts／dotnet: setup-dotnet.ts:197-200／java: setup-java.ts:332）。
    MainFail,
    /// 例外を catch して警告し、`cache-hit=false` で継続（python: cache-distributor.ts:74-77）。
    /// state への primaryKey 書込みは restore の後（:81）なので、post 保存の前提も消える。
    WarnHitFalse,
    /// 例外を catch して警告し継続。この経路では `cache-hit` 出力を設定しない（go: main.ts:95-103）。
    /// state の primaryKey は restore 前に書くため、post 保存経路は残る。
    /// setup-java の JDK 復元も同じ形（`jdk-cache.ts:44-47` で catch して warning。
    /// 復元失敗でも JDK 下载経路が残る。TD-2: 主 Cache の MainFail とは別の自由入力にする）。
    WarnUnset,
}

/// setup-java の `cache-jdk` 入力状態（TD-2）。原本 `util.ts:44-47`:
/// 入力が非空ならその boolean、未指定なら `Boolean(cache)` に従う。
/// binding の供給だけで YAML の無効化を覆わない判断に使う。
#[derive(Debug, Clone, PartialEq, Eq, Serialize)]
#[serde(rename_all = "kebab-case")]
pub enum SetupJdkInput {
    /// `cache-jdk: true`（明示有効）
    ExplicitTrue,
    /// `cache-jdk: false`（明示無効。binding を供給しても JDK 操作を作らない）
    ExplicitFalse,
    /// 未指定 → `Boolean(cache)`。内側は解決済みの `cache` 入力が有効かどうか。
    DefaultedFromCache(bool),
    /// `true`/`false` 以外の値。公式 `getBooleanInput` は throw し、`saveCaches()` の
    /// 内側（`cleanup-java.ts:34`）なので `ignoreError` で警告になる＝JDK 経路は無効。
    /// 文字列は診断に表示するため保持する。
    Invalid(String),
}

/// setup Action の post **Cache API** 失敗事象の公式の帰属（例外が発生した箇所から
/// 最初の catch まで追った結果。TD-1 訂正: 旧版は python / java を `SetFailed` にしていた）。
/// 意味は帰属共通で、post の保存 **試行** は残り、Cache entry（object）は作られない。
/// 適用範囲: setup Action 由来の Cache 保存だけで立てる。`actions/cache` 本体の save は
/// 失敗時の成否を呼び出し側 step が直接受けるため、この分類は持たない。
///
/// 固定SHA原本での判定（`call site` → `最初の catch`）:
/// - setup-node: `cache-save.ts:64` の `saveCache` は内側で catch されず、`run()` の
///   `:30-32 catch { core.setFailed }` に届く → job 失敗
/// - setup-dotnet: `cache-save.ts:49` → `run():20-22 catch { core.setFailed }` → job 失敗
/// - setup-python: `cache-save.ts:65-71` の**内側** `try/catch` が受け
///   `core.info('[warning]…')` + return。外側 `:20-23` には届かない → job 非失敗
/// - setup-java: `cleanup-java.ts:77` `await ignoreError(saveCaches())`。`:64-73` の
///   `ignoreError` が `core.warning` で受ける → job 非失敗
/// - setup-java JDK: `jdk-cache.ts:184-202` entry ごとに catch（info / warning）→ job 非失敗
/// - setup-go: `cache-save.ts:82` → `run():29-38 catch { core.warning }` → job 非失敗
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "kebab-case")]
pub enum SetupSaveError {
    /// 例外を内側 catch / `ignoreError` で受け、警告のみ。job 成否・state・出力を変えない
    /// （python / java / JDK / go）。
    ApiWarnContinue,
    /// 例外が post `run()` の catch に届き `core.setFailed`（main step が成功でも job 失敗）
    /// （node / dotnet）。
    ApiSetFailed,
}

/// Cache API **以外** の post 例外の公式帰属（TD-1: API 例外と同一事象にまとめない）。
/// `--setup-post-save-failure` のときだけ、step 単位の自由入力として立てる。
#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize)]
#[serde(rename_all = "kebab-case")]
pub enum SetupPostOtherError {
    /// 保存前の例外（state の JSON 解析など）→ 外側 catch が setFailed し、保存試行に至らない。
    /// setup-python `cache-save.ts:36` `JSON.parse(cachePathState)` → `run():20-23 setFailed`
    SetFailedBeforeSave,
    /// Cache 保存と独立の例外 → setFailed は立つが保存は best-effort で続く。
    /// setup-java `cleanup-java.ts:75-78`（`await removeGpgHome(); await ignoreError(saveCaches())`。
    /// setFailed 自体は job を失敗させるが同一 post の後続処理は止めない。GPG 以外の
    /// `setFailed` を Cache 保存失敗として扱わないこと）
    SetFailedIndependent,
}

/// 初期 Cache 在庫の scope 指定。`branch` と `run` のどちらか一方だけを指定する。
/// `run` 参照は scope を表すだけで、その run を在庫の作成者とは扱わない。
#[derive(Debug, Clone, Default, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CacheInventoryScope {
    #[serde(skip_serializing_if = "Option::is_none")]
    /// 分岐ラベルの直値。base branch・default branch からの可視性判定も通常の branch として扱う。
    pub branch: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    /// 入力順の run ID または一意な workflow 名。PR merge ref スコープの在庫を表す。
    pub run: Option<String>,
}

/// 初期 Cache 在庫 1 件の archive 内 member。
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CacheInventoryMember {
    /// 保存 archive からの相対 path。絶対 path と `..` は拒否する。復元先の再配置は行わない。
    pub relative_path: String,
    /// 初期状態で 1 度だけ選ぶ内容候補。復元のたびに引き直さない。
    pub contents: Vec<String>,
}

/// 実行開始時点で既存の remote Cache 1 件。既定値を作らず、順・由来・網羅性は明示させる。
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CacheInventoryEntry {
    /// map.json へ残す一意の display id。SMV の記号には使わず、生成済みの安全記号を別に作る。
    pub id: String,
    pub scope: CacheInventoryScope,
    /// 保存時の primary key。動的キーは unresolved のまま残すため、静的文字列だけを許す。
    pub key: String,
    /// 保存元・復元先の領域。member path の妥当性検査にだけ使い、Cache 同一性の選別には使わない。
    pub path: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    /// 検証用のopaqueなversion同値性ラベル。省略時は有限候補として未確定のまま残す。
    pub version: Option<String>,
    /// 作成順の相対順位。小さいほど古い。未知順を同じ値で代用せず、入力エラーにする。
    pub created_order: i64,
    /// 供給した member 全体の由来を表す明示前提。branch や key から導かず、既定値も作らない。
    pub untrusted: bool,
    pub members: Vec<CacheInventoryMember>,
}

/// `hashFiles()` と `runner.os` を含む Cache key の評価点指定。解決の根拠は変換器側の構造判定が本体で、
/// 入力は「完全性の明示前提」「供給内容との突合」「value の再構築値確認」にだけ使う（IMP-1・D2）。
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CacheKeyAssumption {
    /// map.json と診断で参照する一意な表示 id。SMV の記号には使わない。
    pub id: String,
    /// `workflows` 配列の添字。同名 job が別 workflow にある場合の解決を混ぜないため必須。
    pub run: usize,
    #[serde(skip_serializing_if = "Option::is_none")]
    /// run 番号と突合する workflow 参照（id または name）。省略時は run 番号だけで特定する。
    pub workflow: Option<String>,
    /// 展開後 job ID の完全一致。matrix 展開後は展開後 ID を要求する。
    pub job: String,
    pub step: usize,
    /// `"key"` または `"restore-keys[<n>]"`（YAML の restore-keys 列の 0 始まり index）。
    pub input: String,
    /// `"model"`（模型内の追跡集合で閉じる）または `"premise"`（この評価点に限定した外部前提）。
    pub match_set: String,
    /// 必須。`value` だけの信任入力は受け付けないため、`hash_files` なしの供給は検査で拒否する。
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    pub hash_files: Vec<CacheKeyCall>,
    #[serde(skip_serializing_if = "Option::is_none")]
    /// 供給する場合のみ、テンプレート全体を再構築した値との完全一致を確認する。部分一致は不可。
    pub value: Option<String>,
}

/// key 1本に含まれる `hashFiles()` 呼び1つ分の宣言。pattern は YAML に書いた順・そのまま。
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CacheKeyCall {
    pub patterns: Vec<String>,
    #[serde(default, skip_serializing_if = "Vec::is_empty")]
    /// 宣言した一致 file 列。模型の一致集合と内容の突合にだけ使い、供給だけで file を作らない。
    pub files: Vec<CacheKeyFile>,
}

/// 一致 file 1件。`content` と `digest` は排他指定（両方指定は入力エラー）。
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct CacheKeyFile {
    /// workspace 相対の path。模型の workspace path へ変換できない指定は拒否する。
    pub path: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub content: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    /// 64桁hex。模型の内容から計算した SHA-256 と一致する必要がある。
    pub digest: Option<String>,
}

#[derive(Debug, Clone, Default, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RunRestriction {
    /// 異なる実行を識別する十進表記．入力順のrun名やattempt番号と区別する．
    #[serde(skip_serializing_if = "Option::is_none")]
    pub github_run_id: Option<String>,
    /// このrunを起動元とする workflow_run.head_repository.full_name の観測値．
    #[serde(skip_serializing_if = "Option::is_none")]
    pub github_head_repository: Option<String>,
    /// このrunのhead_sha．PRのマージ時の github.sha とは別の値．
    #[serde(skip_serializing_if = "Option::is_none")]
    pub github_head_sha: Option<String>,
    /// 入力順のrun IDまたは一意なworkflow名．指定先の曖昧さは入力エラーにする．
    pub run: String,
    /// 指定すれば宣言eventの候補をこの値へ制約する．
    pub event: Option<String>,
    /// eventに整合するactivity候補を制約する．
    pub activity: Option<String>,
    /// PR headがforkかどうか．non-PRとtrueの組合せは許可しない．
    pub fork: Option<bool>,
    /// PRのbase，またはモデル内でのrunのbranch条件．
    pub base_branch: Option<String>,
    /// PR headとworkflow_runの上流branch照合に使う条件．
    pub head_branch: Option<String>,
    /// repositoryの共有default branchを制約する．
    pub default_branch: Option<String>,
    /// 後続workflowの定義がdefault branch上に存在するかを制約する．
    pub workflow_present: Option<bool>,
    /// runs-onから確定するOSと矛盾しないことを検査する．
    pub runner_os: Option<String>,
}

impl ModelInput {
    pub fn diagnostic(&mut self, code: &str, source: &str, message: &str) {
        // 同じ警告が多数の候補から出ても，内容と位置が同じなら1件にまとめる．
        if !self
            .diagnostics
            .iter()
            .any(|d| d.code == code && d.source == source && d.message == message)
        {
            self.diagnostics.push(Diagnostic {
                code: code.into(),
                source: source.into(),
                message: message.into(),
            });
        }
    }
}

/// 研究用の有限入力内容．checkout後のfile在庫・内容を明示条件で制約する．
#[derive(Debug, Clone, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct FileRestriction {
    pub run: String,
    pub path: String,
    pub contents: Vec<String>,
}

impl Job {
    /// steps contextのidはjob内で明示し，一意に特定できるものだけを使う．
    /// 匿名stepに付けた表示名が同じでも，参照候補には加えない．
    pub(crate) fn named_step(&self, id: &str, before: Option<usize>) -> Option<usize> {
        let mut sites = self
            .steps
            .iter()
            .enumerate()
            .filter(|(_, step)| step.explicit_id && step.id.eq_ignore_ascii_case(id));
        let (n, _) = sites.next()?;
        (sites.next().is_none() && before.is_none_or(|s| n < s)).then_some(n)
    }
}
