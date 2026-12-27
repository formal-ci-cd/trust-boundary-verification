//! IRを有限状態のSMVへ変換する．実行条件・scheduler・file・共有物を同じモデルへ接続する．
//! Python版の呼出しや到達性の事前計算は行わず，未対応範囲をmanifestへ記録する．
//! 入力はModelInputと部分条件，出力はSMV文字列とmanifestであり，検証プロセスは起動しない．
//! 条件・状態の宣言→guard付き更新→SMV出力の順に進み，反例解釈用の対応表も残す．
mod boundary;
mod cache_key;
mod cache_kind;
mod delivery;
mod generations;
mod job_result;
pub use generations::{ArtifactBranch, ArtifactQueries};
mod inventory;
mod lineage;
pub use lineage::Lineage;
mod metadata;
pub use metadata::CheckoutInput;
mod opaque;
pub use opaque::{OpaqueRead, OpaqueReadStudy};
mod receipt_windows;
mod received;
pub use received::{L2Target, ReceivedRead, ReceivedReads};
mod overwrite;
mod parallel;
mod priority;
mod programs;
mod run_pair;
pub use run_pair::{BoundArtifactRoute, RunPair, RunPlacement};
mod saturation;
mod snapshots;
mod symbolic;
mod upload;
use crate::{
    artifact_name, artifact_path, cache,
    expression::{self, Expr},
    filters,
    ir::*,
    shell,
    smv::{TransitionSystem, and, atom, not, or},
};
use serde::Serialize;
use std::collections::{BTreeMap, BTreeSet};
pub use upload::UploadPresence;

const PR_DRAFT: &str = "github.event.pull_request.draft";
/// merge サブAction の合成 object が `SharedObject::path` へ置く目印。公式は合成物を
/// `mkdtemp('merge-artifact')` の一時 dir で作り workspace の file は経由しないので
/// （`src/merge/merge-artifacts.ts` L21・L89-95）、実在 path の前缀にならない定数にする。
/// 合成 object は member 在庫を候補から導くため、この値で file を検索する経路を通さない。
pub(super) const MERGE_TMP_MARKER: &str = "__upload_artifact_merge_tmp__";
/// version を省略した初期在庫が取り得る、consumer が採用しない同値類のreserved label。
/// 在庫の version 未明示は「consumer と一致するとは限らない」ことを模型で保つ必要があるため、
/// 宣言 cache 操作の `version{n}` とは別に、不一致側を表す値を1つ finite domain へ置く。
const VERSION_UNMATCHED: &str = "version_unmatched";

#[derive(Debug, Clone, Serialize)]
pub struct ExternalCondition {
    // 条件名はevent/forkなどの意味上の名前であり，SMV上の記号とは分けて保持する．
    pub name: String,
    pub symbol: String,
    // 実行前に選び得る値の有限集合．complete=falseなら実環境全体を網羅した集合ではない．
    pub domain: Vec<String>,
    // repository共有の条件か，run固有の条件かを復号時に区別する．
    pub owner: String,
    pub complete: bool,
}
#[derive(Debug, Clone, Serialize)]
pub struct SharedObject {
    pub id: String,
    /// 保存元jobの添字。nameが同じでも別runのobjectを混ぜない。
    /// 実行開始時点の remote 在庫（`initial`）は現行workflowの作成者を持たないので None とし、
    /// job 0 などの架空の作成者を与えない。
    #[serde(skip_serializing_if = "Option::is_none")]
    pub job: Option<usize>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub step: Option<usize>,
    pub name: String,
    /// 検索 root．単一 file 指定ではその file，単一 directory では directory，
    /// 複数 path・glob では include だけから決めた共通祖先である（除外は root を変えない）．
    pub path: String,
    /// 選択に使う pattern 列．指定順を保ち，先頭 `!` は除外を表す．Cache は単一 path を1件として保持する．
    pub patterns: Vec<String>,
    /// `getCacheVersion` の入力列（**filesystem 解決前**の `getInputAsArray` 結果，dist L43408-43422）。
    /// [`Self::patterns`] は解決後の保存対象なので、`./dist` と `dist` のように保存対象が同じでも
    /// ここでは別の列になり、version も別になる（CPS-2）。宣言 Cache だけが入り、初期 remote Cache
    /// 在庫・飽和代表は保存時の列を未把握なので空（＝比較しない）。map.json は変えない。
    #[serde(skip_serializing)]
    pub cache_version_paths: Vec<String>,
    pub cache: bool,
    // 明示versionの同値性ラベル．Noneでは有限同値類を探索する．
    pub version: Option<String>,
    // combined Cacheの保存を通常step終了と分離し，post hookで実行するかを示す．
    pub post: bool,
    pub include_hidden_files: bool,
    // --saturation で登録した restore 点飽和代表 object。
    // false（宣言 object と OFF 時全 object）のときは field を出力せず、map.json を現状とバイト同一に保つ。
    #[serde(skip_serializing_if = "is_false")]
    pub saturation_rep: bool,
    // scenario 入力で供給した初期 remote Cache 在庫。保存配線・post hook・保存順の消費を行わない。
    #[serde(skip_serializing_if = "is_false")]
    pub initial: bool,
    // 入力が与えた display id。SMV 記号には使わず、対応表だけに残す。
    #[serde(skip_serializing_if = "Option::is_none")]
    pub inventory_id: Option<String>,
    /// `actions/upload-artifact/merge` が作る合成 object の公式入力。宣言 object では None なので
    /// 既存 map.json の字节は変えない。
    #[serde(skip_serializing_if = "Option::is_none")]
    pub merge: Option<MergeSpec>,
}
/// merge サブAction の公式入力（`merge/action.yml` と `src/merge/constants.ts` のキー）。
#[derive(Debug, Clone, Serialize)]
pub struct MergeSpec {
    pub pattern: String,
    pub separate_directories: bool,
    pub delete_merged: bool,
    pub include_hidden_files: bool,
}
/// `actions/upload-artifact/merge` が合成物をそのまま再保存できるかを塞ぐ理由。
///
/// 公式は候補を一時 dir へ展開し、その中身を一度だけ `uploadArtifact` へ渡す
/// （`src/merge/merge-artifacts.ts` L38-75）。`options` は retentionDays と compression-level だけを
/// 立てる（L56-63）ので、`overwrite` は merge からは立てられない（`merge/action.yml` L4-43 に入力自体が
/// 無い）。公式の upload-artifact は `overwrite: false` 既定で「同名 Artifact が既にあれば失敗する」と
/// 宣言している（`README.md` L100-104）ので、同一 run の同名既存 Artifact への再保存は失敗経路に乗り、
/// 削除（merge-artifacts.ts L81-87）は再保存の成功後にしか届かない。throw は `merge/index.ts` L4-6 の
/// setFailed で step 失敗になる。なお @actions/artifact 6.3.1 の `uploadArtifact` は同名をクライアント側で
/// 退避せず `CreateArtifact` を呼ぶだけ（`originals-2026-12-04-round4/artifact631/ul.js` L53-69）で、
/// バックエンドが同名を ok:false にする箇所そのものは原本で取れていない。よって「同名既存は失敗する」は
/// 公式の宣言側の根拠であることを診断と期待表に書く。
#[derive(Debug, Clone)]
enum MergeBlocker {
    /// dir と file が逆になる祖先・子孫の名前が同時に現れる（`a` と `a/b.txt`）。同じ名前を
    /// directory と file で同時に置くことはできないので、そのままでは再保存できない。
    Collision(String),
    /// 展開後の file が 0 件と確定する。公式は `uploadArtifact` 内で FilesNotFoundError
    /// （`originals-2026-12-04-round4/artifact631/ul.js` L42-48 の
    /// `getUploadZipSpecification(...).length === 0`）。
    NoFiles,
    /// 候補の中身を列挙できず、衝突も file 件数も決められない。成否は unknown のまま残す。
    Unverifiable(String),
    /// 同じ regular file 名が2つの候補から同じ宛先へ届く（`part-x/a` と `part-y/a`）。
    /// 公式は `Extract._processEntry`（`dist/merge/index.js` L68899-68941）で既存 regular file へ
    /// `fs.createWriteStream(destPath)` を開くので、これは上書きであり、dir と file が逆になる
    /// 名前とは違い必ず失敗する条件にはならない。勝者と内容は並列完了順で決まるため case 順では
    /// 決められず、成否は unknown のまま残す（必須失敗にもしない）。
    Overwrite(String),
}

impl MergeBlocker {
    /// 診断 code。衝突・0件・列挙不能・同名上書きを分ける（未対応を衝突として数えない）。
    fn code(&self) -> &'static str {
        match self {
            Self::Collision(_) => "artifact-collection-merge-collision",
            Self::NoFiles => "artifact-collection-merge-no-files",
            Self::Unverifiable(_) => "artifact-collection-merge-unverifiable",
            Self::Overwrite(_) => "artifact-collection-merge-overwrite-unknown",
        }
    }

    /// 診断本文。
    fn message(&self) -> String {
        match self {
            Self::Collision(reason) | Self::Unverifiable(reason) | Self::Overwrite(reason) => {
                reason.clone()
            }
            Self::NoFiles => {
                "候補から展開される file が 0 件と確定する。公式は listArtifacts の候補 \
                               0 件（merge-artifacts.ts L34-36）とは別に、uploadArtifact 内で \
                               getUploadZipSpecification(...).length === 0 を FilesNotFoundError にする \
                               （artifact631/ul.js L42-48）ため step 失敗になる"
                    .to_owned()
            }
        }
    }

    /// 同じ候補組に複数当てはまるとき、より強い理由を1件として残すための順位。
    /// 成否を決める FALSE（Collision・NoFiles）が Unknown 系より強い。
    fn rank(&self) -> u8 {
        match self {
            Self::Collision(_) => 4,
            Self::NoFiles => 3,
            Self::Unverifiable(_) => 2,
            Self::Overwrite(_) => 1,
        }
    }
}

/// 合成の障害を1件に絞る。後から現れたより強い理由で上書きするので、候補の登録順で
/// 診断 code が変わらない（同じ入力に対し決定的）。
fn raise_blocker(target: &mut Option<MergeBlocker>, next: MergeBlocker) {
    if target
        .as_ref()
        .is_none_or(|current| next.rank() > current.rank())
    {
        *target = Some(next);
    }
}

/// download の `merge-multiple: true` で候補を `path` 直下へ重ねたときの重なり方。
/// 効果（配置）を出すか成否を決めるかは MergeBlocker 側と方針を揃え、診断 code を分ける。
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum DownloadMergeBlocker {
    /// dir と file が逆になる祖先・子孫。
    DirectoryToFile,
    /// 同じ regular file 名が2候補から届く（公式は上書きし、勝者は並列完了順）。
    SameNameOverwrite,
    /// 候補の内容が未知 region 由来で、重ならないことを証明できない。
    UnknownContents,
}

impl DownloadMergeBlocker {
    /// 診断 code。同名上書きと dir/file 反転と列挙不能を分ける。
    fn code(&self) -> &'static str {
        match self {
            Self::DirectoryToFile => "artifact-collection-merge-collision",
            Self::SameNameOverwrite => "artifact-collection-merge-overwrite-unknown",
            Self::UnknownContents => "artifact-collection-merge-unverifiable",
        }
    }

    /// 診断本文の理由部分。
    fn reason(&self, relative: &str, first: &str, second: &str) -> String {
        match self {
            Self::DirectoryToFile => format!(
                "既知の member {relative} が同じ宛先、または dir と file が逆になる祖先・子孫として重なる"
            ),
            Self::SameNameOverwrite => format!(
                "既知の member {relative} が候補 {first} と {second} で同じ regular file 名に重なる。\
                 公式は unzip-stream の Extract._processEntry（dist/merge/index.js L68899-68941）で\
                 既存 regular file へ fs.createWriteStream を開くのでこれは上書きであり、\
                 dir と file が逆になる名前とは違い必ず失敗する条件にはならない。\
                 勝者と内容は並列完了順で決まるため SMV の case 順（候補の登録順）を勝者にしない"
            ),
            Self::UnknownContents => format!(
                "{first} の内容は未知 region 由来の member を含むため、{second} と同じ宛先に重ならないことを証明できない"
            ),
        }
    }
}

/// `prepare_merge_members` が決めた合成 object の中身。SMV 記号名を持つので map には出さない。
#[derive(Debug, Clone)]
struct MergePlan {
    /// 候補 object の id（宣言順）。
    candidates: Vec<String>,
    /// 候補のうち同じ artifact 名を2件以上含む名前（`latest: true` でどれが残るか決まらない）。
    ambiguous_names: Vec<String>,
    /// 合成 member と、その由来となる候補 member の記号。
    members: Vec<MergeMember>,
    /// 合成物をそのまま再保存できない理由。
    blocker: Option<MergeBlocker>,
    /// 「合成物をそのまま再保存できる」条件式。step 成否と object・member・artifact-id・削除の
    /// 効果へ同じ式を渡す。列挙不能は両値を取り得る自由入力で、成否を決めない。
    reusability: String,
}
/// 合成 object の member 1件が、どの候補 member を書き写すかを結ぶ対応。
#[derive(Debug, Clone)]
struct MergeMember {
    /// 合成 member の presence 記号（`{object}_member_{相対パス}_present`）。
    presence: String,
    /// 合成 member の由来記号（`MemberSnapshot::origin`。presence 名から規則で作れるとは限らない
    /// ので対応表として持つ）。
    origin: String,
    /// 由来となる候補 object の id。
    source_object: String,
    /// 由来となる候補 member の presence 記号（内容・digest snapshot もこの名前付き）。
    source_presence: String,
    /// 由来となる候補 member の由来記号。
    source_origin: String,
}
fn is_false(value: &bool) -> bool {
    !*value
}
/// 2つの member 名が一時展開先でどう重なるか。同じ regular file 名は上書き、dir と file が
/// 逆になる祖先・子孫は同時に置けない。`a` と `ab/b.txt` は重ならない（成分単位で比べる）。
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
enum MemberOverlap {
    /// 同じ名前。両方 regular file なので公式は上書きする（勝者は並列完了順）。
    SameName,
    /// 一方が他方の祖先で、dir と file が逆になる。同時に置けない。
    DirectoryToFile,
}

/// `artifact_path::is_within` は `/` を成分境界に取る（`a` と `ab/b.txt` は別物）ため、相対
/// member 名でも祖先判定に使える。同名は上の等値で先にさばく（is_within は自分自身に true）。
fn member_overlap(left: &str, right: &str) -> Option<MemberOverlap> {
    if left == right {
        return Some(MemberOverlap::SameName);
    }
    if artifact_path::is_within(left, right) || artifact_path::is_within(right, left) {
        return Some(MemberOverlap::DirectoryToFile);
    }
    None
}

#[derive(Debug, Clone, Serialize)]
pub struct MemberSnapshot {
    pub object: String,
    pub relative_path: String,
    pub presence: String,
    pub origin: String,
    pub source_file: Option<String>,
    // 未知でも具体名のある子は同じ (job, path) の状態を共有する．
    // 初期在庫と Cache の領域全体（空の相対名）は別扱い．
    #[serde(skip)]
    pub ws_file: Option<String>,
    // 初期 remote Cache 在庫から登録した member。宣言 object の保存 snapshot とは初期化規則が違う。
    #[serde(skip_serializing_if = "is_false")]
    pub initial: bool,
    // 初期在庫 member が初期状態で 1 度だけ選ぶ内容候補。
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub contents: Vec<String>,
}
/// 同じ取得箇所で，同一保存物を同じ配置先へ復元する分岐は合流させる．
#[derive(Debug, Clone, Ord, PartialOrd, Eq, PartialEq, Serialize)]
pub struct ObjectReceiptKey {
    pub job: usize,
    pub step: usize,
    pub object: String,
    pub destination: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct ObjectReceipt {
    #[serde(flatten)]
    pub key: ObjectReceiptKey,
    pub received: String,
    pub untrusted: String,
}

/// 名前を持つメンバーの展開先を識別する．
#[derive(Debug, Clone, Ord, PartialOrd, Eq, PartialEq, Serialize)]
pub struct ReceiptKey {
    pub job: usize,
    pub step: usize,
    pub object: String,
    pub relative_path: String,
    /// 空の相対名をファイルとして追跡．仮説に依存する場合は条件を必ず併記する．
    #[serde(skip_serializing_if = "is_false")]
    pub root_file: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub cache_kind_condition: Option<String>,
    pub destination: String,
}

#[derive(Debug, Clone, Serialize)]
pub struct MemberReceipt {
    #[serde(flatten)]
    pub key: ReceiptKey,
    pub received: String,
    pub untrusted: String,
    pub scoped_write: BTreeMap<String, String>,
}

#[derive(Debug, Clone, Serialize)]
pub struct UseSite {
    pub symbol: String,
    pub property: String,
    pub job: usize,
    pub step: usize,
    pub source: String,
    pub kind: String,
    pub file: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub direct_artifact: Option<ArtifactObservation>,
    /// 利用と同じjobの指定権限の積．権限は同じ実行中に変化しない．
    #[serde(skip_serializing_if = "BTreeMap::is_empty")]
    pub scoped_write: BTreeMap<String, String>,
    pub privilege_guard: String,
    pub privileged_symbol: String,
    pub privileged_property: String,
    /// 読取り命令の内容観測（`--trace-uses` かつ内容追跡が有効な `cat` だけ）。
    /// 「読んだ」flag と「その時点で読んだ値」を同じ添字で対応させ、未信頼/sharedを要求しない。
    /// 未設定の観測では map に出さない（既存形式の null 項目を増やさない）。
    #[serde(skip_serializing_if = "Option::is_none")]
    pub content_flag: Option<String>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub content_value: Option<String>,
}

/// 読取りsiteに添える内容観測。`guard` は到達・io成功・file存在だけを含み、危険利用のguardとは別に作る。
pub(crate) struct ContentUse {
    pub guard: String,
    pub content: String,
}

/// 固定名・上流run指定の取得1箇所．静的な候補と実行時の選択は区別する．
#[derive(Serialize)]
pub struct UpstreamDownload {
    pub job: usize,
    pub step: usize,
    pub name: String,
    pub destination: String,
    pub authenticated: bool,
    pub actions_read: String,
    pub modeled_read: String,
    pub candidates: BTreeMap<String, Option<String>>,
    pub later_reads: Vec<String>,
}

#[derive(Serialize)]
pub struct Manifest {
    #[serde(skip_serializing_if = "is_false")]
    pub require_successful_ancestors: bool,
    #[serde(skip_serializing_if = "is_false")]
    pub split_artifact_overwrite: bool,
    #[serde(skip_serializing_if = "is_false")]
    pub assume_overwrite_delete: bool,
    #[serde(skip_serializing_if = "is_false")]
    pub match_cache_demands: bool,
    #[serde(skip_serializing_if = "is_false")]
    pub group_opaque_edges: bool,
    /// 対象のobjectと，保存元を通常ファイルと仮定する条件の対応．未指定時の表は変えない．
    #[serde(skip_serializing_if = "Option::is_none")]
    pub upload_kind_conditions: Option<BTreeMap<String, String>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub cache_kind_conditions: Option<BTreeMap<String, String>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub opaque_reads: Option<OpaqueReadStudy>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub cache_residual_windows: Option<Vec<receipt_windows::Site>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub receipt_windows: Option<Vec<receipt_windows::Site>>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub received_reads: Option<ReceivedReads>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub l2_target: Option<L2Target>,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub upload_presence: Vec<UploadPresence>,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub upload_file_roots: Vec<UploadFileRoot>,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub checkout_inputs: Vec<CheckoutInput>,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub upstream_downloads: Vec<UpstreamDownload>,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub artifact_assumptions: Vec<ArtifactAssumption>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub repository_visibility: Option<String>,
    /// 条件付きsetup Cacheの再現用に，原本hashと外部指定値を対応表にも残す．
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub setup_cache_bindings: Vec<crate::setup_cache::Binding>,
    pub members: Vec<MemberSnapshot>,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub member_receipts: Vec<MemberReceipt>,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub object_receipts: Vec<ObjectReceipt>,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub run_pair: Option<RunPair>,
    /// 明示した禁止規則のSMVと対応表を一組として照合する．
    #[serde(skip_serializing_if = "Option::is_none")]
    pub denied_route_binding: Option<String>,
    #[serde(skip_serializing_if = "is_false")]
    pub require_artifact_selection: bool,
    #[serde(skip_serializing_if = "is_false")]
    pub disable_cancel_input: bool,
    #[serde(skip_serializing_if = "Option::is_none")]
    pub lineage: Option<Lineage>,
    #[serde(skip_serializing_if = "Vec::is_empty")]
    pub use_sites: Vec<UseSite>,
    pub schema_version: u32,
    pub analysis_mode: String,
    pub primary_property: String,
    pub ir: ModelInput,
    pub external_conditions: Vec<ExternalCondition>,
    pub objects: Vec<SharedObject>,
    pub variables: BTreeMap<String, crate::smv::Variable>,
    pub properties: BTreeMap<String, String>,
    pub coverage: Vec<String>,
    pub verdict: String,
    pub cache_policy: String,
}
pub struct Compiled {
    pub smv: String,
    pub manifest: Manifest,
    pub transitions: Option<TransitionExport>,
}
#[derive(Serialize)]
pub struct TransitionExport {
    pub job_sources: Vec<String>,
    pub defines: BTreeMap<String, String>,
    pub initial: Vec<String>,
    pub constraints: Vec<String>,
    /// nextのcaseと同じ順序を保持する．後の規則を先に適用してはいけない．
    pub updates: BTreeMap<String, Vec<(String, String)>>,
}
#[derive(Debug, Clone, Serialize)]
pub struct ArtifactObservation {
    pub privileged_symbol: String,
    /// 0 は初期状態・別の更新．1 以上は member の presence 記号に対応する．
    pub tag: String,
    pub members: BTreeMap<usize, String>,
}

struct Compiler {
    names: symbolic::Names,
    opaque_inputs: Vec<opaque::Pending>,
    edge_classes: BTreeMap<String, String>,
    pending_cache_residuals: Vec<(String, String)>,
    explicit_inputs: BTreeMap<usize, (String, String)>,
    upload_presence: Vec<UploadPresence>,
    upload_defines: BTreeMap<String, String>,
    input: ModelInput,
    restrictions: Restrictions,
    ts: TransitionSystem,
    conditions: Vec<ExternalCondition>,
    objects: Vec<SharedObject>,
    members: Vec<MemberSnapshot>,
    upload_kind_conditions: BTreeMap<String, String>,
    cache_file_roots: BTreeSet<String>,
    /// 静的な mkdir が作る，Cache 保存で観測可能なディレクトリ。通常ファイルと分離。
    cache_directories: BTreeMap<(usize, String), String>,
    /// 通常ファイルが検索起点の親にある場合の ENOTDIR．保存直前の存在式を使う．
    selector_errors: BTreeMap<String, String>,
    cache_kind_conditions: BTreeMap<String, String>,
    member_receipts: BTreeMap<ReceiptKey, MemberReceipt>,
    pair_updates: BTreeMap<ReceiptKey, Vec<usize>>,
    object_events: BTreeMap<ObjectReceiptKey, Vec<usize>>,
    lineage_inputs: lineage::Inputs,
    use_sites: Vec<UseSite>,
    artifact_writes: BTreeMap<String, BTreeMap<usize, String>>,
    // ファイル名と更新順ごとに，Shell内で実際に変更命令へ到達する条件を記録する．
    shell_writes: BTreeMap<String, BTreeMap<usize, Vec<String>>>,
    // 辞書のキーをjob添字とpathの組にし，同じjobの繰返し参照を同じ状態変数へ結び付ける．
    files: BTreeMap<(usize, String), String>,
    // 列挙外の子の有無．同一 job・同一の選択規則では再保存しても同じ状態を読む．
    residuals: BTreeMap<(usize, Vec<String>, bool), String>,
    // 除外される入力の代表例．保存物には決して混入させない．
    filtered_inputs: BTreeMap<(usize, String), String>,
    // Cache の複数指定等で未列挙のファイルが一致する可能性．workspace内外を分けて保持．
    cache_residuals: BTreeMap<(usize, Vec<String>, bool), String>,
    up: Vec<Option<usize>>,
    up_candidates: Vec<Vec<usize>>,
    /// envやsteps contextを解決する際に，現在処理中のstepを示す．job ifではNoneとする．
    evaluating_step: Option<usize>,
    /// `--setup-restore-failure` を立てた setup Cache step の失敗事変。
    /// (変数名, 公式の帰属) で、`cache_operation` だけが読む。他の step では None。
    setup_restore: Option<(String, SetupRestoreError)>,
    /// 現 step の Cache 操作が持つ post 保存 API 失敗の公式帰属（操作ループで設定）。
    setup_post_save: Option<SetupSaveError>,
    /// 現 step の Cache API 以外の post 例外（IVAR 名, 公式帰属）。操作ループで設定。
    setup_post_other: Option<(String, String, SetupPostOtherError)>,
    /// object id → Cache API 以外の post 例外（IVAR 名, 公式帰属）。post hook の guard・
    /// had_failure 配線は object（＝操作）単位で必要なため、`cache_operation` で登録する。
    /// (IVAR名, latch名, 帰属)。IVAR 名も保持する（latch だけでは同一 tick の試行を
    /// 止められないため、attempt 側から IVAR を直接除外する）。
    post_other_by_object: BTreeMap<String, (String, String, SetupPostOtherError)>,
    /// `--setup-post-save-failure` で有効になった post 保存 API 失敗事象（公式帰属）。
    /// object id 単位で持ち、post hook の保存 guard・attempt/failed latch・had_failure 配線に使う。
    post_save_failures: std::collections::BTreeMap<String, SetupSaveError>,
    scalars: BTreeSet<String>,
    slots: BTreeMap<(usize, usize, String), String>,
    dynamic_env: BTreeMap<(usize, String), String>,
    serial: usize,
    track_contents: bool,
    track_digests: bool,
    file_length_checks: BTreeMap<(String, bool), Vec<programs::FileLengthCheck>>,
    content_changes: BTreeMap<String, Vec<String>>,
    /// 初期 remote Cache 在庫 object の scope 式（object id → DEFINE 名）。
    /// 宣言 object は所属 run の scope を直接使うので、ここには初期在庫だけが入る。
    initial_scopes: BTreeMap<String, String>,
    /// `actions/upload-artifact/merge` の合成 object が使う候補・member 由来・配置可否
    /// （object id → 計画）。`prepare_merge_members` が埋め、効果側はここで決まった物だけ配線する。
    merge_plans: BTreeMap<String, MergePlan>,
    /// 検査済みの初期 remote Cache 在庫（入力順）。空ならこの module 一式は何もしない。
    inventory: Vec<inventory::ResolvedInventory>,
    /// Cache version 同値性の有限 domain 宣言。初期在庫の version 記号も同じ集合を使う。
    version_domain: String,
    /// 評価点（job添字・step・input slot）ごとの key 解決状態。slot 0 は key、n+1 は restore-keys[n]。
    key_states: BTreeMap<(usize, usize, usize), cache_key::KeyState>,
    /// `artifact-ids` の参照が指す (job, upload step)。参照された upload だけが「artifact-id 出力が
    /// 設定されたか」を覚える sticky 変数を持つ（参照しない model を無駄に大きくしないため）。
    ids_referenced_uploads: std::collections::BTreeSet<(usize, usize)>,
}
fn b(value: bool) -> String {
    if value { "TRUE" } else { "FALSE" }.into()
}
fn path_case(j: usize, s: usize, n: usize) -> String {
    format!("path_case_j{j}_s{s}_{n}")
}

fn selector_guard(mut choices: Vec<String>) -> String {
    if choices.len() == 1 {
        choices.pop().unwrap()
    } else {
        or(choices)
    }
}
fn pc(j: usize) -> String {
    format!("pc_j{j}")
}
fn finished(j: usize) -> String {
    format!("{} in {{done, failed, skipped, cancelled}}", pc(j))
}
/// `artifact-ids` の token が指す (job, step) を解く。steps context のキーは YAML で明示した id
/// だけなので内部採番 `index0` は対象にせず、解けた場合も先行 step の Upload でなければ使わない
/// （parser の解決規則と同じ。ズレると候補が黙って消える）。照合は runner の索引と同じく
/// 大小文字を区別しない。大小だけ違う id は parser が呼出しを未対応にするのでここは通り得ない。
fn ids_upload_owners(input: &ModelInput, j: usize, s: usize, steps: &[String]) -> Vec<usize> {
    let mut owners: Vec<usize> = steps
        .iter()
        .filter_map(|id| {
            input.jobs[j].steps[..s]
                .iter()
                .position(|step| step.explicit_id && step.id.eq_ignore_ascii_case(id))
        })
        .filter(|owner| {
            // merge サブAction も `artifact-id` 出力を持つ（src/shared/upload-artifact.ts が共通）。
            input.jobs[j].steps[*owner].operations.iter().any(|op| {
                matches!(
                    op,
                    Operation::Upload { .. } | Operation::MergeArtifacts { .. }
                )
            })
        })
        .collect();
    // 参照の記述順と重複回数は公式の取得結果を決めない（一覧側を1回しか通らない）ので、
    // guard の語順にも出さない。
    owners.sort_unstable();
    owners.dedup();
    owners
}
/// 全 job を走査して `artifact-ids` から参照される upload step を集める。
fn ids_reference_scan(input: &ModelInput) -> std::collections::BTreeSet<(usize, usize)> {
    let mut referenced = std::collections::BTreeSet::new();
    for (j, job) in input.jobs.iter().enumerate() {
        for (s, step) in job.steps.iter().enumerate() {
            for op in &step.operations {
                let Operation::Download {
                    collection:
                        Some(ArtifactCollection::Ids {
                            steps,
                            single_token: _,
                            fallback_pattern: _,
                        }),
                    ..
                } = op
                else {
                    continue;
                };
                referenced.extend(
                    ids_upload_owners(input, j, s, steps)
                        .into_iter()
                        .map(|owner| (j, owner)),
                );
            }
        }
    }
    referenced
}

pub fn compile(input: ModelInput, restrictions: Restrictions) -> Result<Compiled, String> {
    compile_with_job_limit(input, restrictions, Some(crate::ir::DEFAULT_JOB_LIMIT))
}

pub fn compile_with_job_limit(
    input: ModelInput,
    restrictions: Restrictions,
    job_limit: Option<usize>,
) -> Result<Compiled, String> {
    compile_internal(input, restrictions, job_limit, false)
}

pub fn compile_with_transitions(
    input: ModelInput,
    restrictions: Restrictions,
    job_limit: Option<usize>,
) -> Result<Compiled, String> {
    compile_internal(input, restrictions, job_limit, true)
}

fn compile_internal(
    input: ModelInput,
    mut restrictions: Restrictions,
    job_limit: Option<usize>,
    export: bool,
) -> Result<Compiled, String> {
    restrictions.classify_receipts |= restrictions.exact_receipt_outcomes;
    parallel::validate(&input, &restrictions)?;
    if restrictions.compare_initial_outcomes
        && restrictions.trace_pr_placement != Some(PrPlacement::Outcomes)
        && !(restrictions.trace_pr_placement == Some(PrPlacement::Boundary)
            && restrictions.classify_receipts)
    {
        return Err("compare_initial_outcomes には trace-pr-placement outcomes または boundary と classify_receipts が必要です".into());
    }
    if restrictions.classify_receipts
        && restrictions.trace_pr_placement != Some(PrPlacement::Boundary)
    {
        return Err("classify_receipts には trace-pr-placement boundary が必要です".into());
    }
    if restrictions.classify_completions
        && !matches!(
            restrictions.trace_pr_placement,
            Some(PrPlacement::Outcomes | PrPlacement::Boundary)
        )
    {
        return Err(
            "classify_completions には trace-pr-placement outcomes または boundary が必要です"
                .into(),
        );
    }
    if restrictions.denied_artifact_route.is_some()
        && restrictions.trace_pr_placement != Some(PrPlacement::Outcomes)
    {
        return Err("denied_artifact_route には trace-pr-placement outcomes が必要です".into());
    }
    if restrictions.trace_pr_placement.is_some() && restrictions.trace_run_pair.is_none() {
        return Err("trace-pr-placementにはtrace-run-pairが必要です".into());
    }
    if let Some([from, to]) = restrictions.trace_run_pair {
        if from == to || from.max(to) >= input.workflows.len() {
            return Err("trace-run-pair: 入力内の異なる2つのrun番号が必要です".into());
        }
        if restrictions.l2_site.is_some() || restrictions.lineage_require_untrusted {
            return Err("trace-run-pair: 配置と利用・未信頼性の照会は別に指定してください".into());
        }
        if restrictions.trace_lineage.is_some() != restrictions.lineage_receipt.is_some() {
            return Err(
                "trace-run-pair: 個別指定にはtrace-lineageとlineage-receiptの両方が必要です".into(),
            );
        }
        if input.jobs.iter().any(|job| job.unresolved_call.is_some()) {
            return Err("trace-run-pair: 呼出し制御だけのモデルでは配置を検査できません".into());
        }
        restrictions.trace_object_receipts = true;
        if restrictions
            .trace_pr_placement
            .is_some_and(PrPlacement::observes_objects)
        {
            if restrictions.trace_lineage.is_some() {
                return Err("trace-pr-placement objects: 特定のメンバーを指定する場合は stages を使ってください".into());
            }
        } else {
            restrictions.trace_member_receipts = true;
            restrictions.track_received_paths = true;
        }
    }
    if restrictions.lineage_destination.is_some() && restrictions.lineage_receipt.is_none() {
        return Err("lineage-destinationにはlineage-receiptが必要です".into());
    }
    if restrictions.l2_site.is_some() {
        if restrictions.trace_lineage.is_none()
            || restrictions.lineage_receipt.is_none()
            || restrictions.trace_write_scopes.len() != 1
        {
            return Err(
                "l2-siteには trace-lineage，lineage-receipt，trace-write-scope 各1件が必要です"
                    .into(),
            );
        }
        if input.jobs.iter().any(|job| job.unresolved_call.is_some()) {
            return Err("l2-site: 呼出しの制御のみのモデルでは判定できません".into());
        }
        if let Some(target) = &restrictions.trace_lineage
            && !target.ends_with(":.")
            && !restrictions.observe_members.contains(target)
        {
            restrictions.observe_members.push(target.clone());
        }
        restrictions.lineage_require_untrusted = true;
        restrictions.track_received_paths = true;
    }
    restrictions.trace_receipt_windows |= restrictions.trace_cache_residuals;
    restrictions.trace_object_receipts |= restrictions.trace_receipt_windows;
    restrictions.trace_received_reads |= restrictions.trace_receipt_windows;
    restrictions.trace_received_reads |=
        restrictions.per_path_opaque_reads || restrictions.opaque_flow.is_some();
    if !restrictions.track_received_paths {
        return compile_pass(input, restrictions, job_limit, export, &[], None);
    }
    // 受信候補の展開先はパターン，選択方法，初期Cacheの配置等に依存する．
    // 同じ変換規則で列挙し，保存メンバーの決定後に追跡対象を広げる．
    restrictions.trace_received_reads = true;
    // 明示したrun対の個別観測名だけを，候補列挙と本変換の両方へ渡す．
    let observed_pair = restrictions.trace_lineage.clone().filter(|key| {
        restrictions.trace_run_pair.is_some() && restrictions.observe_members.contains(key)
    });
    let mut base = restrictions.clone();
    base.track_received_paths = false;
    // 候補列挙時はまだ宛先のファイル状態がない場合がある．受信地点の
    // 更新との照合は，宛先を追跡対象に加えた2回目で行う．
    base.lineage_receipt = None;
    base.lineage_destination = None;
    base.l2_site = None;
    base.trace_run_pair = None;
    base.trace_pr_placement = None;
    base.compare_initial_outcomes = false;
    base.classify_completions = false;
    base.classify_receipts = false;
    base.exact_receipt_outcomes = false;
    base.denied_artifact_route = None;
    let keys = |c: &Compiled| {
        c.manifest
            .member_receipts
            .iter()
            .map(|r| r.key.clone())
            .collect::<Vec<_>>()
    };
    let candidates = keys(&compile_pass(
        input.clone(),
        base,
        job_limit,
        false,
        &[],
        observed_pair.as_deref(),
    )?);
    let result = compile_pass(
        input,
        restrictions,
        job_limit,
        export,
        &candidates,
        observed_pair.as_deref(),
    )?;
    if keys(&result) != candidates {
        return Err("復元先の追加前後で受信候補が変わりました".into());
    }
    Ok(result)
}

fn compile_pass(
    mut input: ModelInput,
    mut restrictions: Restrictions,
    job_limit: Option<usize>,
    export: bool,
    destinations: &[ReceiptKey],
    observed_pair: Option<&str>,
) -> Result<Compiled, String> {
    if restrictions.assume_upload_present && restrictions.assume_upload_input {
        return Err("uploadの存在条件は入力又は除外後の一方だけを指定してください".into());
    }
    if restrictions.compact_cache_priority && restrictions.constrain_cache_priority {
        return Err("Cacheの最大時刻の方式は1つだけ指定してください".into());
    }
    restrictions.share_cache_guards |=
        restrictions.compact_cache_priority || restrictions.constrain_cache_priority;
    if restrictions.lineage_require_untrusted && restrictions.trace_lineage.is_none() {
        return Err("lineage-require-untrusted には trace-lineage の指定が必要です".into());
    }
    if restrictions.lineage_receipt.is_some() && restrictions.trace_lineage.is_none() {
        return Err("lineage-receipt には trace-lineage の指定が必要です".into());
    }
    if restrictions.group_opaque_edges && restrictions.opaque_flow != Some(OpaqueFlow::PerEdge) {
        return Err("group-opaque-edgesにはopaque-flow per-edgeを指定してください".into());
    }
    if !restrictions.observe_members.is_empty() {
        restrictions.trace_member_receipts = true;
        for key in &restrictions.observe_members {
            let Some((obj, rel)) = key.split_once(':') else {
                return Err("observe-member: object_N:relative/path が必要です".into());
            };
            if obj
                .strip_prefix("object_")
                .is_none_or(|v| v.parse::<usize>().is_err())
                || rel.len() > 1024
                || rel.split('/').any(|p| {
                    matches!(p, "" | "." | "..")
                        || p.contains(['\\', ':', '*', '?', '[', ']', '$', '\r', '\n', '\0'])
                })
            {
                return Err("observe-member: 具体的な相対member名が必要です".into());
            }
        }
    }
    if restrictions.branch_cache_kind {
        restrictions.trace_member_receipts = true;
        restrictions.trace_object_receipts = true;
    }
    if restrictions.branch_upload_kind {
        if !restrictions.artifact_assumptions.is_empty() {
            return Err(
                "branch-upload-kind と外部のartifact_assumptionsは同時指定できません".into(),
            );
        }
        restrictions.trace_member_receipts = true;
        restrictions.trace_object_receipts = true;
    }
    if restrictions.trace_lineage.is_some() || restrictions.trace_received_reads {
        restrictions.trace_uses = true;
        restrictions.trace_member_receipts = true;
    }
    if restrictions.assume_pr_merge_checkout {
        let sources: Vec<_> = input
            .jobs
            .iter()
            .flat_map(|j| &j.steps)
            .filter(|s| s.pr_merge_checkout)
            .map(|s| s.source.clone())
            .collect();
        if sources.is_empty() {
            return Err("assume_pr_merge_checkout: 対応するmerge checkoutがありません".into());
        }
        for source in sources {
            input.diagnostic("pr-merge-assumption", &source, "fork PRのmerge checkout成功後に同じjobの生成過程への影響を仮定．個別ファイルの実内容は不明");
        }
    }
    match restrictions.repository_visibility.as_deref() {
        Some("public") => {
            if restrictions.send_write_tokens == Some(true) {
                return Err(
                    "public repositoryではfork PRへwrite tokenを提供する設定を利用できません"
                        .into(),
                );
            }
            restrictions.send_write_tokens = Some(false);
        }
        Some("private" | "internal") | None => {}
        Some(_) => {
            return Err("repository_visibilityはpublic/private/internalを指定してください".into());
        }
    }
    // 初期 remote Cache 在庫と restore 点飽和モデルの併用は、現行の exact^dec・非到達の主張が
    // 初期状態を扩大した範囲でも成立することを示していないため、明示的に拒否する（判断 D4）。
    // どちらかを黙って無効化しない。在庫が空なら従来の飽和挙動をそのまま保つ。
    if restrictions.saturation && !restrictions.cache_inventory.is_empty() {
        return Err(
            "--saturation と非空 cache_inventory の併用は未対応です。飽和モデルの SaveSig と exact^dec は宣言 cache 保存操作から構成されており、初期 remote Cache 在庫を初期状態へ加えた範囲では非上書き・非到達の系が再検証されていない（在庫を空にするか、飽和を無効化してください）"
                .into(),
        );
    }
    // 同じ理由で、飽和モデルと Cache の複数 path 指定の併用も明示拒否する。SaveSig と exact^dec の
    // 非上書き・非到達は「宣言保存 1 件 = 単一 path」の範囲で検証済みで、path 列を保存単位にした
    // 範囲では再検証していない（単一 path 指定の飽和対応はそのまま残す）。
    if restrictions.saturation
        && input
            .jobs
            .iter()
            .flat_map(|job| job.steps.iter())
            .flat_map(|step| step.operations.iter())
            .any(|op| matches!(op, Operation::Cache { cache_paths, .. } if cache_paths.len() > 1))
    {
        return Err(
            "--saturation と Cache の複数 path 指定の併用は未対応です。飽和モデルの SaveSig と exact^dec は単一 path の宣言 cache 保存操作から構成されており、path 列を 1 つの保存単位にした範囲では非上書き・非到達の系を再検証していない（複数 path を使わないか、飽和を無効化してください）"
                .into(),
        );
    }
    crate::setup_cache::lower(&mut input, &restrictions)?;
    // 集計したjob数だけを任意に制限し，stepの上限は独立して検査する．
    if let Some(limit) = job_limit.filter(|limit| input.jobs.len() > *limit) {
        return Err(format!("job数{limit}の上限を超えました"));
    }
    let step_limit = restrictions
        .step_limit
        .map_or(crate::ir::DEFAULT_STEP_LIMIT, |v| v.get());
    if input.jobs.iter().any(|j| j.steps.len() > step_limit) {
        return Err(format!("job当たりstep数{step_limit}の上限を超えました"));
    }
    // 入力IRを所有する生成器を作る．&mut selfのメソッドだけが生成途中の状態を更新する．
    // `artifact-ids` に参照される upload step を先に洗う。参照された upload だけが出力設定を
    // 覚える変数を持つので、未使用の model を増やさない。
    restrictions.trace_artifact_origins |= restrictions.trace_checkout_inputs;
    let mut seen_scopes = BTreeSet::new();
    for scope in &restrictions.trace_write_scopes {
        if !matches!(
            scope.as_str(),
            "contents"
                | "pull-requests"
                | "issues"
                | "actions"
                | "checks"
                | "packages"
                | "statuses"
        ) || !seen_scopes.insert(scope)
        {
            return Err(format!("未対応または重複した書込みスコープ: {scope}"));
        }
    }
    restrictions.trace_uses |=
        restrictions.trace_artifact_origins || !restrictions.trace_write_scopes.is_empty();
    restrictions.trace_opaque_reads |=
        restrictions.no_opaque_reads || restrictions.trace_received_reads;
    restrictions.trace_uses |= restrictions.trace_opaque_reads;
    let ids_referenced_uploads = ids_reference_scan(&input);
    let mut c = Compiler {
        names: symbolic::Names::new(&input, &restrictions.path_values)?,
        opaque_inputs: vec![],
        edge_classes: BTreeMap::new(),
        pending_cache_residuals: vec![],
        explicit_inputs: BTreeMap::new(),
        upload_presence: vec![],
        upload_defines: BTreeMap::new(),
        up: vec![None; input.workflows.len()],
        up_candidates: vec![vec![]; input.workflows.len()],
        input,
        restrictions,
        ts: TransitionSystem::default(),
        conditions: vec![],
        objects: vec![],
        members: vec![],
        use_sites: vec![],
        upload_kind_conditions: BTreeMap::new(),
        cache_file_roots: BTreeSet::new(),
        cache_directories: BTreeMap::new(),
        selector_errors: BTreeMap::new(),
        cache_kind_conditions: BTreeMap::new(),
        member_receipts: BTreeMap::new(),
        pair_updates: BTreeMap::new(),
        object_events: BTreeMap::new(),
        lineage_inputs: lineage::Inputs::default(),
        artifact_writes: BTreeMap::new(),
        shell_writes: BTreeMap::new(),
        files: BTreeMap::new(),
        residuals: BTreeMap::new(),
        filtered_inputs: BTreeMap::new(),
        cache_residuals: BTreeMap::new(),
        evaluating_step: None,
        setup_restore: None,
        post_save_failures: std::collections::BTreeMap::new(),
        setup_post_save: None,
        setup_post_other: None,
        post_other_by_object: BTreeMap::new(),
        scalars: BTreeSet::new(),
        slots: BTreeMap::new(),
        dynamic_env: BTreeMap::new(),
        serial: 0,
        track_contents: false,
        track_digests: false,
        file_length_checks: BTreeMap::new(),
        content_changes: BTreeMap::new(),
        initial_scopes: BTreeMap::new(),
        inventory: vec![],
        merge_plans: BTreeMap::new(),
        version_domain: String::new(),
        key_states: BTreeMap::new(),
        ids_referenced_uploads,
    };
    // 先に変数と条件を宣言する．入力矛盾が見つかれば?で生成を中断する．
    c.ts.constants
        .extend(["success", "failure", "cancelled", "skipped", "pending"].map(atom));
    // key と restore-keys を評価点ごとに解決する。入力矛盾はモデルを作る前に止める。
    c.resolve_cache_keys()?;
    // 飽和モデルの SaveSig は、保存 key を評価点で静的に解いた代表 object から作る前提で
    // 検証されている。その前提を満たさない未解決の保存 key を黙って署名へ入れない（レビュー HK-3）。
    if c.restrictions.saturation {
        c.reject_unresolved_saturation_save_keys()?;
    }
    c.prepare_scalars()?;
    c.prepare(observed_pair)?;
    let mut added = BTreeSet::new();
    for k in destinations {
        let key = (k.job, k.destination.clone());
        if !c.files.contains_key(&key) {
            c.file(k.job, &k.destination);
            added.insert(key);
        }
    }
    c.prepare_contents();
    c.check_bounded_concurrency();
    // 宣言済みの同じ変数へ，各操作のguardと更新規則を追加する．
    c.transitions()?;
    c.check_upload_input_sites()?;
    c.correlate_file_lengths();
    if c.restrictions.trace_artifact_origins {
        c.observe_artifact_origins();
    }
    // 既存のDEFINEの採番が済んでから，観測式だけを追加する．権限式が参照する
    // event, fork, send_write_tokens, repository_default_write は全てrun中不変．
    for i in 0..c.use_sites.len() {
        for scope in &c.restrictions.trace_write_scopes {
            let site = &c.use_sites[i];
            let scoped = format!("{}_write_{}", site.symbol, scope.replace('-', "_"));
            let right = c.privilege(site.job, scope);
            c.ts.defines
                .insert(scoped.clone(), and([site.symbol.clone(), right]));
            c.ts.properties
                .insert(format!("no_{scoped}"), format!("AG !{scoped}"));
            c.use_sites[i].scoped_write.insert(scope.clone(), scoped);
        }
    }
    let lineage = c.attach_lineage()?;
    // 由来追跡のshadowはファイルのsharedをタグに置換する．分類条件まで置換すると
    // 同じ出力の共有・未信頼性・タグが別々の依存ビットを使うので，分類式だけを後で登録する．
    for (name, predicate) in std::mem::take(&mut c.edge_classes) {
        if c.ts.defines.insert(name, predicate).is_some() {
            return Err("group-opaque-edges: 分類条件の名前が重複しました".into());
        }
    }
    let object_receipts = c.observe_object_receipts();
    let checkout_inputs = c.observe_checkout_inputs();
    if export {
        // 既存の権限式を観測用DEFINEへ公開するだけで，状態・遷移は増やさない．
        for j in 0..c.input.jobs.len() {
            c.ts.defines
                .insert(format!("visual_write_j{j}"), c.privilege(j, "any-write"));
        }
    }
    // 遷移IRをSMV構文へ出力する．まだNuSMVによる状態探索は行っていない．
    let received_reads = c.attach_received_reads(lineage.as_ref(), added)?;
    let receipt_windows = c.attach_receipt_windows(&object_receipts);
    let cache_residual_windows = c.attach_cache_residual_windows(&object_receipts);
    let opaque_reads = c.attach_opaque_reads();
    let l2_target = c.attach_l2(lineage.as_ref(), received_reads.as_ref())?;
    let run_pair = c.attach_run_pair(&object_receipts, lineage.as_ref())?;
    let mut primary = if c.restrictions.denied_artifact_route.is_some() {
        if run_pair
            .as_ref()
            .and_then(|p| p.denied_artifact_route.as_ref())
            .is_none()
        {
            return Err("denied_artifact_route: 経路を特定できません".into());
        }
        "no_denied_artifact_restored"
    } else if let Some(filter) = c.restrictions.trace_pr_placement {
        match filter {
            PrPlacement::Any | PrPlacement::Stages => "no_pr_placement",
            PrPlacement::Objects | PrPlacement::Generations | PrPlacement::Outcomes => {
                "no_pr_object_restored"
            }
            PrPlacement::ContentsWrite => "no_pr_placement_contents_write",
            PrPlacement::Boundary => "no_pr_artifact_boundary",
        }
    } else if run_pair.as_ref().is_some_and(|p| p.selected.is_some()) {
        "no_run_pair_selected"
    } else if run_pair.is_some() {
        "no_run_pair_placement"
    } else if l2_target.is_some() {
        "no_l2_target"
    } else {
        "no_possible_privileged_untrusted_use"
    }
    .to_string();
    let partial = c.input.jobs.iter().any(|job| job.unresolved_call.is_some());
    if partial {
        // 欠けている転送のため，通常の安全性の命題を採点できない．
        c.ts.properties.clear();
        let mut completed = Vec::new();
        for (j, job) in c.input.jobs.iter().enumerate() {
            if job.unresolved_call.is_some() {
                completed.push(format!("pc_j{j} = done"));
                for status in ["done", "failed", "skipped"] {
                    c.ts.properties.insert(
                        format!("no_call_j{j}_{status}"),
                        format!("AG !(pc_j{j} = {status})"),
                    );
                }
            }
        }
        if completed.len() == 1 {
            // 1件だけなら集合版は同じ式になるため，既存の命題を主判定とする．
            primary =
                c.ts.properties
                    .keys()
                    .find(|k| k.ends_with("_done"))
                    .unwrap()
                    .clone();
        } else {
            primary = "no_external_call_completion".into();
            c.ts.properties
                .insert(primary.clone(), format!("AG !{}", or(completed)));
        }
    }
    // Cacheの補助式の番号は defines の長さによる．観測式は最後に足す．
    c.ts.defines.append(&mut c.upload_defines);
    // Cacheの同順位選択用の記号は変数の総数で採番される．補助状態の宣言も後に回す．
    for ((_, witness), flag) in &c.filtered_inputs {
        c.ts.boolean(flag, false, witness);
        if c.ts.updates.contains_key(flag) {
            c.ts.input(&format!("choose_{flag}"), "boolean");
        }
    }
    let upstream_downloads = c.upstream_downloads();
    c.names.declare(&mut c.ts, &mut c.input);
    let smv = c.ts.render();
    // 可視化は実際のSMV生成規則を出力する．通常の変換では複製・出力しない．
    let transitions = export.then(|| TransitionExport {
        job_sources: c.input.jobs.iter().map(|job| job.source.clone()).collect(),
        defines: std::mem::take(&mut c.ts.defines),
        initial: std::mem::take(&mut c.ts.initial),
        constraints: std::mem::take(&mut c.ts.constraints),
        updates: std::mem::take(&mut c.ts.updates),
    });
    let diagnostics = c
        .input
        .diagnostics
        .iter()
        .any(|d| d.code != "NoModeledSharedObject");
    let no_objects = c.objects.is_empty();
    let explicit_working_directory = c.input.jobs.iter().flat_map(|job| &job.steps).any(|step| {
        step.working_directory
            .as_deref()
            .is_some_and(|dir| dir != "/workspace")
    });
    // manifestは生成されたモデルの説明であり，NuSMVの検査結果そのものではない．
    let mut manifest = Manifest {
        run_pair,
        denied_route_binding: None,
        require_artifact_selection: c.restrictions.require_artifact_selection,
        disable_cancel_input: c.restrictions.disable_cancel_input,
        require_successful_ancestors: c.restrictions.require_successful_ancestors,
        split_artifact_overwrite: c.restrictions.split_artifact_overwrite,
        assume_overwrite_delete: c.restrictions.assume_overwrite_delete,
        opaque_reads,
        cache_residual_windows,
        receipt_windows,
        received_reads,
        l2_target,
        checkout_inputs,
        upstream_downloads,
        upload_presence: c.upload_presence,
        upload_kind_conditions: c.restrictions.branch_upload_kind.then_some(c.upload_kind_conditions),
        cache_kind_conditions: c.restrictions.branch_cache_kind.then_some(c.cache_kind_conditions),
        match_cache_demands: c.restrictions.match_cache_demands,
        upload_file_roots: c.restrictions.upload_file_roots,
        artifact_assumptions: c.restrictions.artifact_assumptions.clone(),
        repository_visibility: c.restrictions.repository_visibility.clone(),
        setup_cache_bindings: c.restrictions.setup_cache_bindings.clone(),
        schema_version: 2,
        analysis_mode: if partial {"external-call-control-only"} else {"official-shared-state"}.into(),
        primary_property: primary,
        // 元のIRと記号表を両方残し，反例からYAMLの操作へ戻れるようにする．
        ir: c.input,
        external_conditions: c.conditions,
        objects: c.objects,
        group_opaque_edges:c.restrictions.group_opaque_edges,
        members:c.members,
        lineage,
        member_receipts:c.member_receipts.into_values().collect(),
        object_receipts,
        use_sites:c.use_sites,
        variables: c.ts.variables,
        properties: c.ts.properties,
        // 機能の未対応がある場合は，後のCTLがtrueでもcoverageの不足を消さない．
        verdict: if diagnostics { "unknown-coverage" } else if no_objects {"no-modeled-shared-object"} else { "finite-model-only" }.into(),
        cache_policy: c.restrictions.cache_policy.unwrap_or("github-current-2026-11-14".into()),
        coverage: vec![
            "最初のworkflowは宣言triggerに整合する実行が開始済みであり，paths/paths-ignoreの起動判定は既に満たされたと仮定する".into(),
            "入力workflowごとに有限な1 runだけを含める．concurrencyは入力run間の非競合を確認し，競合候補がある場合は診断する．外部の同時runは含めない".into(),
            // 初期在庫を供給したときは「実行内保存のみ」という記述を続けて remote 在庫が無いと読ませない。
            if c.restrictions.cache_inventory.is_empty() {
                "入力した有限runが保存する公式Artifact/Cacheだけを対象とし，既存のremote objectは含めない".into()
            } else {
                format!(
                    "入力した有限runが保存する公式Artifact/Cacheと，cache_inventoryで供給した初期remote Cache在庫{}件を対象とする．網羅性はcache_inventory_completeの明示値に従い，供給外のremote objectの実在・不在は主張しない",
                    c.restrictions.cache_inventory.len()
                )
            },
            "PR生成過程の未信頼性を追い，攻撃成功・権限操作の成功は判定しない".into(),
            "branchはYAMLのliteralと代表値であり，自由文字列全体の網羅性は保証しない".into(),
            "未知プログラムのfile変更と読取りは可能性であり，実行した事実ではない".into(),
            "取消はstep境界でのjob単位の外部中断を過大近似する．concurrency groupとShell途中の取消は厳密には再現しない".into(),
            "fairnessは付けずidle遷移を許す．検査はAG !Pの反例による存在到達性".into(),
        ]
        .into_iter()
        .chain(explicit_working_directory.then(|| {
            "runの作業directoryは実行時に存在すると仮定し，directoryの有無は独立に追跡しない".to_owned()
        }))
        .collect(),
    };
    if manifest.primary_property == "no_denied_artifact_restored" {
        let value = serde_json::to_value(&manifest).map_err(|e| e.to_string())?;
        manifest.denied_route_binding = Some(crate::route_binding::fingerprint(&smv, value)?);
    }
    Ok(Compiled {
        smv,
        manifest,
        transitions,
    })
}
impl Compiler {
    /// 文字列候補をSMVの列挙型へ変換し，外部条件名との対応を保存する．
    fn condition(
        &mut self,
        name: &str,
        symbol: String,
        domain: Vec<String>,
        owner: String,
        complete: bool,
    ) {
        // domain内の文字列をSMV用の記号へ変換し，列挙型の候補列を作る．
        let values = domain
            .iter()
            .map(|v| atom(v))
            .collect::<Vec<_>>()
            .join(", ");
        self.ts.frozen(&symbol, &format!("{{{values}}}"), &owner);
        // 元の条件名とSMV記号を対応付け，反例の値を人間向けの名前へ復号できるようにする．
        self.conditions.push(ExternalCondition {
            name: name.into(),
            symbol,
            domain,
            owner,
            complete,
        });
    }
    /// 実行中に変わらないBooleanを宣言し，明示値があれば初期条件で制限する．
    fn boolean_condition(&mut self, name: &str, symbol: &str, value: Option<bool>, owner: &str) {
        self.ts.frozen(symbol, "boolean", owner);
        // 条件を指定した場合だけINITで固定する．省略時はdomain全体を初期候補として残す．
        if let Some(v) = value {
            self.ts.initial.push(format!("{symbol} = {}", b(v)));
        }
        self.conditions.push(ExternalCondition {
            name: name.into(),
            symbol: symbol.into(),
            domain: vec!["false".into(), "true".into()],
            owner: owner.into(),
            complete: true,
        });
    }
    /// 入力順のrun IDまたはworkflow名に一致する部分条件を取り出す．
    fn restrict(&self, r: usize) -> RunRestriction {
        let mut result = RunRestriction::default();
        for item in &self.restrictions.runs {
            if item.run == format!("run{r}") || item.run == self.input.workflows[r].name {
                // 同じrunの指定はprepareで重複検査するため，上書きによる矛盾隠しは起こさない．
                result = item.clone();
            }
        }
        result
    }
    /// 条件の矛盾を調べ，すべてのrun・job・file・objectの状態変数を先に宣言する．
    fn prepare(&mut self, observed_pair: Option<&str>) -> Result<(), String> {
        if self
            .restrictions
            .cache_policy
            .as_ref()
            .is_some_and(|p| p != "github-current-2026-11-14" && p != "github-historical-2025")
        {
            return Err("未対応cache_policyです".into());
        }
        if self.restrictions.cache_policy.as_deref() == Some("github-historical-2025")
            && self.input.jobs.iter().any(|j| j.cache_mode.is_some())
        {
            return Err("historical政策にcache-modeは適用できません".into());
        }
        // 同じrunがIDとworkflow名の両方で二重指定される場合も検出するため，解決後の添字を記録する．
        let mut targets = BTreeSet::new();
        for item in &self.restrictions.runs {
            let found: Vec<_> = self
                .input
                .workflows
                .iter()
                .enumerate()
                .filter(|(_, w)| w.id == item.run || w.name == item.run)
                .collect();
            // 指定先が存在しない場合も，workflow名が重複して曖昧な場合も入力エラーにする．
            if found.len() != 1 {
                return Err(format!("run指定が未定義または曖昧です: {}", item.run));
            }
            if !targets.insert(found[0].0) {
                return Err(format!("同じrunへの条件指定が重複しています: {}", item.run));
            }
        }
        self.boolean_condition(
            "repository_default_write",
            "repository_default_write",
            self.restrictions.repository_default_write,
            "repository",
        );
        self.boolean_condition(
            "send_write_tokens",
            "send_write_tokens",
            self.restrictions.send_write_tokens,
            "repository",
        );
        self.ts
            .input("actor", &format!("0..{}", self.input.jobs.len()));
        // 操作の成否は各遷移で選ぶ入力にし，実行全体の固定条件と混ぜない．
        self.ts.input("operation_success", "boolean");
        self.ts.frozen(
            "event_literals",
            &format!(
                "{{{}}}",
                [
                    "push",
                    "pull_request",
                    "pull_request_target",
                    "workflow_run",
                    "workflow_dispatch"
                ]
                .map(atom)
                .join(", ")
            ),
            "イベント比較で使う定数の宣言",
        );
        self.ts.frozen(
            "conclusion_literals",
            &format!("{{{}, {}}}", atom("success"), atom("failure")),
            "workflow conclusion values",
        );
        // 転送・利用の各段階を別の履歴とし，downloadしただけで利用済みと判定しない．
        for name in [
            "transfer",
            "untrusted_saved",
            "untrusted_transfer",
            "privileged_untrusted_download",
            "untrusted_use",
            "privileged_untrusted_use",
            "possible_privileged_untrusted_use",
        ] {
            self.ts.boolean(name, false, "property history");
            self.ts
                .properties
                .insert(format!("no_{name}"), format!("AG !{name}"));
        }
        // repositoryのdefault branchを全runで共有し，後続filterのliteralも候補へ含める．
        let mut repository_branches: BTreeSet<String> =
            BTreeSet::from(["main".into(), "release".into(), "__other_branch__".into()]);
        for w in &self.input.workflows {
            for t in &w.triggers {
                for v in &t.branches {
                    if let Some(example) = filters::representative(v) {
                        repository_branches.insert(example);
                    }
                }
            }
        }
        // 同じリポジトリのdefault branchを，runごとに矛盾する値へ固定していないか確認する．
        // onのfilterだけでなく，ifに現れるbranch literalも有限候補へ含める．
        for job in &self.input.jobs {
            repository_branches.extend(expression::branch_literals(&expression::parse(
                &job.condition,
            )));
            for step in &job.steps {
                programs::branch_literals(step, &mut repository_branches);
                repository_branches.extend(expression::branch_literals(&expression::parse(
                    &step.condition,
                )));
            }
        }
        let default_values: BTreeSet<_> = self
            .restrictions
            .runs
            .iter()
            .filter_map(|r| r.default_branch.as_ref())
            .collect();
        if default_values.len() > 1 {
            return Err("同じrepositoryのdefault_branch指定が矛盾しています".into());
        }
        for fixed in &self.restrictions.runs {
            for v in [
                &fixed.base_branch,
                &fixed.head_branch,
                &fixed.default_branch,
            ]
            .into_iter()
            .flatten()
            {
                repository_branches.insert(v.clone());
            }
        }
        // 初期 remote Cache 在庫の branch 直値は base branch・default branch との可視性比較に使う。
        // 未宣言の記号になると NuSMV が解釈できないため、同じ有限 branch 候補集合へ加える。
        for entry in &self.restrictions.cache_inventory {
            if let Some(branch) = entry.scope.branch.as_deref() {
                repository_branches.insert(branch.to_owned());
            }
        }
        self.condition(
            "default_branch",
            "repository_default_branch".into(),
            repository_branches.iter().cloned().collect(),
            "repository".into(),
            false,
        );
        for r in 0..self.input.workflows.len() {
            let w = self.input.workflows[r].clone();
            let fixed = self.restrict(r);
            if r == 0 && fixed.workflow_present == Some(false) {
                return Err(
                    "最初のworkflowは開始済みなのでworkflow_present=falseは矛盾します".into(),
                );
            }
            if fixed.event.as_deref() == Some("push")
                && fixed.base_branch.is_some()
                && fixed.head_branch.is_some()
                && fixed.base_branch != fixed.head_branch
            {
                return Err(format!(
                    "run{r}: pushのhead/base branch指定が矛盾しています"
                ));
            }
            self.ts.frozen(
                &format!("pr_scope_r{r}"),
                &format!("{{{}}}", atom(&format!("pr-scope-run{r}"))),
                "PR cache scope",
            );
            let events: Vec<_> = w.triggers.iter().map(|t| t.event.clone()).collect();
            // 明示eventは宣言されたonの候補と照合し，未宣言eventの空モデルを作らない．
            if let Some(e) = &fixed.event {
                if !events.contains(e) {
                    return Err(format!("run{r}: 未宣言event {e}"));
                }
            }
            self.condition(
                "event",
                format!("event_r{r}"),
                events.clone(),
                w.id.clone(),
                true,
            );
            if let Some(e) = &fixed.event {
                self.ts.initial.push(format!("event_r{r} = {}", atom(e)));
            }
            self.boolean_condition("fork", &format!("fork_r{r}"), fixed.fork, &w.id);
            // forkという条件が成立し得るのはPR系イベントの場合だけとし，pushとの不正な組合せを除く．
            let pr = or([
                self.merge_event(r),
                format!("event_r{r} = {}", atom("pull_request_target")),
            ]);
            self.ts.initial.push(format!("fork_r{r} -> {pr}"));
            // 既存のPRモデルでは基点とheadの同一性がforkを決める．
            // 明示した実行記録が矛盾する場合は，不達として報告しない．
            if let (Some(base), Some(head)) = (
                &self.restrictions.github_repository,
                &fixed.github_head_repository,
            ) && events.iter().any(|e| e == "pull_request")
            {
                let other = !base.eq_ignore_ascii_case(head);
                if (fixed.event.as_deref() == Some("pull_request") || events.len() == 1)
                    && fixed.fork.is_some_and(|f| f != other)
                {
                    return Err(format!(
                        "run{r}: github_head_repository と fork の指定が矛盾しています"
                    ));
                }
                self.ts.initial.push(format!(
                    "event_r{r} = {} -> (fork_r{r} = {})",
                    atom("pull_request"),
                    b(other)
                ));
            }
            if fixed.fork == Some(true)
                && !events.iter().any(|e| {
                    ["pull_request", "pull_request_target", "pull_request_review"]
                        .contains(&e.as_str())
                })
            {
                return Err(format!("run{r}: fork=trueが宣言eventと矛盾しています"));
            }
            if fixed.fork == Some(true)
                && fixed.event.as_ref().is_some_and(|e| {
                    !["pull_request", "pull_request_target", "pull_request_review"]
                        .contains(&e.as_str())
                })
            {
                return Err(format!("run{r}: fork=trueとeventが矛盾しています"));
            }
            // 共有候補をrunごとにコピーし，明示branchやfilterに必要な値を追加する．
            let mut branches = repository_branches.clone();
            for trigger in &w.triggers {
                for branch in &trigger.branches {
                    if filters::representative(branch).is_none() {
                        self.input.diagnostic(
                            "branch-pattern",
                            &w.source,
                            "このbranch globは未対応のため，filter成否を未知条件として保持する",
                        );
                    }
                }
            }
            for v in [
                &fixed.base_branch,
                &fixed.head_branch,
                &fixed.default_branch,
            ]
            .into_iter()
            .flatten()
            {
                branches.insert(v.clone());
            }
            // base/head/defaultを別の条件として保持し，その後のINITで共有関係を制約する．
            for (name, value) in [
                ("base_branch", &fixed.base_branch),
                ("head_branch", &fixed.head_branch),
                ("default_branch", &fixed.default_branch),
            ] {
                let symbol = format!("{name}_r{r}");
                self.condition(
                    name,
                    symbol.clone(),
                    branches.iter().cloned().collect(),
                    w.id.clone(),
                    false,
                );
                if let Some(v) = value {
                    self.ts.initial.push(format!("{symbol} = {}", atom(v)));
                }
            }
            self.ts
                .initial
                .push(format!("default_branch_r{r} = repository_default_branch"));
            self.ts.initial.push(format!(
                "event_r{r} = {} -> head_branch_r{r} = base_branch_r{r}",
                atom("push")
            ));
            self.ts.initial.push(format!(
                "event_r{r} = {} -> base_branch_r{r} = default_branch_r{r}",
                atom("workflow_run")
            ));
            self.boolean_condition(
                "workflow_present",
                &format!("workflow_present_r{r}"),
                if r == 0 {
                    Some(true)
                } else {
                    fixed.workflow_present
                },
                &w.id,
            );
            // 宣言eventに対応するactivity候補を集める．eventと独立な自由文字列にはしない．
            let mut activities = BTreeSet::new();
            for trigger in &w.triggers {
                let a: Vec<String> = if !trigger.activities.is_empty() {
                    trigger.activities.clone()
                } else {
                    match trigger.event.as_str() {
                        "pull_request" | "pull_request_target" => {
                            vec!["opened".into(), "synchronize".into(), "reopened".into()]
                        }
                        "workflow_run" => vec!["completed".into()],
                        "pull_request_review" => {
                            vec!["submitted".into(), "edited".into(), "dismissed".into()]
                        }
                        _ => vec!["none".into()],
                    }
                };
                activities.extend(a);
                if ![
                    "push",
                    "pull_request",
                    "pull_request_target",
                    "workflow_run",
                    "workflow_dispatch",
                ]
                .contains(&trigger.event.as_str())
                {
                    self.input.diagnostic(
                        "event-semantics",
                        &w.source,
                        &format!("{}の詳細意味論は未移植", trigger.event),
                    );
                }
            }
            if let Some(v) = &fixed.activity {
                if !activities.contains(v) {
                    return Err(format!("run{r}: activityが宣言と矛盾しています: {v}"));
                }
            }
            self.condition(
                "activity",
                format!("activity_r{r}"),
                activities.into_iter().collect(),
                w.id.clone(),
                true,
            );
            if let Some(v) = &fixed.activity {
                self.ts.initial.push(format!("activity_r{r} = {}", atom(v)));
            }
            // eventとactivityの合法な組をORでまとめ，候補同士の相関をINITへ残す．
            if let (Some(event), Some(activity)) = (&fixed.event, &fixed.activity) {
                if let Some(t) = w.triggers.iter().find(|t| t.event == *event) {
                    let allowed = if !t.activities.is_empty() {
                        t.activities.clone()
                    } else {
                        match event.as_str() {
                            "pull_request" | "pull_request_target" => {
                                vec!["opened".into(), "synchronize".into(), "reopened".into()]
                            }
                            "workflow_run" => vec!["completed".into()],
                            "pull_request_review" => {
                                vec!["submitted".into(), "edited".into(), "dismissed".into()]
                            }
                            _ => vec!["none".into()],
                        }
                    };
                    if !allowed.contains(activity) {
                        return Err(format!("run{r}: event/activityの明示指定が矛盾しています"));
                    }
                }
            }
            let mut event_activity = vec![];
            for t in &w.triggers {
                let values = if !t.activities.is_empty() {
                    t.activities.clone()
                } else {
                    match t.event.as_str() {
                        "pull_request" | "pull_request_target" => {
                            vec!["opened".into(), "synchronize".into(), "reopened".into()]
                        }
                        "workflow_run" => vec!["completed".into()],
                        "pull_request_review" => {
                            vec!["submitted".into(), "edited".into(), "dismissed".into()]
                        }
                        _ => vec!["none".into()],
                    }
                };
                event_activity.push(and([
                    format!("event_r{r} = {}", atom(&t.event)),
                    or(values
                        .iter()
                        .map(|a| format!("activity_r{r} = {}", atom(a)))),
                ]));
            }
            self.ts.initial.push(or(event_activity));
            // workflow_runが指定した上流workflow名を取り出し，入力順だけで接続先を決めない．
            let names: Vec<_> = w
                .triggers
                .iter()
                .filter(|t| t.event == "workflow_run")
                .flat_map(|t| t.upstream_names.clone())
                .collect();
            let sources: Vec<_> = self
                .input
                .workflows
                .iter()
                .enumerate()
                .filter(|(i, p)| *i != r && names.contains(&p.name))
                .map(|(i, _)| i)
                .collect();
            // 上流候補を列挙する．入力外の候補があっても，架空の接続は補わない．
            if r == 0 && !names.is_empty() {
                // 最初のrunは開始済みなので，過去の上流runを今回の後続runへ誤接続しない．
                self.input.diagnostic("root-workflow-run-context",&w.source,"最初のworkflow_runの上流は開始前の外部runであり，その保存物と未対応metadataは未モデル化");
            } else if !names.is_empty() {
                self.up_candidates[r] = sources.clone();
                if !sources.is_empty()
                    && names.iter().any(|name| {
                        !sources
                            .iter()
                            .any(|u| self.input.workflows[*u].name == *name)
                    })
                {
                    self.input.diagnostic(
                        "partial-workflow-run",
                        &w.source,
                        "workflow_run.workflowsの一部が入力外．入力内の起動元だけを検査",
                    );
                }
                if sources.len() == 1 {
                    let u = sources[0];
                    self.up[r] = Some(u);
                    // このイベントの head_branch は起動元の値．他イベントには適用しない．
                    // 両側が同じ定数に制約済みのときだけ重複する初期条件を省く．
                    if fixed.head_branch.is_none()
                        || fixed.head_branch != self.restrict(u).head_branch
                    {
                        self.ts.initial.push(format!(
                            "event_r{r} = {} -> head_branch_r{r} = head_branch_r{u}",
                            atom("workflow_run")
                        ));
                    }
                } else if sources.is_empty() {
                    self.input.diagnostic(
                        "external-workflow-run",
                        &w.source,
                        "上流runは入力外．保存物の在庫・内容は未モデル化",
                    );
                } else {
                    self.ts.frozen(
                        &format!("upstream_r{r}"),
                        &format!(
                            "{{{}}}",
                            sources
                                .iter()
                                .map(|n| n.to_string())
                                .collect::<Vec<_>>()
                                .join(", ")
                        ),
                        "起動原因となった上流run",
                    );
                    for u in sources {
                        self.ts.initial.push(format!(
                            "(event_r{r} = {} & upstream_r{r} = {u}) -> head_branch_r{r} = head_branch_r{u}",
                            atom("workflow_run")));
                    }
                }
            }
            // rootは開始済みなので，branch filterに整合する候補だけを初期状態へ残す．
            if r == 0 {
                let possible = w
                    .triggers
                    .iter()
                    .filter(|t| fixed.event.as_ref().is_none_or(|e| t.event == *e))
                    .any(|t| {
                        let branch = if t.event == "workflow_run" {
                            &fixed.head_branch
                        } else {
                            &fixed.base_branch
                        };
                        branch.as_ref().is_none_or(|value| {
                            filters::branch_filter(&t.branches, value) != Some(false)
                        })
                    });
                if !possible {
                    return Err(format!("run{r}: 明示branchがbranch filterと矛盾しています"));
                }
                let valid = self.trigger(r);
                self.ts.initial.push(valid);
            }
        }
        // workflow_runの循環は，永久待機による空虚な安全判定になるため拒否する．
        // 上流参照を順にたどり，workflow_runの循環による永久待機を拒否する．
        for r in 0..self.up.len() {
            let mut seen = BTreeSet::new();
            let mut cursor = Some(r);
            while let Some(i) = cursor {
                if !seen.insert(i) {
                    return Err("workflow_run接続に循環があります".into());
                }
                cursor = self.up[i];
            }
        }
        fn visit_up(
            r: usize,
            edges: &[Vec<usize>],
            stack: &mut BTreeSet<usize>,
        ) -> Result<(), String> {
            if !stack.insert(r) {
                return Err("workflow_run接続に循環があります".into());
            }
            for u in &edges[r] {
                visit_up(*u, edges, stack)?;
            }
            stack.remove(&r);
            Ok(())
        }
        for r in 0..self.up_candidates.len() {
            visit_up(r, &self.up_candidates, &mut BTreeSet::new())?;
        }
        self.ts
            .input("cancel_job", &format!("0..{}", self.input.jobs.len()));
        self.ts
            .constraints
            .push("cancel_job != 0 -> actor = 0".into());
        if self.restrictions.disable_cancel_input {
            self.ts.constraints.push("cancel_job = 0".into());
        }
        for j in 0..self.input.jobs.len() {
            let job = self.input.jobs[j].clone();
            if job.max_parallel == Some(0) {
                return Err("matrix max-parallelは1以上です".into());
            }
            self.ts.boolean(&format!("cancelled_j{j}"), false, &job.id);
            // 開始前の取消と開始後の失敗を区別し，未実行jobから定数outputを公開しない．
            if job
                .outputs
                .values()
                .any(|raw| expression::literal_template(raw).is_some_and(|v| !v.is_empty()))
            {
                self.ts
                    .boolean(&format!("literal_output_started_j{j}"), false, &job.id);
            }
            let cancellation = format!("cancel_job = {}", j + 1);
            // 呼出しjobの取消を，その開始待機点と呼出し先jobにも伝える．
            for (owner, caller) in self.input.jobs.iter().enumerate() {
                if caller.run == job.run
                    && caller.call_completion.as_ref().is_some_and(|call| {
                        job.id == call.gate || job.call_gates.contains(&call.gate)
                    })
                {
                    self.ts.latch(
                        &format!("cancelled_j{j}"),
                        format!("cancel_job = {}", owner + 1),
                    );
                }
            }
            self.ts
                .constraints
                .push(format!("{cancellation} -> {}", not(&finished(j))));
            self.ts.latch(&format!("cancelled_j{j}"), cancellation);
            let fixed = self.restrict(job.run);
            if fixed
                .runner_os
                .as_ref()
                .is_some_and(|s| job.runner_os != "Unknown" && *s != job.runner_os)
            {
                return Err(format!("{}: runs-onとrunner_osが矛盾しています", job.id));
            }
            self.ts.frozen(
                &format!("runner_os_j{j}"),
                &format!("{{{}}}", atom(&job.runner_os)),
                &job.id,
            );
            // 待機，各step，Cache post処理，終端状態をPCの列挙値として宣言する．
            let positions = std::iter::once("waiting".into())
                .chain((0..job.steps.len()).map(|i| format!("s{i}")))
                .chain(
                    (0..job
                        .steps
                        .iter()
                        .filter(|s| {
                            s.operations.iter().any(|op| {
                                matches!(
                                    op,
                                    Operation::Cache {
                                        save: true,
                                        restore: true,
                                        ..
                                    }
                                )
                            })
                        })
                        .count())
                        .map(|i| format!("post{i}")),
                )
                .chain([
                    "done".into(),
                    "failed".into(),
                    "skipped".into(),
                    "cancelled".into(),
                ])
                .collect::<Vec<_>>()
                .join(", ");
            self.ts.declare(
                &pc(j),
                "VAR",
                &format!("{{{positions}}}"),
                Some("waiting"),
                &job.id,
            );
            self.ts
                .boolean(&format!("had_failure_j{j}"), false, &job.id);
            // enumerateでstepの添字と内容を同時に取り，状態記号と元YAMLの位置を対応付ける．
            for (s, step) in job.steps.iter().enumerate() {
                let domain = format!(
                    "{{{}, {}, {}, {}}}",
                    atom("pending"),
                    atom("success"),
                    atom("failure"),
                    atom("skipped")
                );
                // outcomeとconclusionを別々に宣言し，失敗そのものとcontinue-on-error適用後の扱いを分ける．
                for role in ["outcome", "conclusion"] {
                    self.ts.declare(
                        &format!("{role}_j{j}_s{s}"),
                        "VAR",
                        &domain,
                        Some(&atom("pending")),
                        &step.source,
                    );
                }
                if let Some(row) = step.matrix_output_rows.first() {
                    if step.matrix_output_rows.len() > 1 {
                        self.ts.frozen(
                            &format!("matrix_row_j{j}_s{s}"),
                            &format!("0..{}", step.matrix_output_rows.len() - 1),
                            &step.source,
                        );
                    }
                    for key in row.keys() {
                        self.declare_output_slot(j, s, key.clone(), &step.source);
                    }
                }
                for operation in &step.operations {
                    match operation {
                        Operation::Program { program } => {
                            if let Err(message) = self.prepare_program(j, s, program) {
                                self.input.diagnostic(
                                    "shell-program-domain",
                                    &step.source,
                                    &message,
                                );
                                self.input.jobs[j].steps[s].operations = vec![Operation::Opaque {
                                    script: format!("{program:?}"),
                                }];
                            }
                        }
                        Operation::FileCandidate { path, .. }
                        | Operation::Write { path }
                        | Operation::Remove { path }
                        | Operation::Read { path } => {
                            self.file(j, path);
                        }
                        // コピー元とコピー先を先に宣言し，後段の更新が同じfile変数を参照できるようにする．
                        Operation::Copy { from, to } => {
                            self.file(j, from);
                            self.file(j, to);
                        }
                        Operation::Upload { name, paths, .. } => {
                            // 検索 root を宣言する．pattern 列は object 側が保ち，1 回の upload は 1 つの object とする．
                            let root = artifact_path::artifact_root(paths)
                                .expect("parser が解決した upload root");
                            self.file(j, &root);
                            for (name, _) in self.artifact_save_selectors(j, s, name) {
                                self.object(j, s, &name, &root, paths, false, None, false);
                            }
                        }
                        Operation::Download { path, .. } => {
                            self.file(j, path);
                        }
                        Operation::MergeArtifacts {
                            name,
                            pattern,
                            separate_directories,
                            delete_merged,
                            include_hidden_files,
                        } => {
                            // 合成物は公式が一時 dir（`mkdtemp('merge-artifact')`）で作り、workspace の
                            // file 状態は経由しない（merge-artifacts.ts L21・L89-95）。よって検索 root に
                            // 相当する file を宣言せず、object だけ宣言する。member 在庫は候補が揃った後の
                            // `prepare_merge_members` が決める。`path` は合成 member の名前付けにしか
                            // 使わない既定値（workspace のいかなる path の前にもなり得ない目印）。
                            self.object(j, s, name, MERGE_TMP_MARKER, &[], false, None, false);
                            let last = self.objects.last_mut().expect("直前に object を宣言した");
                            last.merge = Some(MergeSpec {
                                pattern: pattern.clone(),
                                separate_directories: *separate_directories,
                                delete_merged: *delete_merged,
                                include_hidden_files: *include_hidden_files,
                            });
                        }
                        Operation::Cache {
                            key,
                            path,
                            cache_paths,
                            save,
                            restore,
                            version,
                            ..
                        } => {
                            self.file(j, path);
                            if *save {
                                let primary = (!restore)
                                    .then(|| self.cache_primary_key_source(j, s, key))
                                    .flatten();
                                let keys = if let Some((owner, key)) = primary {
                                    // 先行 restore の primary key を再利用する経路は，その評価点の解決値を使う．
                                    let key = self.cache_key_text(j, owner, 0, key);
                                    let key = key.to_owned();
                                    self.ts.boolean(
                                        &format!("cache_primary_key_j{j}_s{owner}"),
                                        false,
                                        &self.input.jobs[j].steps[owner].source,
                                    );
                                    vec![(key, None)]
                                } else {
                                    self.save_selectors(j, s, key)
                                };
                                for (key, _) in keys {
                                    let key = self.cache_key_text(j, s, 0, &key);
                                    // Cache の保存単位は公式の path pattern 列（単一指定では path 1件）。
                                    // pattern 列が空の単一 path 指定では、従来どおり path を 1 件として保持する。
                                    let patterns: &[String] = if cache_paths.is_empty() {
                                        std::slice::from_ref(path)
                                    } else {
                                        cache_paths
                                    };
                                    self.object(
                                        j,
                                        s,
                                        &key,
                                        path,
                                        patterns,
                                        true,
                                        version.clone(),
                                        *restore,
                                    );
                                }
                            }
                        }
                        _ => {}
                    }
                }
            }
        }
        let cache_count = self.cache_save_count();
        if cache_count > 0 {
            self.ts.declare(
                "cache_clock",
                "VAR",
                &format!("0..{cache_count}"),
                Some("0"),
                "Cache保存順",
            );
        }
        let mut versions: BTreeSet<String> = self
            .input
            .jobs
            .iter()
            .flat_map(|j| j.steps.iter())
            .flat_map(|s| s.operations.iter())
            .filter_map(|op| match op {
                Operation::Cache {
                    version: Some(v), ..
                } => Some(atom(v)),
                _ => None,
            })
            // 初期 remote Cache 在庫の version ラベルも同じ有限同値類に入れる。別集合にすると
            // 「初期在庫と consumer の version が一致する経路」をモデルが持てなくなる。
            .chain(
                self.restrictions
                    .cache_inventory
                    .iter()
                    .filter_map(|entry| entry.version.as_deref())
                    .map(atom),
            )
            .collect();
        let cache_operations = self
            .input
            .jobs
            .iter()
            .flat_map(|j| j.steps.iter())
            .flat_map(|s| s.operations.iter())
            .filter(|op| matches!(op, Operation::Cache { .. }))
            .count();
        for n in 0..cache_operations {
            versions.insert(format!("version{n}"));
        }
        // version を省略した初期在庫は、consumer の同値類と一致するとは限らない。consumer が採用し
        // ないreserved labelをdomainへ加え、一致候補と不一致候補を同時に残す（I4・レビューCINV-1）。
        // 未知version同士が「一致」「不一致」のどちらでも表現できるよう、reserved labelは在庫1件ぶん
        // ずつ用意する。label名は操作由来の `version{n}` とは別の語にし、宣言側の記述と衝突させない。
        let unknown_versions = self
            .restrictions
            .cache_inventory
            .iter()
            .filter(|entry| entry.version.is_none())
            .count();
        for n in 0..unknown_versions {
            versions.insert(format!("{VERSION_UNMATCHED}{n}"));
        }
        let domain = format!(
            "{{{}}}",
            versions.into_iter().collect::<Vec<_>>().join(", ")
        );
        // 初期在庫の version 記号も同じ宣言を使うため、登録段まで保持する。
        self.version_domain = domain.clone();
        for j in 0..self.input.jobs.len() {
            for si in 0..self.input.jobs[j].steps.len() {
                let step = self.input.jobs[j].steps[si].clone();
                for op in &step.operations {
                    if let Operation::Cache {
                        version,
                        internal,
                        key,
                        restore,
                        path,
                        ..
                    } = op
                    {
                        // internal（追加 Cache）は主 Cache と version 記号を共有しない。
                        let symbol = if *internal {
                            format!("version_j{j}_s{si}_{}", atom(key))
                        } else {
                            format!("version_j{j}_s{si}")
                        };
                        self.ts.frozen(&symbol, &domain, &step.source);
                        if let Some(v) = version {
                            self.ts.initial.push(format!("{symbol} = {}", atom(v)));
                        } else {
                            self.input.diagnostic(
                                "cache-version",
                                &step.source,
                                "version同値性は有限候補であり，サービスのhashそのものではない",
                            );
                        }
                        if !internal {
                            let hit = format!("cache_hit_j{j}_s{si}");
                            self.ts.declare(
                                &hit,
                                "VAR",
                                &format!("{{{}, {}, {}}}", atom(""), atom("true"), atom("false")),
                                Some(&atom("")),
                                &step.source,
                            );
                        }
                        if self.restrictions.observe_restore_placement && *restore {
                            // 配置器は候補不一致（restore が effect へ配線されない）でも照会
                            // できるよう、宣言段で region file と一緒に立てる（init FALSE・latch のみ）。
                            let n = self.file(j, path);
                            self.ts.boolean(
                                &format!("restore_placed_j{j}_{n}"),
                                false,
                                &step.source,
                            );
                        }
                    }
                }
            }
        }
        // version 同値类に path 列の意味を入れる規則は [`symbolic::Names::paths`]。
        // ここであらかじめ記号同士を禁止すると、禁じられた値を選んだ状態が successor を失って
        // 非 total になり、NuSMV の deadlock 検査が壊れる（INVAR・TRANS どちらも同じ）。
        // よって version 記号の領域は保ち、候補の採用可否（version 一致を評価するかどうか）で表現する。
        // 初期 remote Cache 在庫を、宣言 cache 保存 object と同じ候補集合へ登録する。
        // ここより後で member 領域と飽和代表を作るため、object 番号は宣言操作の後に続ける。
        self.register_initial_cache();
        if self.objects.is_empty() {
            self.input.diagnostic(
                "NoModeledSharedObject",
                "model",
                "モデル内で保存可能な公式Artifact/Cache objectが宣言されていない",
            );
        }
        self.prepare_cache_directories();
        self.prepare_members(observed_pair)?;
        if self.restrictions.branch_upload_kind {
            self.prepare_upload_kinds();
        }
        self.prepare_artifact_assumptions()?;
        self.diagnose_inventory_layout();
        self.prepare_merge_members();
        if self.restrictions.branch_cache_kind {
            self.prepare_cache_kinds();
        }
        for key in &self.restrictions.observe_members {
            let (obj, rel) = key.split_once(':').unwrap();
            if !self.objects.iter().any(|o| o.id == obj) {
                return Err(format!("observe-member: {obj} がありません"));
            }
            if !self
                .members
                .iter()
                .any(|m| m.object == obj && m.relative_path == rel)
            {
                self.input.diagnostic(
                    "member-not-observable",
                    obj,
                    "観測名が保存候補にない．除外・隠し・保存元の型や生成条件を確認",
                );
            }
        }
        self.register_saturation_reps()?;

        // Checkout/未知コードは有限の追跡pathだけを変更する．全filesystemは列挙しない．
        Ok(())
    }
    /// 同じjob・同じpathには同じ変数を返し，別jobのworkspaceは分離する．
    fn file(&mut self, j: usize, path: &str) -> String {
        // 同じjob/pathの再参照なら既存の状態変数を返し，読み書きの相関を保持する．
        if let Some(name) = self.files.get(&(j, path.into())) {
            return name.clone();
        }
        // job添字を記号へ含め，同じpathでも別jobのworkspaceは共有しない．
        let name = format!("file_j{j}_{}", atom(path));
        self.ts.boolean(&name, false, path);
        self.ts.boolean(&format!("{name}_shared"), false, path);
        self.ts.boolean(&format!("{name}_untrusted"), false, path);
        self.files.insert((j, path.into()), name.clone());
        name
    }
    // 保存元job/step，識別情報，保存方式を呼出し箇所で明示する．
    #[allow(clippy::too_many_arguments)]
    fn object(
        &mut self,
        j: usize,
        s: usize,
        name: &str,
        path: &str,
        patterns: &[String],
        cache: bool,
        version: Option<String>,
        post: bool,
    ) {
        // 保存操作ごとに共有物IDを割り当て，nameが一致するだけの別objectを区別する．
        let id = format!("object_{}", self.objects.len());
        self.ts
            .boolean(&id, false, &self.input.jobs[j].steps[s].source);
        self.ts.boolean(
            &format!("{id}_untrusted"),
            false,
            &self.input.jobs[j].steps[s].source,
        );
        if post {
            self.ts.boolean(
                &format!("{id}_armed"),
                false,
                "combined Cache post-save registration",
            );
        }
        if cache {
            self.ts.defines.insert(
                format!("{id}_version"),
                if self.input.jobs[j].steps[s].operations.iter().any(
                    |op| matches!(op, Operation::Cache { key, internal: true, .. } if key == name),
                ) {
                    format!("version_j{j}_s{s}_{}", atom(name))
                } else {
                    format!("version_j{j}_s{s}")
                },
            );
            self.ts.declare(
                &format!("{id}_epoch"),
                "VAR",
                &format!("0..{}", self.cache_epoch_domain()),
                Some("0"),
                "Cache保存時刻",
            );
        }
        self.objects.push(SharedObject {
            id,
            job: Some(j),
            step: Some(s),
            name: name.into(),
            path: path.into(),
            patterns: patterns.to_vec(),
            // version 入力列は宣言 step の Cache 操作から取る（解決前のみ比べる。CPS-2）。
            cache_version_paths: self.cache_path_list(j, s, path).unwrap_or_default(),
            cache,
            version,
            post,
            include_hidden_files: self.input.jobs[j].steps[s].operations.iter().any(|op| {
                matches!(
                    op,
                    Operation::Upload {
                        include_hidden_files: true,
                        ..
                    }
                )
            }),
            saturation_rep: false,
            initial: false,
            inventory_id: None,
            merge: None,
        });
    }
    /// epoch 宣言域の上限: Cache save 操作を宣言する step 数に、初期 remote Cache 在庫の数を足す。
    /// 在庫 epoch は宣言保存の epoch より小さい値を割り当てるので、宣言域を保存 clock 単独で
    /// 上限付けしない（レビュー判断 D2）。操作ベースであり飽和代表 object の登録数に依存しない
    /// ことは従来どおり（定義A.19の4 C4の前提）。在庫が空なら従来の値と一致する。
    fn cache_epoch_domain(&self) -> usize {
        self.input
            .jobs
            .iter()
            .flat_map(|j| j.steps.iter())
            .flat_map(|s| s.operations.iter())
            .filter(|op| matches!(op, Operation::Cache { save: true, .. }))
            .count()
            + self.restrictions.cache_inventory.len()
    }
    /// 同じjobの同じ未知式を共有Booleanとして保持し，未対応診断を付ける．
    fn unknown(&mut self, j: usize, raw: &str) -> String {
        // 同じjobの同じ未知式は同じFROZENVARへ戻し，参照するたびに抽選し直さない．
        let name = format!("unknown_j{j}_{}", atom(raw));
        self.ts.frozen(&name, "boolean", raw);
        self.input.diagnostic(
            "expression",
            &self.input.jobs[j].id.clone(),
            &format!("未移植式をBooleanの未知条件として保持: {raw}"),
        );
        name
    }
    /// 対応contextを，外部条件の記号または導出式へ結び付ける．
    fn reference(&mut self, j: usize, value: &str) -> Option<String> {
        // jobの所属runを取り出し，その実行で共有するevent・branch等を参照する．
        let r = self.input.jobs[j].run;
        let up = self.up[r];
        if let Some(name) = value.strip_prefix("inputs.")
            && self.input.workflows[r].boolean_inputs.contains(name)
        {
            let symbol = format!("input_r{r}_{}", atom(name));
            if !self.ts.variables.contains_key(&symbol) {
                self.boolean_condition(
                    &format!("inputs.{name}"),
                    &symbol,
                    None,
                    &format!("run{r}"),
                );
                let dispatch = self.literal("workflow_dispatch");
                let call = self.literal("workflow_call");
                self.ts.initial.push(format!(
                    "!(event_r{r} in {{{dispatch}, {call}}}) -> !{symbol}"
                ));
            }
            return Some(symbol);
        }
        if self.up_candidates[r].len() > 1
            && [
                "github.event.workflow_run.event",
                "github.event.workflow_run.head_branch",
                "github.event.workflow_run.conclusion",
            ]
            .contains(&value)
        {
            let mut cases = Vec::new();
            for u in self.up_candidates[r].clone() {
                let actual = match value {
                    "github.event.workflow_run.event" => format!("event_r{u}"),
                    "github.event.workflow_run.head_branch" => format!("head_branch_r{u}"),
                    _ => format!(
                        "case {} : {}; {} : {}; TRUE : {}; esac",
                        or(self.input.workflows[u]
                            .jobs
                            .iter()
                            .map(|i| format!("{} = cancelled", pc(*i)))),
                        atom("cancelled"),
                        self.upstream_failure(u),
                        atom("failure"),
                        atom("success")
                    ),
                };
                cases.push(format!("upstream_r{r} = {u} : {actual};"));
            }
            return Some(format!(
                "case event_r{r} != {} : {}; {} TRUE : {}; esac",
                atom("workflow_run"),
                atom(""),
                cases.join(" "),
                atom("")
            ));
        }
        if let Some(key) = value.strip_prefix("env.") {
            let overrides = self
                .evaluating_step
                .and_then(|s| self.input.jobs[j].steps[s].env_overrides.get(key))
                .is_some();
            if !overrides {
                if let Some(slot) = self.dynamic_env.get(&(j, key.into())) {
                    return Some(slot.clone());
                }
            }
            let env = self
                .evaluating_step
                .and_then(|s| self.input.jobs[j].steps[s].env.get(key))
                .or(self.input.jobs[j].env.get(key))
                .cloned();
            if let Some(v) = env {
                if v.contains("${{") {
                    return None;
                }
                return Some(self.literal(&v));
            }
        }
        if let Some(key) = value.strip_prefix("matrix.") {
            if let Some(v) = self.input.jobs[j].matrix.get(key).cloned() {
                return Some(self.literal(&v));
            }
        }
        if let Some(rest) = value.strip_prefix("steps.") {
            let job = &self.input.jobs[j];
            let owner = |id: &str| {
                // Composite展開が記録した参照元だけを特例とし，利用者のindexNは
                // 通常の明示IDとして扱う．参照元は評価中のstepに束縛する．
                if let Some(site) = self.evaluating_step
                    && let Some(n) = job.steps.get(site).and_then(|t| t.private_guard_owner)
                    && n < site
                    && job.steps[n].id == id
                {
                    return Some(n);
                }
                job.named_step(id, self.evaluating_step)
            };
            if let Some((id, key)) = rest.split_once(".outputs.")
                && let Some(s) = owner(id)
            {
                if let Some(slot) = self.slots.get(&(j, s, key.into())) {
                    return Some(slot.clone());
                }
                if key == "cache-hit"
                    && job.steps[s]
                        .operations
                        .iter()
                        .any(|op| matches!(op, Operation::Cache { .. }))
                {
                    return Some(format!("cache_hit_j{j}_s{s}"));
                }
            }
            for suffix in ["outcome", "conclusion"] {
                if let Some(id) = rest.strip_suffix(&format!(".{suffix}"))
                    && let Some(s) = owner(id)
                {
                    return Some(format!("{suffix}_j{j}_s{s}"));
                }
            }
        }
        if let Some(rest) = value.strip_prefix("needs.") {
            if let Some(id) = rest.strip_suffix(".result")
                && !id.contains('.')
                && self.input.jobs[j].needs.iter().any(|name| name == id)
            {
                // Direct needs are evaluated only after the prerequisite terminates.
                // Do not infer an aggregate result for expanded matrix jobs.
                let owner = self.input.jobs.iter().position(|job| {
                    job.run == r
                        && job.id == id
                        && job.original_id == id
                        && job.matrix.is_empty()
                        && job.matrix_conditions.is_empty()
                        && job.call_completion.is_none()
                })?;
                let state = pc(owner);
                let success = self.job_success_for_needs(owner);
                return Some(format!(
                    "case {success} : {}; {state} = failed : {}; {state} = cancelled : {}; {state} = skipped : {}; TRUE : {}; esac",
                    self.literal("success"),
                    self.literal("failure"),
                    self.literal("cancelled"),
                    self.literal("skipped"),
                    self.literal("")
                ));
            }
            if let Some((id, key)) = rest.split_once(".outputs.") {
                let owner = self.input.jobs.iter().position(|n| {
                    n.run == r && n.id == id && self.input.jobs[j].needs.contains(&n.id)
                });
                if let Some(owner) = owner {
                    if let Some(raw) = self.input.jobs[owner].outputs.get(key).cloned() {
                        if let Some(value) = expression::literal_template(&raw) {
                            if value.is_empty() {
                                return Some(self.literal(""));
                            }
                            return Some(format!(
                                "case literal_output_started_j{owner} : {}; TRUE : {}; esac",
                                self.literal(&value),
                                self.literal("")
                            ));
                        }
                        let old = self.evaluating_step.take();
                        let result = self.string_expr(owner, &expression::parse(&raw));
                        self.evaluating_step = old;
                        return Some(result);
                    }
                }
            }
        }
        match value {
            "github.repository" => self.restrictions.github_repository.as_deref().map(atom),
            "github.run_id" => self.restrict(r).github_run_id.as_deref().map(atom),
            "github.server_url" => {
                // 同じ入力の全jobで共有する外部定数．実際のサーバーへは接続しない．
                let symbol = "github_server_url";
                if !self.ts.variables.contains_key(symbol) {
                    let values = self
                        .scalars
                        .iter()
                        .filter(|v| {
                            v.as_str() == programs::OTHER
                                || v.starts_with("https://")
                                || v.starts_with("http://")
                        })
                        .cloned()
                        .collect();
                    let source = self.input.jobs[j].id.clone();
                    self.condition(value, symbol.into(), values, source.clone(), false);
                    self.input.diagnostic("server-url-domain",&source,"server_url はモデル内のURL候補とその他を表す実行中不変の値．実サービスのURLとの一致は未確認");
                }
                Some(symbol.into())
            }
            "github.event_name" => Some(format!("event_r{r}")),
            "github.event.pull_request.head.repo.fork" => Some(format!("fork_r{r}")),
            "github.event.action" => Some(format!(
                "case activity_r{r} = {} : {}; TRUE : activity_r{r}; esac",
                // activity に none が含まれない場合も，比較用の記号だけを宣言する．
                self.literal("none"),
                atom("")
            )),
            "github.base_ref" => Some(format!(
                "case event_r{r} in {{{}, {}}} : base_branch_r{r}; TRUE : {}; esac",
                atom("pull_request"),
                atom("pull_request_target"),
                atom("")
            )),
            "github.ref" => {
                let mut branches = Vec::new();
                let domain = self
                    .conditions
                    .iter()
                    .find(|c| c.symbol == format!("base_branch_r{r}"))
                    .map(|c| c.domain.clone())
                    .unwrap_or_default();
                for branch in domain {
                    let value = self.literal(&format!("refs/heads/{branch}"));
                    branches.push(format!("base_branch_r{r} = {} : {value};", atom(&branch)));
                }
                // PRのmerge ref番号とtag refは入力YAMLから確定しないので，欠落を診断に残す．
                self.input.diagnostic(
                    "ref-context",
                    &self.input.jobs[j].id.clone(),
                    "github.refはbranch refを導出する．PR merge ref・tag refは未表現",
                );
                Some(format!(
                    "case event_r{r} = {} : {}; {} TRUE : {}; esac",
                    atom("pull_request"),
                    self.literal(programs::OTHER),
                    branches.join(" "),
                    self.literal(programs::OTHER)
                ))
            }
            "github.head_ref" => Some(format!(
                "case event_r{r} in {{{}, {}}} : head_branch_r{r}; TRUE : {}; esac",
                atom("pull_request"),
                atom("pull_request_target"),
                atom("")
            )),
            "github.event.repository.default_branch" => Some(format!("default_branch_r{r}")),
            "runner.os" => Some(format!("runner_os_j{j}")),
            "github.event.workflow_run.event"
            | "github.event.workflow_run.head_branch"
            | "github.event.workflow_run.conclusion"
                if !self.input.workflows[r]
                    .triggers
                    .iter()
                    .any(|trigger| trigger.event == "workflow_run") =>
            {
                // workflow_runイベントがなければ，payloadの欠損を既存の空文字表現へ写す．
                Some(self.literal(""))
            }
            "github.event.workflow_run.event"
            | "github.event.workflow_run.head_branch"
            | "github.event.workflow_run.conclusion"
                if up.is_none()
                    && self.up_candidates[r].is_empty()
                    && self.input.workflows[r].triggers.iter().any(|t| {
                        t.event == "workflow_run" && t.activities.as_slice() == ["completed"]
                    }) =>
            {
                Some(self.external_upstream_reference(r, value))
            }
            "github.event.workflow_run.event" => up.map(|u| {
                format!(
                    "case event_r{r} = {} : event_r{u}; TRUE : {}; esac",
                    atom("workflow_run"),
                    atom("")
                )
            }),
            "github.event.workflow_run.head_branch" => up.map(|u| {
                format!(
                    "case event_r{r} = {} : head_branch_r{u}; TRUE : {}; esac",
                    atom("workflow_run"),
                    atom("")
                )
            }),
            "github.event.workflow_run.conclusion" => up.map(|u| {
                format!(
                    "case event_r{r} != {} : {}; {} : {}; {} : {}; TRUE : {}; esac",
                    atom("workflow_run"),
                    atom(""),
                    or(self.input.workflows[u]
                        .jobs
                        .iter()
                        .map(|i| format!("{} = cancelled", pc(*i)))),
                    atom("cancelled"),
                    self.upstream_failure(u),
                    atom("failure"),
                    atom("success")
                )
            }),
            _ => None,
        }
    }
    fn external_upstream_reference(&mut self, r: usize, reference: &str) -> String {
        // head_branchは既に起動branch filterに使う値なので，参照用に別の候補を作らない．
        let symbol = if reference == "github.event.workflow_run.head_branch" {
            format!("head_branch_r{r}")
        } else {
            let event_symbol = format!("external_upstream_event_r{r}");
            let conclusion_symbol = format!("external_upstream_conclusion_r{r}");
            let (name, symbol, values): (_, _, &[_]) =
                if reference == "github.event.workflow_run.event" {
                    (
                        "external_upstream_event",
                        event_symbol.as_str(),
                        &[
                            "branch_protection_rule",
                            "check_run",
                            "check_suite",
                            "create",
                            "delete",
                            "deployment",
                            "deployment_status",
                            "discussion",
                            "discussion_comment",
                            "fork",
                            "gollum",
                            "image_version",
                            "issue_comment",
                            "issues",
                            "label",
                            "merge_group",
                            "milestone",
                            "page_build",
                            "public",
                            "pull_request",
                            "pull_request_review",
                            "pull_request_review_comment",
                            "pull_request_target",
                            "push",
                            "registry_package",
                            "release",
                            "repository_dispatch",
                            "schedule",
                            "status",
                            "watch",
                            "workflow_dispatch",
                            "workflow_run",
                            "__other_upstream_event__",
                        ],
                    )
                } else {
                    (
                        "external_upstream_conclusion",
                        conclusion_symbol.as_str(),
                        &[
                            "action_required",
                            "cancelled",
                            "failure",
                            "neutral",
                            "skipped",
                            "stale",
                            "success",
                            "timed_out",
                        ],
                    )
                };
            // 同じ外部runを参照するjob間でeventと終了結果を抽選し直さない．
            if !self.ts.variables.contains_key(symbol) {
                self.condition(
                    name,
                    symbol.into(),
                    values.iter().map(|value| (*value).into()).collect(),
                    self.input.workflows[r].id.clone(),
                    false,
                );
            }
            symbol.to_string()
        };
        format!(
            "case event_r{r} = {} : {symbol}; TRUE : {}; esac",
            atom("workflow_run"),
            atom("")
        )
    }
    fn draft_truth(&mut self, j: usize) -> String {
        let r = self.input.jobs[j].run;
        let workflow = &self.input.workflows[r];
        let pr_events: Vec<_> = workflow
            .triggers
            .iter()
            .filter(|trigger| {
                matches!(
                    trigger.event.as_str(),
                    "pull_request" | "pull_request_target" | "pull_request_review"
                )
            })
            .map(|trigger| format!("event_r{r} = {}", atom(&trigger.event)))
            .collect();
        let draft = format!("pr_draft_r{r}");
        if pr_events.is_empty() {
            return b(false);
        }
        if !self.ts.variables.contains_key(&draft) {
            let owner = workflow.id.clone();
            let pr = or(pr_events);
            // 同じrunの全jobでdraftの値を共有し，PR以外の欠損値は偽として扱う．
            self.boolean_condition("pr_draft", &draft, None, &owner);
            self.ts.initial.push(format!("{draft} -> {pr}"));
            // draftを変更するactivityでは，変更後の値だけを候補にする．
            for (activity, value) in [("converted_to_draft", true), ("ready_for_review", false)] {
                let activity = self.literal(activity);
                self.ts.initial.push(format!(
                    "({pr} & activity_r{r} = {activity}) -> ({draft} = {})",
                    b(value)
                ));
            }
        }
        draft
    }
    /// 保存結果や受信ログは参照せず，上流runに固定された文字列とリテラルだけを比較する．
    /// いずれかの候補で観測値が欠ければ従来の未知式に戻す．
    fn observed_head_equals(&self, r: usize, field: &str, literal: &str) -> Option<String> {
        let sources = &self.up_candidates[r];
        if sources.is_empty() || !literal.is_ascii() {
            return None;
        }
        let mut arms = Vec::new();
        for &u in sources {
            let run = self.restrict(u);
            let value = if field.eq_ignore_ascii_case("github.event.workflow_run.head_sha") {
                run.github_head_sha?
            } else if field
                .eq_ignore_ascii_case("github.event.workflow_run.head_repository.full_name")
            {
                run.github_head_repository?
            } else {
                return None;
            };
            let matches = b(value.eq_ignore_ascii_case(literal));
            arms.push(if sources.len() == 1 {
                matches
            } else {
                and([format!("upstream_r{r} = {u}"), matches])
            });
        }
        let wr = format!("event_r{r} = {}", atom("workflow_run"));
        Some(or([
            and([wr.clone(), or(arms)]),
            and([not(&wr), b(literal.is_empty())]),
        ]))
    }

    /// workflow_run の起動元と現在のリポジトリが同じか．リポジトリ名そのものは生成しない．
    /// 上流の選択は取得元の選択と共有し，外部PRかどうかも同じ上流runの値を使う．
    fn same_head_repository(&mut self, r: usize) -> String {
        if !self.input.workflows[r]
            .triggers
            .iter()
            .any(|t| t.event == "workflow_run")
        {
            // workflow_run payloadの欠損は空でないgithub.repositoryと一致しない．
            return b(false);
        }
        let sources = self.up_candidates[r].clone();
        let mut arms = Vec::new();
        for &u in &sources {
            let fixed = self.restrict(u);
            let known_pr = fixed.event.as_deref().map_or_else(
                || {
                    self.input.workflows[u]
                        .triggers
                        .iter()
                        .all(|t| t.event == "pull_request")
                },
                |e| e == "pull_request",
            );
            let local = if let (Some(base), Some(head)) = (
                &self.restrictions.github_repository,
                &fixed.github_head_repository,
            ) {
                b(base.eq_ignore_ascii_case(head))
            } else if known_pr {
                format!("!fork_r{u}")
            } else {
                // push等でfork_rが偽に固定されても，起動元の同一性まで保証しない．
                let other = self.unresolved_head_repository(r, Some(u));
                format!(
                    "case event_r{u} = {} : !fork_r{u}; TRUE : {other}; esac",
                    atom("pull_request")
                )
            };
            arms.push(if sources.len() == 1 {
                local
            } else {
                and([format!("upstream_r{r} = {u}"), local])
            });
        }
        if sources.is_empty() {
            arms.push(self.unresolved_head_repository(r, None));
        }
        and([format!("event_r{r} = {}", atom("workflow_run")), or(arms)])
    }

    fn unresolved_head_repository(&mut self, r: usize, upstream: Option<usize>) -> String {
        // 同じ上流の等値・不等値や別jobでの比較で異なる値を引かない．
        let name = match upstream {
            Some(u) => format!("local_head_r{u}"),
            None => format!("external_local_head_r{r}"),
        };
        let source = self.input.workflows[r].source.clone();
        if !self.ts.variables.contains_key(&name) {
            self.ts.frozen(&name, "boolean", &source);
        }
        self.input.diagnostic(
            "workflow-run-origin-unresolved",
            &source,
            "上流が入力外またはpull_request以外の場合はリポジトリの同一性が未確定",
        );
        name
    }

    /// 式の構文木を再帰的に走査し，SMVのBoolean式または列挙値へ変換する．
    fn expr(&mut self, j: usize, e: &Expr) -> String {
        match e {
            Expr::Bool(v) => b(*v),
            Expr::Text(s) => self.literal(s),
            Expr::Reference(s) => self.reference(j, s).unwrap_or_else(|| self.unknown(j, s)),
            Expr::And(a, c) => {
                let a = self.truth(j, a);
                let c = self.truth(j, c);
                and([a, c])
            }
            Expr::Or(a, c) => {
                let a = self.truth(j, a);
                let c = self.truth(j, c);
                or([a, c])
            }
            Expr::Not(a) => not(&self.truth(j, a)),
            Expr::Equal(a, c, eq) => {
                for (head, here) in [(&**a, &**c), (&**c, &**a)] {
                    if let (Expr::Reference(field), Expr::Text(value)) = (head, here)
                        && let Some(matches) =
                            self.observed_head_equals(self.input.jobs[j].run, field, value)
                    {
                        return if *eq { matches } else { not(&matches) };
                    }
                    if let (Expr::Reference(head), Expr::Reference(here)) = (head, here)
                        && head.eq_ignore_ascii_case(
                            "github.event.workflow_run.head_repository.full_name",
                        )
                        && here.eq_ignore_ascii_case("github.repository")
                    {
                        let local = self.same_head_repository(self.input.jobs[j].run);
                        return if *eq { local } else { not(&local) };
                    }
                }
                // 欠損のnullとBooleanは緩い等値比較で数値になり，null == falseが成立する．
                for (reference, literal) in [(&**a, &**c), (&**c, &**a)] {
                    if let (Expr::Reference(name), Expr::Bool(value)) = (reference, literal) {
                        if name == PR_DRAFT {
                            let draft = self.draft_truth(j);
                            return if value == eq { draft } else { not(&draft) };
                        }
                    }
                }
                if let (Expr::Reference(name), Expr::Text(value)) = (&**a, &**c) {
                    if name == "runner.os" && self.input.jobs[j].runner_os != "Unknown" {
                        return b(self.input.jobs[j].runner_os.eq_ignore_ascii_case(value) == *eq);
                    }
                    if name == "github.event_name"
                        && !self.input.workflows[self.input.jobs[j].run]
                            .triggers
                            .iter()
                            .any(|t| t.event.eq_ignore_ascii_case(value))
                    {
                        return b(!*eq);
                    }
                }
                // 未解決contextの値をBooleanと文字列で比較せず，式全体を未知条件にする．
                if matches!(&**a,Expr::Reference(s) if self.reference(j,s).is_none())
                    || matches!(&**c,Expr::Reference(s) if self.reference(j,s).is_none())
                {
                    return self.unknown(j, &format!("{e:?}"));
                }
                let mut left = self.expr(j, a);
                let mut right = self.expr(j, c);
                let boolean = |expr: &Expr, value: &str, ts: &TransitionSystem| {
                    matches!(
                        expr,
                        Expr::Bool(_)
                            | Expr::Equal(..)
                            | Expr::And(..)
                            | Expr::Or(..)
                            | Expr::Not(_)
                            | Expr::Function(_)
                            | Expr::Unsupported(_)
                    ) || ts
                        .variables
                        .get(value)
                        .is_some_and(|v| v.domain == "boolean")
                };
                let left_bool = boolean(a, &left, &self.ts);
                let right_bool = boolean(c, &right, &self.ts);
                if left_bool != right_bool {
                    // GitHubの混合型の変換は契約外なので，型の違うSMV値を比較しない．
                    return self.unknown(j, &format!("{e:?}"));
                }
                if !left_bool {
                    let mut texts = self.scalars.clone();
                    for condition in &self.conditions {
                        texts.extend(condition.domain.clone());
                    }
                    // github.refはbranch名に接頭辞を付ける．値域の元の名前だけでは
                    // 大文字を含む完全なrefがcasefoldの対象から漏れる．
                    if [&**a, &**c]
                        .iter()
                        .any(|v| matches!(v,Expr::Reference(n) if n=="github.ref"))
                    {
                        let branch = format!("base_branch_r{}", self.input.jobs[j].run);
                        if let Some(domain) = self.conditions.iter().find(|c| c.symbol == branch) {
                            texts.extend(domain.domain.iter().map(|v| format!("refs/heads/{v}")));
                        }
                    }
                    for expr in [&**a, &**c] {
                        if let Expr::Text(text) = expr {
                            texts.insert(text.clone());
                        }
                    }
                    left = self.casefold(j, &left, &texts);
                    right = self.casefold(j, &right, &texts);
                }
                format!("({left} {} {right})", if *eq { "=" } else { "!=" })
            }
            Expr::Function(name) => match name.as_str() {
                "always" => "TRUE".into(),
                "success" if self.evaluating_step.is_none() => {
                    self.job_success_condition(j, &self.direct_needs(j))
                }
                "failure" if self.evaluating_step.is_none() => {
                    let mut visited = BTreeSet::new();
                    self.ancestors(j, &mut visited);
                    self.propagated_failures(visited)
                }
                "success" => and([
                    not(&format!("had_failure_j{j}")),
                    not(&format!("cancelled_j{j}")),
                ]),
                "failure" => format!("had_failure_j{j}"),
                "cancelled" if self.evaluating_step.is_none() => {
                    let mut visited = BTreeSet::new();
                    self.ancestors(j, &mut visited);
                    or(std::iter::once(format!("cancelled_j{j}")).chain(
                        visited
                            .into_iter()
                            .map(|i| format!("{} = cancelled", pc(i))),
                    ))
                }
                "cancelled" => format!("cancelled_j{j}"),
                _ => self.unknown(j, name),
            },
            Expr::Unsupported(s) => self.unknown(j, s),
        }
    }
    /// failure()は直接needsだけでなく，その祖先jobの失敗も参照する．
    fn ancestors(&self, j: usize, visited: &mut BTreeSet<usize>) {
        for name in &self.input.jobs[j].needs {
            if let Some(n) = self
                .input
                .jobs
                .iter()
                .position(|n| n.run == self.input.jobs[j].run && n.id == *name)
            {
                if visited.insert(n) {
                    self.ancestors(n, visited);
                }
            }
        }
    }
    fn literal(&mut self, value: &str) -> String {
        let token = atom(value);
        // 宣言済み定数を使うたびに全状態変数のdomainを走査しない．
        if self.ts.constants.contains(&token) {
            return token;
        }
        if !self.ts.variables.values().any(|v| {
            v.domain
                .split(|c: char| !c.is_ascii_alphanumeric() && c != '_')
                .any(|v| v == token)
        }) {
            self.ts.constants.insert(token.clone());
        }
        token
    }
    // ifは値そのものではなくtruthinessを使う．outputの文字列"false"は空でないためtrueである．
    // GitHub式のASCII文字列比較は大文字小文字を区別しない．Actionのname/path照合とは別の規則である．
    fn casefold(&mut self, j: usize, value: &str, texts: &BTreeSet<String>) -> String {
        let mut cases = Vec::new();
        for text in texts {
            if !text.is_ascii() {
                self.input.diagnostic(
                    "expression-unicode-case",
                    &self.input.jobs[j].id.clone(),
                    "非ASCII文字列のcase比較は完全には対応しない",
                );
                continue;
            }
            let lower = text.to_ascii_lowercase();
            if lower != *text {
                cases.push(format!(
                    "({value}) = {} : {};",
                    self.literal(text),
                    self.literal(&lower)
                ));
            }
        }
        if cases.is_empty() {
            value.into()
        } else {
            format!("case {} TRUE : {value}; esac", cases.join(" "))
        }
    }
    fn truth(&mut self, j: usize, e: &Expr) -> String {
        match e {
            Expr::Text(s) => b(!s.is_empty()),
            Expr::Reference(name) if name == PR_DRAFT => self.draft_truth(j),
            Expr::Reference(_) => {
                let value = self.expr(j, e);
                if self
                    .ts
                    .variables
                    .get(&value)
                    .is_some_and(|v| v.domain == "boolean")
                {
                    value
                } else {
                    format!("({value}) != {}", self.literal(""))
                }
            }
            _ => self.expr(j, e),
        }
    }
    // command fileとenvは文字列であり，Boolean条件をSMVのenumへ明示的に変換する．
    fn string_expr(&mut self, j: usize, e: &Expr) -> String {
        if let Expr::Reference(name) = e
            && name.strip_prefix("inputs.").is_some_and(|key| {
                self.input.workflows[self.input.jobs[j].run]
                    .boolean_inputs
                    .contains(key)
            })
        {
            let r = self.input.jobs[j].run;
            let boolean = self.reference(j, name).unwrap();
            let yes = self.literal("true");
            let no = self.literal("false");
            let empty = self.literal("");
            let dispatch = self.literal("workflow_dispatch");
            let call = self.literal("workflow_call");
            // inputsがないイベントでは，文字列化しても"false"ではなく欠損の空文字になる．
            return format!(
                "case event_r{r} in {{{dispatch}, {call}}} : case {boolean} : {yes}; TRUE : {no}; esac; TRUE : {empty}; esac"
            );
        }
        if let Expr::And(a, c) | Expr::Or(a, c) = e {
            let guard = self.truth(j, a);
            let a = self.string_expr(j, a);
            let c = self.string_expr(j, c);
            return if matches!(e, Expr::And(..)) {
                format!("case {guard} : {c}; TRUE : {a}; esac")
            } else {
                format!("case {guard} : {a}; TRUE : {c}; esac")
            };
        }
        let value = self.expr(j, e);
        let boolean = matches!(
            e,
            Expr::Bool(_)
                | Expr::Equal(..)
                | Expr::Not(_)
                | Expr::Function(_)
                | Expr::Unsupported(_)
        ) || self
            .ts
            .variables
            .get(&value)
            .is_some_and(|v| v.domain == "boolean");
        if boolean {
            format!(
                "case {value} : {}; TRUE : {}; esac",
                self.literal("true"),
                self.literal("false")
            )
        } else {
            value
        }
    }
    fn guard(&mut self, j: usize, raw: &str) -> String {
        self.truth(j, &expression::parse(raw))
    }
    /// job→workflow→repositoryの順に権限を決め，fork PRのwrite制限を重ねる．
    fn privilege(&self, j: usize, scope: &str) -> String {
        self.permission(j, scope, false)
    }

    fn permission(&self, j: usize, scope: &str, read: bool) -> String {
        let job = &self.input.jobs[j];
        let r = job.run;
        let workflow = &self.input.workflows[r];
        // jobに明示permissionsがあればworkflow指定と足し合わせず，job指定で置き換える．
        let p = job.permissions.as_ref().or(workflow.permissions.as_ref());
        let level = match p {
            Some(p) => p
                .get(scope)
                .or(p.get("*"))
                .map(String::as_str)
                .unwrap_or("none"),
            None => "default",
        };
        let right = if job.permission_ceilings.is_empty() {
            if scope == "any-write" {
                match p {
                    Some(p) => b(p.values().any(|v| v == "write")),
                    None => "repository_default_write".into(),
                }
            } else {
                match level {
                    "write" => "TRUE".into(),
                    "read" if read => "TRUE".into(),
                    "default" => "repository_default_write".into(),
                    _ => "FALSE".into(),
                }
            }
        } else {
            let mut policies = vec![p];
            policies.extend(job.permission_ceilings.iter().map(Option::as_ref));
            let access = |key: &str| {
                and(policies.iter().map(|policy| match policy {
                    None => "repository_default_write".into(),
                    Some(values) => {
                        let level = values
                            .get(key)
                            .or(values.get("*"))
                            .map(String::as_str)
                            .unwrap_or("none");
                        b(level == "write" || (read && level == "read"))
                    }
                }))
            };
            if scope == "any-write" {
                let scopes: BTreeSet<_> = policies
                    .iter()
                    .filter_map(|p| *p)
                    .flat_map(|p| p.keys())
                    .map(String::as_str)
                    .chain(["*"])
                    .collect();
                or(scopes.into_iter().map(access))
            } else {
                access(scope)
            }
        };
        // fork PRでwrite token提供が無効なら，YAMLのwrite指定にも制限を重ねる．
        let restricted = and([
            self.merge_event(r),
            format!("fork_r{r}"),
            not("send_write_tokens"),
        ]);
        // fork PRのwrite制限は読取り権限を消さないため，actions読取りの判定をwriteとは分ける．
        if read {
            right
        } else {
            and([right, not(&restricted)])
        }
    }
    pub(super) fn observe_use_site(
        &mut self,
        j: usize,
        kind: &str,
        file: Option<String>,
        guard: String,
        content: Option<ContentUse>,
    ) -> Option<usize> {
        if !self.restrictions.trace_uses {
            return None;
        }
        let step = self.evaluating_step?;
        // site採番はここ1度だけ。内容観測は同じ添字を共有し、read命令ごとの対応をmapへ残す（RC2-C）。
        let index = self.use_sites.len();
        let symbol = format!("observed_use_{index}");
        let privileged_symbol = format!("{symbol}_privileged");
        let privileged_property = format!("no_{privileged_symbol}");
        let privilege_guard = self.privilege(j, "any-write");
        // latchは更新だけを登録するので，観測変数も初期値付きで宣言する．
        let source = self.input.jobs[j].steps[step].source.clone();
        self.ts.boolean(&symbol, false, &source);
        self.ts.boolean(&privileged_symbol, false, &source);
        self.ts.latch(
            &privileged_symbol,
            and([guard.clone(), privilege_guard.clone()]),
        );
        self.ts.properties.insert(
            privileged_property.clone(),
            format!("AG !{privileged_symbol}"),
        );
        self.ts.latch(&symbol, guard);
        let property = format!("no_{symbol}");
        self.ts
            .properties
            .insert(property.clone(), format!("AG !{symbol}"));
        // 内容観測は既存の危険利用guard（untrusted ∧ shared）と別立て。`content_value` は
        // 読取りが成立した状態でだけ file の content を受け，それ以外は自己保持する。
        // 初期値の空文字だけでは利用を成立させない（必ず flag と組で読む）。
        let mut content_flag = None;
        let mut content_value = None;
        if let Some(ContentUse { guard, content }) = content {
            let flag = format!("content_use_{index}");
            let value = format!("content_value_{index}");
            self.ts.boolean(&flag, false, &source);
            self.ts.latch(&flag, guard.clone());
            self.ts.declare(
                &value,
                "VAR",
                &self.scalar_domain(),
                Some(&atom("")),
                &source,
            );
            self.ts.update(&value, guard, content);
            content_flag = Some(flag);
            content_value = Some(value);
        }
        self.use_sites.push(UseSite {
            symbol,
            property,
            job: j,
            step,
            source: self.input.jobs[j].steps[step].source.clone(),
            kind: kind.into(),
            file,
            direct_artifact: None,
            scoped_write: BTreeMap::new(),
            privilege_guard,
            privileged_symbol,
            privileged_property,
            content_flag,
            content_value,
        });
        Some(index)
    }
    fn has_review(&self, r: usize) -> bool {
        self.input.workflows[r]
            .triggers
            .iter()
            .any(|t| t.event == "pull_request_review")
    }
    fn merge_event(&self, r: usize) -> String {
        let pr = format!("event_r{r} = {}", atom("pull_request"));
        if self.has_review(r) {
            or([pr, format!("event_r{r} = {}", atom("pull_request_review"))])
        } else {
            pr
        }
    }
    fn influence(&self, j: usize) -> String {
        let job = &self.input.jobs[j];
        let r = job.run;
        let pr = format!("event_r{r} = {}", atom("pull_request"));
        // forkのレビューイベントで生成処理がPR側の影響を受け得るという仮定．
        let pr = if self.has_review(r) {
            or([
                pr,
                and([
                    format!("event_r{r} = {}", atom("pull_request_review")),
                    format!("fork_r{r}"),
                ]),
            ])
        } else {
            pr
        };
        if !self.restrictions.assume_pr_merge_checkout
            || !job.steps.iter().any(|s| s.pr_merge_checkout)
        {
            return pr;
        }
        // 成功履歴を参照し，未実行・失敗・他jobから影響を作らない．既存のPR規則は保つ．
        let finished = or(job
            .steps
            .iter()
            .enumerate()
            .filter(|(_, s)| s.pr_merge_checkout)
            .map(|(s, _)| format!("outcome_j{j}_s{s} = {}", atom("success"))));
        or([
            pr,
            and([
                format!("event_r{r} = {}", atom("pull_request_target")),
                format!("fork_r{r}"),
                finished,
            ]),
        ])
    }
    /// 宣言イベントの候補ごとに，branch・activity・上流完了を結合する．
    fn trigger(&mut self, r: usize) -> String {
        let w = self.input.workflows[r].clone();
        // 複数onイベントをそれぞれ条件式にし，どれか1つが成立すれば起動候補にする．
        let mut guards = vec![];
        for t in &w.triggers {
            let mut parts = vec![format!("event_r{r} = {}", atom(&t.event))];
            let branch_run = if t.event == "workflow_run" {
                self.up[r].unwrap_or(r)
            } else {
                r
            };
            if !t.branches.is_empty() {
                let name = if t.event == "workflow_run" {
                    "head_branch"
                } else {
                    "base_branch"
                };
                let domain = self
                    .conditions
                    .iter()
                    .find(|c| c.owner == format!("run{branch_run}") && c.name == name)
                    .map(|c| c.domain.clone())
                    .unwrap_or_default();
                if domain
                    .iter()
                    .any(|v| filters::branch_filter(&t.branches, v).is_none())
                {
                    let unknown = format!("branch_filter_r{r}_{}", atom(&t.event));
                    self.ts.frozen(&unknown, "boolean", "未対応branch filter");
                    parts.push(unknown);
                } else {
                    parts.push(or(domain
                        .iter()
                        .filter(|v| filters::branch_filter(&t.branches, v) == Some(true))
                        .map(|v| format!("{name}_r{branch_run} = {}", atom(v)))));
                }
            }
            if !t.activities.is_empty() {
                parts.push(or(t
                    .activities
                    .iter()
                    .map(|a| format!("activity_r{r} = {}", atom(a)))));
            }
            if t.event == "workflow_run" && r != 0 {
                // 後続workflow_runは，上流名が一致するrunの全job完了を待つ．
                if let Some(up) = self.up[r] {
                    if !t.upstream_names.contains(&self.input.workflows[up].name) {
                        parts.push("FALSE".into());
                    }
                    parts.push(and(self.input.workflows[up]
                        .jobs
                        .iter()
                        .map(|j| finished(*j))));
                    parts.push(format!("workflow_present_r{r}"));
                    parts.push(format!("activity_r{r} = {}", self.literal("completed")));
                } else if self.up_candidates[r].len() > 1 {
                    parts.push(or(self.up_candidates[r]
                        .iter()
                        .filter(|u| t.upstream_names.contains(&self.input.workflows[**u].name))
                        .map(|u| {
                            and([
                                format!("upstream_r{r} = {u}"),
                                and(self.input.workflows[*u].jobs.iter().map(|j| finished(*j))),
                            ])
                        })));
                    parts.push(format!("workflow_present_r{r}"));
                    parts.push(format!("activity_r{r} = {}", self.literal("completed")));
                } else {
                    parts.push(format!("workflow_present_r{r}"));
                    // 入力外の完了runで起動する候補は残し，未表現の在庫は診断に留める．
                    parts.push(format!("activity_r{r} = {}", self.literal("completed")));
                }
            }
            guards.push(and(parts));
        }
        or(guards)
    }
    fn files_under(&self, j: usize, path: &str) -> Vec<(String, String)> {
        self.files
            .iter()
            // 保存元または復元先の領域に含まれる，同じjobの追跡fileだけを選ぶ．
            // workspace と runner.temp を混ぜると検索 root が "/" になるので，
            // prefix を素朴に連結すると "//" を作って全 file をこぼす（is_within が吸収する）．
            .filter(|((owner, p), _)| *owner == j && artifact_path::is_within(p, path))
            .map(|((_, p), n)| (p.clone(), n.clone()))
            .collect()
    }
    /// 存在するfileを保存する遷移に，objectの存在と未信頼性の更新を追加する．
    // nameだけでなく明示run IDも一致させ，不明selectorを同runへ誤接続しない．
    // groupの固定prefix/suffixだけで非競合を証明できる場合は，未対応の競合制御がpropertyへ影響しない．
    fn check_bounded_concurrency(&mut self) {
        fn disjoint(a: &str, b: &str) -> bool {
            let a = a.to_lowercase();
            let b = b.to_lowercase();
            if !a.contains("${{") && !b.contains("${{") {
                return a != b;
            }
            let ap = a.split("${{").next().unwrap();
            let bp = b.split("${{").next().unwrap();
            let suffix = |s: &str| {
                s.rsplit_once("}}")
                    .map(|(_, x)| x.to_string())
                    .unwrap_or_else(|| s.to_string())
            };
            let sa = suffix(&a);
            let sb = suffix(&b);
            (!ap.starts_with(bp) && !bp.starts_with(ap))
                || (!sa.ends_with(&sb) && !sb.ends_with(&sa))
        }
        for a in 0..self.input.workflows.len() {
            let Some(left) = self.input.workflows[a].concurrency.clone() else {
                continue;
            };
            let left = if self.input.workflows[a].name != self.input.workflows[a].id {
                left.replace("${{ github.workflow }}", &self.input.workflows[a].name)
            } else {
                left
            };
            for b in a + 1..self.input.workflows.len() {
                let Some(right) = self.input.workflows[b].concurrency.clone() else {
                    continue;
                };
                let right = if self.input.workflows[b].name != self.input.workflows[b].id {
                    right.replace("${{ github.workflow }}", &self.input.workflows[b].name)
                } else {
                    right
                };
                if !disjoint(&left, &right) {
                    self.input.diagnostic(
                        "concurrency-overlap",
                        &self.input.workflows[b].source.clone(),
                        "入力runのgroupが競合し得る．待機順・取消条件は厳密には未対応",
                    );
                }
            }
        }
    }
    fn download_source(
        &self,
        r: usize,
        upstream: bool,
        explicit: Option<&str>,
        authenticated: bool,
    ) -> Vec<(usize, Option<String>)> {
        if !authenticated {
            return vec![(r, None)];
        }
        if upstream {
            if let Some(u) = self.up[r] {
                return vec![(u, None)];
            }
            return self.up_candidates[r]
                .iter()
                .map(|u| (*u, Some(format!("upstream_r{r} = {u}"))))
                .collect();
        }
        match explicit {
            None => vec![(r, None)],
            Some(id) => self
                .input
                .workflows
                .iter()
                .position(|w| w.id == id)
                .map(|u| vec![(u, None)])
                .unwrap_or_default(),
        }
    }
    fn artifact_candidates(
        &self,
        j: usize,
        s: usize,
        name: &str,
        source: &[(usize, Option<String>)],
    ) -> Vec<(usize, SharedObject, Option<String>)> {
        let selected = expression::ArtifactOutput::parse(name)
            .and_then(|t| self.selector_output(j, s, t.slot).map(|slot| (t, slot)));
        self.objects
            .iter()
            .enumerate()
            .filter(|(_, obj)| !obj.cache)
            .filter_map(|(index, obj)| {
                let (_, selection) = source
                    .iter()
                    .find(|(run, _)| self.object_run(obj) == Some(*run))?;
                let combine = |name: Option<String>| match (name, selection.clone()) {
                    (Some(a), Some(b)) => Some(and([a, b])),
                    (a, b) => a.or(b),
                };
                if let Some((template, slot)) = selected {
                    // Action入力は公式の getInput と同じ文字集合で前後を除く（U+0085 は残り U+FEFF は
                    // 落ちる）．空名・未列挙値は名前付き取得に含めない．
                    let guards = self
                        .scalars
                        .iter()
                        .filter_map(|value| {
                            let requested = template.render(value);
                            if value.as_str() == programs::OTHER || requested.is_empty() {
                                return None;
                            }
                            Some(symbolic::guard(
                                format!("{slot} = {}", atom(value)),
                                self.names.equal(&requested, &obj.name)?,
                            ))
                        })
                        .collect::<Vec<_>>();
                    if !guards.is_empty() {
                        return Some((index + 1, obj.clone(), combine(Some(or(guards)))));
                    }
                    return None;
                }
                if name.contains("${{") {
                    return None;
                }
                let cond = self.names.equal(name, &obj.name)?;
                Some((
                    index + 1,
                    obj.clone(),
                    combine((cond != "TRUE").then_some(cond)),
                ))
            })
            .collect()
    }
    /// 候補集合の取得（`pattern`・全件・閉じた `artifact-ids`）で一致する保存物を列挙する。
    /// 名前の照合は `crate::artifact_name`（Minimatch の部分集合）。ファイル用の
    /// `artifact_path::selects` は implicitDescendants を持つため名前には使わない。
    /// IDs は名前の照合をせず、取得 step `(j, s)` から見て同じ job の該当 upload step が作った
    /// object だけを残す（server 採番の数値 ID はモデルへ写さない）。
    ///
    /// 数値 ID を写さない妥当性は、固定 v8.0.2 と @actions/artifact@6.3.1 の経路が数値を
    /// 次の3つにしか使わないことで支える（`src/download-artifact.ts` L126-133、L189-194、
    /// `lib/internal/find/list-artifacts.js` の `filterLatest`）:
    ///   (1) `listArtifacts({latest: true})` の一覧を `artifactIds.includes(artifact.id)` で絞る
    ///       → 必要なのは token と object の対応だけで、値の大小や形式は効かない。
    ///   (2) `filterLatest` が id 降並べ＋name 別1件で同名を落とす → 新版が勝つ関係は
    ///       既存の overwrite 機構（旧 object の id を FALSE にする）が同じ結果を作る。
    ///   (3) `downloadArtifact(artifact.id)` の実体取得 → 内容・member 構成は object 側が持つ。
    /// 逆に数値の並び順そのものは、(2) の name dedup で1件の取得先に同名が2件届かないため
    /// file 状態を決めない（上の復元 arm で確認する）。
    /// 返す guard は取得元 run の選択条件だけで、件数（1件か複数件か）は呼び出し側が決める。
    fn collection_candidates(
        &self,
        j: usize,
        s: usize,
        selector: &ArtifactCollection,
        source: &[(usize, Option<String>)],
    ) -> Vec<(usize, SharedObject, Option<String>)> {
        self.objects
            .iter()
            .enumerate()
            .filter(|(_, obj)| !obj.cache)
            .filter_map(|(index, obj)| {
                let (_, selection) = source
                    .iter()
                    .find(|(run, _)| self.object_run(obj) == Some(*run))?;
                let (matched, extra) = match selector {
                    ArtifactCollection::All => (true, None),
                    // parser が未移植構文を診断して弾いたので、None は一致させない（推測で選ばない）。
                    ArtifactCollection::Pattern { pattern } => (
                        artifact_name::matches(pattern, &obj.name).unwrap_or(false),
                        None,
                    ),
                    // 同じ upload step が作った object かどうか。`source` の run 絞込みは既に
                    // 通っているので、別 run を指す取得ではここで候補が消える。
                    ArtifactCollection::Ids {
                        steps,
                        single_token,
                        fallback_pattern,
                    } => {
                        let owners = ids_upload_owners(&self.input, j, s, steps);
                        if owners
                            .iter()
                            .any(|owner| obj.job == Some(j) && obj.step == Some(*owner))
                        {
                            (true, None)
                        } else if *single_token {
                            // 単一 token が空文字に展開される入力は全体が空になるので、公式は IDs 経路に
                            // 入らず一覧経路へ落ちる（L61）。そのときだけ参照先以外の object も候補に加える
                            // が、一覧経路では併記された pattern が効くので（L157-164）、pattern があれば
                            // 名前の一致する object だけに絞る。カンマが残る入力は展開後も空でないので
                            // 一覧経路に落ちず、throw 側になる（L109-111）。
                            let filtered_by_pattern = match fallback_pattern {
                                Some(pattern) => {
                                    artifact_name::matches(pattern, &obj.name).unwrap_or(false)
                                }
                                None => true,
                            };
                            if filtered_by_pattern {
                                (true, Some(not(&self.ids_output_issued(j, s, steps))))
                            } else {
                                (false, None)
                            }
                        } else {
                            (false, None)
                        }
                    }
                };
                matched.then(|| {
                    let selection = match (selection.clone(), extra) {
                        (Some(guard), Some(extra)) => Some(and([guard, extra])),
                        (None, Some(extra)) => Some(extra),
                        (guard, None) => guard,
                    };
                    (index + 1, obj.clone(), selection)
                })
            })
            .collect()
    }
    /// `artifact-ids` の参照が指す upload step が `artifact-id` 出力を設定したか。原本では
    /// `setOutput('artifact-id', uploadResponse.id)` が `uploadArtifact` の成功直後にだけ走る
    /// （upload-artifact v7.0.2 dist/upload/index.js L130597）ので、「member を持つ artifact を
    /// 保存した」ときと同等。overwrite で object が FALSE になっても出力は残り、skip や
    /// files 0 件の ignore では出力自体が未設定なので、object の現在値では代用できない。
    fn ids_output_issued(&self, j: usize, s: usize, steps: &[String]) -> String {
        or(ids_upload_owners(&self.input, j, s, steps)
            .into_iter()
            .map(|owner| format!("artifact_id_issued_j{j}_s{owner}")))
    }
    fn selector_output(&self, j: usize, s: usize, template: &str) -> Option<&String> {
        let (id, key) = expression::step_output_template(template)?;
        // selectorには同じjobの先行stepが残した値だけを使う．
        let owner = self.input.jobs[j].named_step(id, Some(s))?;
        self.slots.get(&(j, owner, key.into()))
    }
    /// 候補列挙用の静的判定: step `(j, s)` の Download が obj を取得し得るか。
    /// 取得側（`artifact_candidates`・`collection_candidates`）の選択規則をそのまま鏡写しにする
    /// （第3回レビュー P1: ステップ出力を経た動的名で候補だけ消え、固定名と非対称だった。
    /// v8 の pattern 取得で不一致の `zzz*` が保存候補だけ作っていた것도 取得側とそろえる）。
    /// 条件式ではなく bool を返す（候補の存在可否だけが必要で、guard の合成は取得側が持つ）。
    fn download_may_select(&self, j: usize, s: usize, op: &Operation, obj: &SharedObject) -> bool {
        let Operation::Download {
            collection, name, ..
        } = op
        else {
            return false;
        };
        if let Some(selector) = collection {
            return match selector {
                ArtifactCollection::All => true,
                // 取得側と同じく部分一致で絞り、移植外（None）は一致させない。
                ArtifactCollection::Pattern { pattern } => {
                    artifact_name::matches(pattern, &obj.name).unwrap_or(false)
                }
                ArtifactCollection::Ids {
                    steps,
                    single_token,
                    fallback_pattern,
                } => {
                    let owners = ids_upload_owners(&self.input, j, s, steps);
                    owners
                        .iter()
                        .any(|owner| obj.job == Some(j) && obj.step == Some(*owner))
                        || (*single_token
                            && match fallback_pattern {
                                Some(pattern) => {
                                    artifact_name::matches(pattern, &obj.name).unwrap_or(false)
                                }
                                None => true,
                            })
                }
            };
        }
        if let Some(template) = expression::ArtifactOutput::parse(name)
            && self.selector_output(j, s, template.slot).is_some()
        {
            // 取得側は「step 出力の取り得る scalar 値 == obj.name」で named 取得を選ぶ
            // （artifact_candidates の guards と同じ述語）。その値域が空でなければ候補を立てる。
            return self.scalars.iter().any(|value| {
                let requested = template.render(value);
                value.as_str() != programs::OTHER
                    && !requested.is_empty()
                    && self.names.equal(&requested, &obj.name).is_some()
            });
        }
        if name.contains("${{") {
            // 解決不能な step 出力参照は取得側も一致させない（推測で選ばない）。
            return false;
        }
        name.is_empty() || self.names.equal(name, &obj.name).is_some()
    }
    fn cache_primary_key_source(
        &self,
        j: usize,
        s: usize,
        template: &str,
    ) -> Option<(usize, &str)> {
        let (id, output) = expression::step_output_template(template)?;
        if output != "cache-primary-key" {
            return None;
        }
        let owner = self.input.jobs[j].named_step(id, Some(s))?;
        let [
            Operation::Cache {
                key,
                restore: true,
                save: false,
                ..
            },
        ] = self.input.jobs[j].steps[owner].operations.as_slice()
        else {
            return None;
        };
        // shortcut: 主キーが静的に確定するrestoreだけを扱い，動的キーには既存の診断を残す．
        let key = key.trim();
        (!key.is_empty() && !key.contains("${{")).then_some((owner, key))
    }
    fn save_selectors(&self, j: usize, s: usize, selector: &str) -> Vec<(String, Option<String>)> {
        self.output_candidates(j, s, selector, None)
    }
    fn artifact_save_selectors(
        &self,
        j: usize,
        s: usize,
        name: &str,
    ) -> Vec<(String, Option<String>)> {
        let t = expression::ArtifactOutput::parse(name);
        self.output_candidates(j, s, t.map_or(name, |t| t.slot), t)
    }
    fn output_candidates(
        &self,
        j: usize,
        s: usize,
        selector: &str,
        template: Option<expression::ArtifactOutput<'_>>,
    ) -> Vec<(String, Option<String>)> {
        fn literals(
            items: &[shell::Instruction],
            key: &str,
            values: &mut BTreeSet<String>,
            artifact: Option<expression::ArtifactOutput<'_>>,
        ) {
            for item in items {
                match item {
                    shell::Instruction::Output {
                        key: written,
                        value,
                    } if written == key => {
                        let text = match value {
                            shell::Value::Literal(s) => s,
                            shell::Value::Template(_) if artifact.is_some() => {
                                let Some(text) = value.constant() else {
                                    continue;
                                };
                                text
                            }
                            _ => continue,
                        };
                        if text != programs::OTHER
                            && (artifact.is_some_and(|t| t.decorated())
                                || !crate::parser::official_trim(text).is_empty())
                        {
                            values.insert(text.to_owned());
                        }
                    }
                    shell::Instruction::Branch { yes, no, .. } => {
                        literals(yes, key, values, artifact);
                        literals(no, key, values, artifact);
                    }
                    _ => {}
                }
            }
        }
        let Some((id, key)) = expression::step_output_template(selector) else {
            return vec![(selector.into(), None)];
        };
        let Some(owner) = self.input.jobs[j].named_step(id, Some(s)) else {
            return vec![];
        };
        let Some(slot) = self.slots.get(&(j, owner, key.into())) else {
            return vec![];
        };
        let [Operation::Program { program }] =
            self.input.jobs[j].steps[owner].operations.as_slice()
        else {
            return vec![];
        };
        let mut values = BTreeSet::new();
        literals(&program.instructions, key, &mut values, template);
        if template.is_some_and(|t| t.decorated()) {
            // 未発行時はslotの初期値．固定部があるため空文字を有効な結合にできる．
            values.insert(String::new());
        }
        let mut names: BTreeMap<String, Vec<String>> = BTreeMap::new();
        // 候補は分岐のliteralから集め，実際にoutputへ残った値だけで保存を選ぶ。
        // 展開された name 入力は core.getInput が既定で JavaScript の trim をかけるので、候補名も
        // 同じ文字集合で正規化する（Rust の str::trim とは U+0085 と U+FEFF が逆）。
        for value in values {
            let name = template.map_or_else(
                || crate::parser::official_trim(&value).to_owned(),
                |t| t.render(&value),
            );
            names
                .entry(name)
                .or_default()
                .push(format!("{slot} = {}", atom(&value)));
        }
        names
            .into_iter()
            .map(|(name, guards)| (name, Some(selector_guard(guards))))
            .collect()
    }
    fn artifact_save_candidates(
        &self,
        j: usize,
        s: usize,
        name: &str,
    ) -> Vec<(SharedObject, Option<String>)> {
        let step = &self.input.jobs[j].steps[s];
        if !step.path_cases.is_empty() {
            return step
                .operations
                .iter()
                .enumerate()
                .map(|(i, op)| {
                    let Operation::Upload { paths, .. } = op else {
                        unreachable!("upload path alternatives")
                    };
                    let obj = self
                        .objects
                        .iter()
                        .find(|o| {
                            !o.cache
                                && o.job == Some(j)
                                && o.step == Some(s)
                                && o.name == name
                                && o.patterns == *paths
                        })
                        .expect("path候補ごとの保存物");
                    (obj.clone(), Some(path_case(j, s, i)))
                })
                .collect();
        }
        self.artifact_save_selectors(j, s, name)
            .into_iter()
            .map(|(name, selection)| {
                let object = self
                    .objects
                    .iter()
                    .find(|o| !o.cache && o.job == Some(j) && o.step == Some(s) && o.name == name)
                    .expect("登録済みArtifact候補");
                (object.clone(), selection)
            })
            .collect()
    }
    fn cache_save_count(&self) -> usize {
        // 同じstepのキー候補は排他的なので，保存時刻の上限はstepの数で足りる．
        self.objects
            .iter()
            // C4(b): 飽和代表は cache_clock を消費させず，宣言保存のみの上限と一致させる．
            // 初期 remote Cache 在庫も保存 clock を消費しないので同じ扱いにする．
            .filter(|o| o.cache && !o.saturation_rep && !o.initial)
            .filter_map(|o| Some((o.job?, o.step?)))
            .collect::<BTreeSet<_>>()
            .len()
    }
    fn object_files(&self, obj: &SharedObject) -> Vec<(String, String)> {
        // 宣言 object 専用の経路．初期 remote Cache 在庫は member を入力から直接登録するため
        // ここへ来ない．将来の誤配線を空候補で黙らせず，呼び出し側で initial を除外している．
        let Some(owner) = obj.job else {
            debug_assert!(obj.initial, "宣言 object は job を持つ");
            return Vec::new();
        };
        self.files_under(owner, &obj.path)
            .into_iter()
            .filter(|(p, _)| Self::selects_file(obj, p))
            .collect()
    }

    /// 検索 root 以下のパスについて，追跡候補と実際の保存に同じ選択規則を使う．
    fn selects_file(obj: &SharedObject, path: &str) -> bool {
        Self::file_selection(obj, path).unwrap_or(true)
    }
    fn file_selection(obj: &SharedObject, path: &str) -> Option<bool> {
        // 複数 Cache path は tar の再帰保存．未対応構文の診断は parser 側に任せる．
        if obj.cache {
            return artifact_path::cache_selects(&obj.patterns, path);
        }
        // 復元先から逆引きした名前でも，実際に探索する範囲だけを調べる．
        if !obj.include_hidden_files && artifact_path::hidden_on_walk(&obj.patterns, path) {
            return Some(false);
        }
        artifact_path::selects(&obj.patterns, path)
    }
    fn cache_others(&self, owner: usize, obj: &SharedObject) -> Vec<String> {
        [true, false]
            .into_iter()
            .filter_map(|workspace| {
                self.cache_residuals
                    .get(&(owner, obj.patterns.clone(), workspace))
                    .cloned()
            })
            .collect()
    }
    // 保存，削除，ID発行，空集合判定が同じ式を使う．具体名は workspace に登録済み．
    fn file_candidates(&self, owner: usize, obj: &SharedObject) -> Vec<String> {
        let mut present: Vec<_> = self.object_files(obj).into_iter().map(|(_, n)| n).collect();
        if obj.cache {
            present.extend(self.cache_others(owner, obj));
        }
        if !obj.cache {
            for workspace in [true, false] {
                if let Some(other) = self
                    .residuals
                    .get(&snapshots::residual_key(owner, obj, workspace))
                {
                    present.push(other.clone());
                }
            }
        }
        present
    }
    fn save_present(&self, owner: usize, obj: &SharedObject) -> String {
        let mut present = self.file_candidates(owner, obj);
        if obj.cache {
            present.extend(self.selected_directories(owner, obj).cloned());
        }
        let found = or(present);
        match self.selector_errors.get(&obj.id) {
            Some(error) => and([not(error), found]),
            None => found,
        }
    }
    fn save(&mut self, obj: &SharedObject, guard: String) {
        // save は宣言操作の object だけへ配線する．初期 remote Cache 在庫は現行 workflow が
        // 保存する対象ではないので，作成 job を持たない（レビュー不変条件 I1）。
        let owner = obj.job.expect("save される object は宣言操作の job を持つ");
        // 保存元pathそのものと配下の追跡fileを集め，少なくとも1つ存在することを要求する．
        let files = self.object_files(obj);
        let exists = self.save_present(owner, obj);
        let mut requirements = vec![guard, exists, not(&obj.id)];
        // Cache保存にはmode，既存entryとの衝突，保存clock上限を追加する．
        if obj.cache {
            requirements.push(self.cache_mode(owner, true));
            // 同じscope/key/versionの既存Cacheがあれば，別の保存操作でも内容を上書きしない．
            let collisions = or(self
                .objects
                .iter()
                // C5 変種(i)（定義A.19の2）: 飽和代表を除外して併存を許し，A2 非上書きは宣言 object
                // 間の対のみ保持する．初期 remote Cache 在庫は「実行開始時点で既に存在する entry」
                // そのものなので，衝突ゲートへ残して上書き保存を抑止する．
                .filter(|other| {
                    other.cache
                        && !other.saturation_rep
                        && other.id != obj.id
                        && other.name == obj.name
                    // version 入力列（解決前の生列）が静的に違う宣言保存同士は version が一致し得ないので、
                    // 上書き衝突に数えない（getCacheVersion の根拠＝上記 CPS-2）。初期在庫・飽和代表は
                    // 列を unknown（空）として扱うので比較せず、衝突ゲートへ残す（従来の抑止は変えない）。
                })
                .filter_map(|other| {
                    let equal = self
                        .names
                        .paths(&other.cache_version_paths, &obj.cache_version_paths)?;
                    Some(symbolic::guard(
                        and([
                            other.id.clone(),
                            format!(
                                "({}) = ({})",
                                self.object_scope_expr(other),
                                self.object_scope_expr(obj)
                            ),
                            format!("{}_version = {}_version", other.id, obj.id),
                        ]),
                        equal,
                    ))
                }));
            requirements.push(not(&collisions));
            let bound = self.cache_save_count();
            requirements.push(format!("cache_clock < {bound}"));
        }
        let mut effect = and(requirements);
        // 保存ごとの衝突条件を全epoch分コピーしない．候補の順位付けとは独立．
        if obj.cache && self.restrictions.share_cache_save_guards {
            let symbol = format!("cache_save_guard_{}", self.ts.defines.len());
            let previous = self.ts.defines.insert(symbol.clone(), effect);
            debug_assert!(previous.is_none());
            effect = symbol;
        }
        if obj.cache {
            // 保存成功時だけepochを付け，後のprefix候補選択で新旧を比較できるようにする．
            // cache_clock + 1 をそのまま割り当てると，NuSMV 2.6.0のBMCが合成ガード下で
            // 宣言ドメイン最大+1の値を静的に評価し "cannot assign value" 警告を出す
            // (宣言幅を広げても警告値がずれるだけで消えない)．ガードは既に
            // cache_clock < bound を含むため，vごとに cache_clock = v : v + 1 へ
            // 列挙する．宣言ドメイン全体で元の式と逐点的に同一であり，
            // 到達集合・単調時計意味は不変，宣言文も不変のままで警告が消える．
            // 初期 remote Cache 在庫があるときだけ，その数だけ epoch を読み増す．
            // 在庫 epoch は 1..=在庫数 を使い，宣言保存の epoch はそれより必ず大きくなる
            // （レビュー判断 D2: 最新の候補が勝つ規則を保つ）．
            let bound = self.cache_save_count();
            let offset = self.restrictions.cache_inventory.len();
            for v in 0..bound {
                let arm = and([effect.clone(), format!("cache_clock = {v}")]);
                self.ts.update(
                    &format!("{}_epoch", obj.id),
                    arm.clone(),
                    (v + 1 + offset).to_string(),
                );
                self.ts.update("cache_clock", arm, (v + 1).to_string());
            }
        }
        if obj.cache && self.restrictions.trace_cache_residuals {
            let others = self.cache_others(owner, obj);
            if !others.is_empty() {
                // 保存済みCacheの再作成は不可．実際の保存時にのみ，その直前の値を記録する．
                self.pending_cache_residuals
                    .push((obj.id.clone(), and([effect.clone(), or(others)])));
            }
        }
        if obj.cache
            && self
                .restrictions
                .trace_pr_placement
                .is_some_and(PrPlacement::observes_objects)
            && self
                .restrictions
                .trace_run_pair
                .is_some_and(|[from, _]| self.input.jobs[owner].run == from)
        {
            // Cacheの作成は空ディレクトリだけでも成立する．保存した時点のファイルの有無を凍結する．
            let has_files = format!("{}_has_files", obj.id);
            self.ts.boolean(&has_files, false, &obj.id);
            self.ts.update(
                &has_files,
                effect.clone(),
                or(self.file_candidates(owner, obj)),
            );
        }
        self.ts.latch(&obj.id, effect.clone());
        // 内容のtaintだけでなく，PRが生成過程を制御できることも未信頼性へ含める．
        let origin = or(std::iter::once(self.influence(owner))
            .chain(files.iter().map(|(_, n)| format!("{n}_untrusted"))));
        self.ts.update(
            &format!("{}_untrusted", obj.id),
            effect.clone(),
            origin.clone(),
        );
        self.save_members(&obj.id, &effect, &origin);
        self.ts.latch("untrusted_saved", and([effect, origin]));
    }
    /// 選択された保存物の由来を復元先へ渡し，転送履歴を記録する．
    /// 単一 choice を使う既存経路（Cache の restore と単一 name 取得）はここを通す．
    fn restore(
        &mut self,
        j: usize,
        step: usize,
        path: &str,
        obj: &SharedObject,
        guard: String,
        tag: &str,
    ) {
        // 取得操作ごとの選択入力を用意し，候補のどのobjectを復元したかを決める。
        // 同一 step に Cache 復元が複数（setup の主と wrapper 等）ある場合は tag 付きの専用
        // 選択入力を使い、片方の hit と他方の miss で矛盾した選択制約を作らない。
        let selected = format!("choice_j{j}_s{step}{tag}");
        self.ts
            .input(&selected, &format!("0..{}", self.objects.len()));
        // 選択入力の0は未選択用に残し，登録済みobjectは添字+1で表す．
        let index = self.objects.iter().position(|o| o.id == obj.id).unwrap() + 1;
        // 選択・保存物の存在・呼出し元の認証等が同時に成立した場合だけ復元する．
        let effect = and([guard, obj.id.clone(), format!("{selected} = {index}")]);
        if obj.cache && self.restrictions.trace_cache_sources {
            // choice は毎遷移で変わる入力．実際の復元時だけ同じ番号を履歴に残す．
            self.ts.update(
                &format!("cache_source_j{j}_s{step}{tag}"),
                effect.clone(),
                index.to_string(),
            );
        }
        self.restore_at(j, path, obj, effect, true);
    }
    /// 既に選ぶべき object が決まっている復元の共通処理（effect は呼び出し側が作る）．
    /// 候補集合の取得では choice を足さず，一致した object を同時に復元する．
    /// `region` は復元 directory 自体（`path` そのものの追跡file）を更新するか。
    /// merge-multiple: true は全候補が同じ directory を作るため、region は
    /// [`Self::restore_merged_region`] で1回だけ更新する（候補の登録順で後勝ちを作らない）。
    fn restore_at(
        &mut self,
        j: usize,
        path: &str,
        obj: &SharedObject,
        effect: String,
        region: bool,
    ) {
        // 初期 remote Cache 在庫は、入力が示した archive 配置（`obj.path`）を配置基準として一貫して
        // 使う。restore 側 path が在庫の配置と違っても、member を consumer 側 root へ移して復元する
        // 根拠はない（I5）。かといって取得を受理したときに内容・存在・shared・untrusted まで消すと、
        // 利用可能性を過小評価する。そこで展開先は archive 配置側とし、files_under・member_value・
        // restore_contents へ同じ基準を渡す。path を scope/key/version に代わる identity にはしない
        // （候補は消さない）。宣言 Cache と通常 Artifact は obj.path と path が一致するので挙動不変。
        let layout = if obj.initial { obj.path.as_str() } else { path };
        // Cache の複数 path では layout が共通祖先に過ぎない。tar は manifest へ載った entry だけを
        // 展開するので（dist L94241・L94078-94081）、archive に入らない workspace file を
        // 復元の副作用で消してはならない。単一 path 指定では下の規則は常に通過し、挙動は不変。
        let cache_multi = obj.cache && obj.patterns.len() > 1;
        if self.restrictions.trace_member_receipts {
            self.observe_member_receipts(j, layout, obj, &effect);
        }
        // 復元領域に属する追跡fileごとに，member存在とobject由来を同じguardで更新する．
        for (p, n) in self.files_under(j, layout) {
            if !region && p == layout {
                // merge-multiple: true の候補は同じ directory 展开なので、region は
                // restore_merged_region で全候補分から1回だけ更新する。
                continue;
            }
            if cache_multi && !artifact_path::cache_selects(&obj.patterns, &p).unwrap_or(true) {
                continue;
            }
            if cache_multi
                && p == layout
                && !self.members.iter().any(|member| {
                    member.object == obj.id
                        && member.relative_path.is_empty()
                        && member.source_file.is_some()
                })
            {
                // 通常は共通祖先．明示的な ** が通常ファイル自体を選び，
                // 保存元がそのファイルと結線された場合のみ根の更新を行う．
                continue;
            }
            let (present, origin) = if cache_multi {
                self.cache_subtree_value(&obj.id, layout, &p)
            } else {
                self.member_value(&obj.id, layout, &p, obj.cache)
            };
            let member_effect = and([effect.clone(), present.clone()]);
            if self.restrictions.trace_run_pair.is_some() {
                self.record_pair_update(j, layout, obj, &p, &n);
            }
            self.restore_contents(&obj.id, layout, &p, &n, &member_effect);
            if self.restrictions.trace_artifact_origins && !obj.cache && p != layout {
                let relative = artifact_path::relative_to(&p, layout);
                if let Some(m) = self
                    .members
                    .iter()
                    .find(|m| m.object == obj.id && m.relative_path == relative)
                {
                    let index = self.ts.updates.get(&n).map_or(0, Vec::len);
                    self.artifact_writes
                        .entry(n.clone())
                        .or_default()
                        .insert(index, m.presence.clone());
                }
            }
            self.lineage_restore(j, &n, &obj.id, layout, &p);
            self.ts.update(&n, member_effect.clone(), present.clone());
            self.ts
                .update(&format!("{n}_shared"), member_effect.clone(), present);
            self.ts
                .update(&format!("{n}_untrusted"), member_effect.clone(), origin);
            if obj.cache && self.restrictions.observe_restore_placement {
                // 復元配置の観測器（--observe-restore-placement）: この file が restore 効果で
                // 元場所へ置かれたことを latch で残す。file 変数自体は初期在庫との区別がないため、
                // 復元配置の主張にはこの器が必要（既定 off では変数を作らず model bytes 不変）。
                let placed = format!("restore_placed_j{j}_{n}");
                self.ts.boolean(&placed, false, &self.input.jobs[j].id);
                self.ts.latch(&placed, member_effect.clone());
            }
        }
        if self.restrictions.trace_object_receipts {
            let key = ObjectReceiptKey {
                job: j,
                step: self.evaluating_step.expect("復元はStep内"),
                object: obj.id.clone(),
                destination: layout.into(),
            };
            let n = self.ts.updates.get("transfer").map_or(0, Vec::len);
            self.object_events.entry(key).or_default().push(n);
        }
        self.ts.latch("transfer", effect.clone());
        // 通常のtransferと，未信頼なobjectのtransferを別々に記録する．
        let untrusted = and([effect, format!("{}_untrusted", obj.id)]);
        self.ts.latch("untrusted_transfer", untrusted.clone());
        self.ts.latch(
            "privileged_untrusted_download",
            and([untrusted, self.privilege(j, "any-write")]),
        );
    }
    /// merge step が宣言した合成 object と、`prepare_merge_members` が決めた計画。
    fn merge_plan_for(&self, j: usize, s: usize) -> Option<(SharedObject, MergePlan)> {
        let obj = self
            .objects
            .iter()
            .find(|obj| obj.merge.is_some() && obj.job == Some(j) && obj.step == Some(s))?;
        let plan = self.merge_plans.get(&obj.id)?.clone();
        Some((obj.clone(), plan))
    }
    /// merge-multiple: true で全候補が同じ destination を展開するときの region 更新。
    /// 候補ごとに [`Self::restore_at`] を呼ぶと `path` 自身の symbol へ後勝ちの式が並ぶので、
    /// 存在・shared・untrusted を全候補分から1回の更新にまとめる（信頼側が後着で
    /// untrusted が false へ落ちることを防ぎ、勝者も作らない）。
    fn restore_merged_region(
        &mut self,
        j: usize,
        destination: &str,
        items: &[(String, &SharedObject)],
    ) {
        if items.is_empty() {
            return;
        }
        let Some((_, symbol)) = self
            .files_under(j, destination)
            .into_iter()
            .find(|(p, _)| p == destination)
        else {
            // destination 自体を追跡fileとして持たない（region を読む箇所が無い）ときは更新しない。
            return;
        };
        let presence = or(items
            .iter()
            .map(|(guard, obj)| and([guard.clone(), obj.id.clone()])));
        let origin = or(items
            .iter()
            .map(|(guard, obj)| and([guard.clone(), format!("{}_untrusted", obj.id)])));
        self.ts.update(&symbol, presence.clone(), presence.clone());
        // merge-multiple の root は非空の領域．個別メンバーの由来を付けない．
        self.lineage_region(&symbol);
        self.ts.update(
            &format!("{symbol}_shared"),
            presence.clone(),
            presence.clone(),
        );
        self.ts
            .update(&format!("{symbol}_untrusted"), presence, origin);
    }
    /// merge-multiple: true の候補群で、`path` 直下配置を建模してよいかを判定する。
    /// 塞がる場合は (重なる相対パス, 候補名, 候補名, 重なり方) を返す
    /// （`UnknownContents` のとき、相対パスは空で「内容を決めきれない」ことを表す）。
    ///
    /// 公式は別名の artifact でも同じ member 名なら同じ file へ重ねる（download-artifact.ts
    /// L189-195）ので、merge-multiple: false の「名前別 dir で非衝突」の論証は使えない。
    /// よって、候補が1件（重ねる相手自体が無い）、または全候補の内容が既知 file から決まり
    /// （`source_file` の在る member のみ）かつその member 名が候補同士で交わらない、
    /// と証明できたときだけ配置を出す。
    ///
    /// `source_file` の無い member は未知 region が保存時に選ぶ自由候補
    /// （`snapshots.rs` の unknown_region 分岐）で、列挙された名前以外も含み得る。
    /// 読み step に名指しされない file は列挙に現れないので、「重ならない」の証明材料にはならない。
    fn merge_blocker(
        &self,
        candidates: &[(usize, SharedObject, Option<String>)],
    ) -> Option<(String, String, String, DownloadMergeBlocker)> {
        let known = |obj: &SharedObject| -> BTreeSet<String> {
            self.members
                .iter()
                .filter(|member| {
                    member.object == obj.id && !member.initial && member.source_file.is_some()
                })
                .map(|member| member.relative_path.clone())
                .collect()
        };
        let has_free_member = |obj: &SharedObject| {
            self.members.iter().any(|member| {
                member.object == obj.id && !member.initial && member.source_file.is_none()
            })
        };
        // 1件は重ねる相手自体が無い（公式も `artifacts.length === 1` で resolvedPath を選ぶ）。
        if candidates.len() < 2 {
            return None;
        }
        // dir と file が逆になる衝突（同時に置けない）を、同名 regular file の上書きより先に立てる。
        let mut overwrite: Option<(String, String, String)> = None;
        for (i, (_, first, _)) in candidates.iter().enumerate() {
            for (_, second, _) in candidates.iter().skip(i + 1) {
                let (left, right) = (known(first), known(second));
                // `a` と `a/b.txt` は同時に展開できない。`ab` は `a` の子ではない。
                // 同じ名前の regular file 同士は上書きなので別の code に立てる。
                let mut same_name: Option<(String, String)> = None;
                let overlap = left
                    .iter()
                    .filter_map(|name| {
                        right
                            .iter()
                            .find_map(|other| match member_overlap(name, other) {
                                Some(MemberOverlap::DirectoryToFile) => {
                                    Some((name.clone(), other.clone()))
                                }
                                Some(MemberOverlap::SameName) => {
                                    if same_name.is_none() {
                                        same_name = Some((name.clone(), other.clone()));
                                    }
                                    None
                                }
                                None => None,
                            })
                    })
                    .min();
                if let Some((left_name, right_name)) = overlap {
                    // 診断は両方の member 名を挙げる。短い方だけだと `a` と `a/b.txt` の関係を
                    // 追跡できない。
                    let relative = if left_name == right_name {
                        left_name
                    } else {
                        format!("{left_name} と {right_name}")
                    };
                    return Some((
                        relative,
                        first.name.clone(),
                        second.name.clone(),
                        DownloadMergeBlocker::DirectoryToFile,
                    ));
                }
                if let Some((left_name, right_name)) = same_name {
                    overwrite.get_or_insert((
                        format!("{left_name} と {right_name}"),
                        first.name.clone(),
                        second.name.clone(),
                    ));
                }
            }
        }
        if let Some((relative, first, second)) = overwrite {
            return Some((
                relative,
                first,
                second,
                DownloadMergeBlocker::SameNameOverwrite,
            ));
        }
        // 既知名が交わらなくても、内容を決めきれない候補が1件でもあれば「重ならない」を
        // 証明できない（相手候補が持つ file を同じ名前で含み得る）。
        for (i, (_, blocked, _)) in candidates.iter().enumerate() {
            if has_free_member(blocked) {
                let other = candidates[(i + 1) % candidates.len()].1.name.clone();
                return Some((
                    String::new(),
                    blocked.name.clone(),
                    other,
                    DownloadMergeBlocker::UnknownContents,
                ));
            }
        }
        None
    }
    fn scope(&self, r: usize) -> String {
        format!(
            "case {} : {}; TRUE : base_branch_r{r}; esac",
            self.merge_event(r),
            atom(&format!("pr-scope-run{r}"))
        )
    }
    /// 宣言 object の所属 run。初期 remote Cache 在庫 object は作成 run を持たないので None を返す。
    fn object_run(&self, obj: &SharedObject) -> Option<usize> {
        self.input.jobs.get(obj.job?).map(|job| job.run)
    }
    /// 候補選択と衝突ゲートが使う scope 式。宣言 object は所属 run の scope を、初期 remote Cache
    /// 在庫 object は入力が示した branch 直値または run 参照の DEFINE を返す。run 参照は scope だけ
    /// を表し、在庫の作成主体として扱わない（レビュー判断 D1）。
    fn object_scope_expr(&self, obj: &SharedObject) -> String {
        if let Some(expr) = self.initial_scopes.get(&obj.id) {
            return expr.clone();
        }
        self.scope(
            self.object_run(obj)
                .expect("初期在庫 object の scope は initial_scopes に登録済み"),
        )
    }
    /// 1つの操作をguard付き更新へ変換し，実行と成功の条件を使い分ける．
    fn operation(&mut self, j: usize, s: usize, op: &Operation, success: &str, execute: &str) {
        match op {
            Operation::SetupCache { .. } => {
                unreachable!("setup Cacheはcompile開始時に変換する")
            }
            // 既知の書込みは現在の由来を置き換え，過去の復元由来をそのまま残さない．
            Operation::FileCandidate { path, role } => {
                // 観測専用．書込みは既存の Opaque 更新に一本化し，同じstepの更新後を先読みしない．
                if role != "writer" && self.restrictions.trace_uses {
                    let n = self.file(j, path);
                    let selected = format!("candidate_read_j{j}_s{s}_{}", self.use_sites.len());
                    self.ts.input(&selected, "boolean");
                    let selected = if self.restrictions.per_path_opaque_reads {
                        and([selected, opaque::mask(&n)])
                    } else {
                        selected
                    };
                    let guard = and([
                        execute.into(),
                        format!("may_read_j{j}"),
                        selected,
                        n.clone(),
                        format!("{n}_shared"),
                        format!("{n}_untrusted"),
                    ]);
                    self.observe_use_site(
                        j,
                        &format!("candidate-{role}-read"),
                        Some(path.clone()),
                        guard,
                        None,
                    );
                }
            }
            Operation::Write { path } => {
                let n = self.file(j, path);
                self.content_changed(&format!("{n}_content"), success);
                self.ts.update(&n, success.into(), "TRUE".into());
                self.ts
                    .update(&format!("{n}_shared"), success.into(), "FALSE".into());
                self.ts
                    .update(&format!("{n}_untrusted"), success.into(), self.influence(j));
            }
            Operation::Remove { path } => {
                let n = self.file(j, path);
                self.ts.update(&n, success.into(), "FALSE".into());
                self.ts
                    .update(&format!("{n}_shared"), success.into(), "FALSE".into());
                self.ts
                    .update(&format!("{n}_untrusted"), success.into(), "FALSE".into());
            }
            // 元fileの存在・由来をコピー先へ渡し，現在のPR制御影響も加える．
            Operation::Copy { from, to } => {
                let f = self.file(j, from);
                let t = self.file(j, to);
                self.content_changed(&format!("{t}_content"), success);
                self.ts.update(&t, success.into(), f.clone());
                self.ts.update(
                    &format!("{t}_shared"),
                    success.into(),
                    format!("{f}_shared"),
                );
                self.ts.update(
                    &format!("{t}_untrusted"),
                    success.into(),
                    or([self.influence(j), format!("{f}_untrusted")]),
                );
            }
            // 明示Readは，実行成功・file存在・そのfileの未信頼性が重なる時点だけを観測する．
            Operation::Read { path } => {
                let n = self.file(j, path);
                let read = and([
                    success.into(),
                    n.clone(),
                    format!("{n}_untrusted"),
                    format!("{n}_shared"),
                ]);
                let site =
                    self.observe_use_site(j, "file-read", Some(path.clone()), read.clone(), None);
                self.lineage_read(
                    site,
                    and([success.into(), n.clone(), format!("{n}_shared")]),
                    &read,
                );
                self.ts.latch("untrusted_use", read.clone());
                let privileged = and([read, self.privilege(j, "any-write")]);
                self.ts
                    .latch("privileged_untrusted_use", privileged.clone());
                self.ts
                    .latch("possible_privileged_untrusted_use", privileged);
            }
            Operation::Checkout => {
                self.update_residuals(j, success, true);
                for (_, n) in self.files_under(j, "/workspace") {
                    let present = format!("checkout_{}", n);
                    self.ts
                        .frozen(&present, "boolean", "checkout file presence");
                    self.unknown_contents(j, &n, success);
                    self.ts.update(&n, success.into(), present.clone());
                    self.ts
                        .update(&format!("{n}_shared"), success.into(), "FALSE".into());
                    self.ts.update(
                        &format!("{n}_untrusted"),
                        success.into(),
                        and([present, self.influence(j)]),
                    );
                }
            }
            // 未知コードはexecuteで副作用を持てるため，最終的に失敗する実行の途中の生成も残す．
            Operation::Opaque { .. } => {
                self.update_residuals(j, execute, false);
                let files: Vec<_> = self
                    .files
                    .iter()
                    .filter(|((owner, _), _)| *owner == j)
                    .map(|(_, n)| n.clone())
                    .collect();
                // 未知コードが実際に読んだと断言せず，読む場合と読まない場合を別の入力で探索する．
                // 1遷移では同じjobのstepが1つだけ動き，IVARは次の遷移で選び直せる．
                let may_read = format!("may_read_j{j}");
                self.ts.input(&may_read, "boolean");
                let source = or(files
                    .iter()
                    .map(|n| and([n.clone(), format!("{n}_untrusted"), format!("{n}_shared")])));
                let masks = self.restrictions.per_path_opaque_reads.then(|| {
                    for file in &files {
                        self.ts.input(&opaque::mask(file), "boolean");
                    }
                    opaque::Selection::from_files(&files)
                });
                let selected = masks.as_ref().map_or(&source, |m| &m.untrusted);
                let possible = and([execute.into(), may_read, selected.clone()]);
                let site =
                    self.observe_use_site(j, "opaque-may-read", None, possible.clone(), None);
                if self.restrictions.trace_opaque_reads {
                    self.opaque_inputs.push(opaque::Pending {
                        site: site.expect("trace-opaque-reads includes trace-uses"),
                        execute: execute.to_owned(),
                        shared: or(files
                            .iter()
                            .map(|n| and([n.clone(), format!("{n}_shared")]))),
                        untrusted: source,
                        masks,
                    });
                }
                self.ts.latch(
                    "possible_privileged_untrusted_use",
                    and([possible.clone(), self.privilege(j, "any-write")]),
                );
                let influence = self.influence(j);
                let origin = or([influence.clone(), possible.clone()]);
                let flow = self
                    .restrictions
                    .opaque_flow
                    .map(|rule| self.opaque_flow_inputs(j, s, rule, &files));
                // 未知プログラムが触り得る有限の追跡fileについて，保持・削除・生成の候補を作る．
                for n in files {
                    let choice = format!("write_{n}");
                    self.ts
                        .input(&choice, "{keep_file, remove_file, create_file}");
                    let remove = and([execute.into(), format!("{choice} = remove_file")]);
                    let create = and([execute.into(), format!("{choice} = create_file")]);
                    self.ts.update(&n, remove.clone(), "FALSE".into());
                    self.ts
                        .update(&format!("{n}_shared"), remove.clone(), "FALSE".into());
                    self.ts
                        .update(&format!("{n}_untrusted"), remove, "FALSE".into());
                    self.unknown_contents(j, &n, &create);
                    self.ts.update(&n, create.clone(), "TRUE".into());
                    let (shared, untrusted) = match &flow {
                        Some(plan) => plan.for_output(&mut self.ts, &n, &influence),
                        None => (possible.clone(), origin.clone()),
                    };
                    self.ts
                        .update(&format!("{n}_shared"), create.clone(), shared);
                    self.ts.update(&format!("{n}_untrusted"), create, untrusted);
                }
            }
            Operation::Upload {
                name,
                paths: _,
                overwrite,
                ..
            } => {
                // `artifact-ids` に参照された upload は、出力が設定されたかを object の現在値と別に
                // 覚える（sticky）。原本では `setOutput('artifact-id', …)` が `uploadArtifact` の成功
                // 直後にだけ走る（upload-artifact v7.0.2 dist/upload/index.js L130597）ので「member を
                // 持つ artifact を保存した」ときと同値だが、overwrite で object が FALSE になっても
                // 出力は残り、skip や files 0 件（if-no-files-found: warn/ignore）では出力が未設定。
                let track_issued = self.ids_referenced_uploads.contains(&(j, s));
                let mut issued_guards: Vec<String> = Vec::new();
                for (object, selection) in self.artifact_save_candidates(j, s, name) {
                    if *overwrite && !self.restrictions.split_artifact_overwrite {
                        let present = self.save_present(j, &object);
                        let deletion = self.overwrite_delete_input(j, s);
                        let guard = and([execute.into(), present, deletion]
                            .into_iter()
                            .chain(selection.clone()));
                        self.delete_artifact(j, s, &object.name, guard);
                    }
                    let save_guard = selection
                        .as_ref()
                        .map_or_else(|| success.into(), |g| and([success.into(), g.clone()]));
                    if track_issued {
                        // member が1つも無い artifact は公式ではアップロード自体が飛んで出力が無い。
                        let members = self.save_present(j, &object);
                        issued_guards.push(and([save_guard.clone(), members]));
                    }
                    self.save(&object, save_guard);
                }
                if track_issued {
                    let issued = format!("artifact_id_issued_j{j}_s{s}");
                    self.ts
                        .boolean(&issued, false, &self.input.jobs[j].steps[s].source);
                    self.ts.update(&issued, or(issued_guards), "TRUE".into());
                }
            }
            Operation::MergeArtifacts { delete_merged, .. } => {
                let Some((object, plan)) = self.merge_plan_for(j, s) else {
                    return;
                };
                let source = self.input.jobs[j].steps[s].source.clone();
                if let Some(blocker) = &plan.blocker {
                    let tail = match blocker {
                        MergeBlocker::Collision(_) => {
                            "公式は候補を1つの一時 dir へ展開してから1度だけ upsert する（merge-artifacts.ts L38-75）ので、並列完了順の勝者を作らず合成物を再保存しない。合成 object・member・artifact-id・delete-merged の削除は出さない"
                                .to_owned()
                        }
                        MergeBlocker::NoFiles => {
                            "よって合成 object・member・artifact-id・delete-merged の削除は出さない"
                                .to_owned()
                        }
                        MergeBlocker::Unverifiable(_) => {
                            "公式は同じ宛先へ重ねる順番を並列完了順で決める（merge-artifacts.ts L43-54 は downloadPromises を全件作って chunk ごとに await）ため、SMV の case 順（候補の登録順）を勝者にしない。合成 object の member も、後続の取得で復元される file も主張しない"
                                .to_owned()
                        }
                        MergeBlocker::Overwrite(_) => {
                            "よって合成成功経路を消さない（同名 file 上書きを必須失敗にしない）。成否は \
                             merge_reusable の自由入力で決めないまま残し、合成 object・artifact-id・\
                             delete-merged の削除はその条件が成立するとだけ結ぶ。勝者を候補の登録順で\
                             決めることになるため、合成 member の宣言と内容は主張しない"
                                .to_owned()
                        }
                    };
                    self.input.diagnostic(
                        blocker.code(),
                        &source,
                        &format!("{}。{}", blocker.message(), tail),
                    );
                }
                // 合成物が出来るのは、実際に存在する候補が1件以上あり、且つ展開した中身をそのまま
                // 再保存できるときの成功だけ。宛先衝突・file 0 件・同名既存 Artifact は success 側で
                // 既に FALSE になるので、created も member 効果も artifact-id も削除も同時に止まる。
                let created = and([success.into(), or(plan.candidates.iter().cloned())]);
                // delete-merged: true は再保存の成功後に候補を artifact 名単位で削除する
                // （merge-artifacts.ts L70-75 → L81-87）。合成先名が候補名と同じ場合は upsert が
                // 先に失敗して step 全体が失敗するので、削除自体が走らない（success が FALSE）。
                if *delete_merged {
                    for id in &plan.candidates {
                        self.ts.update(id, success.into(), "FALSE".into());
                    }
                }
                self.ts.update(&object.id, created.clone(), "TRUE".into());
                // 候補の実体をそのまま再アップロードするので、object の由来も候補 member の由来を継ぐ。
                // member 在庫を決められない（Unverifiable）ときは member 粒度の主張が出来ないので、
                // object 粒度の由来だけを立てる。このときは候補が揃って成功するケースが残るので、
                // delete-merged の削除も効果として立ててよい（衝突・0件は success が FALSE）。
                let origin = if plan.members.is_empty() {
                    or(plan
                        .candidates
                        .iter()
                        .map(|id| and([id.clone(), format!("{id}_untrusted")])))
                } else {
                    or(plan.members.iter().map(|member| {
                        and([member.source_object.clone(), member.source_origin.clone()])
                    }))
                };
                self.ts
                    .update(&format!("{}_untrusted", object.id), created.clone(), origin);
                for member in &plan.members {
                    let guard = and([
                        success.into(),
                        member.source_object.clone(),
                        member.source_presence.clone(),
                    ]);
                    self.ts
                        .update(&member.presence, guard.clone(), "TRUE".into());
                    self.ts
                        .update(&member.origin, guard.clone(), member.source_origin.clone());
                    // 内容は候補 member の保存時 snapshot を書き写す（workspace の file は経由しない）。
                    if self.track_contents {
                        self.ts.update(
                            &format!("{}_content", member.presence),
                            guard.clone(),
                            format!("{}_content", member.source_presence),
                        );
                        if self.track_digests {
                            self.ts.update(
                                &format!("{}_digest", member.presence),
                                guard.clone(),
                                format!("{}_digest", member.source_presence),
                            );
                        }
                    }
                }
                if self.ids_referenced_uploads.contains(&(j, s)) {
                    // 合成も共通の uploadArtifact を通るので、artifact-id は uploadArtifact が返った後だけ
                    // に設定される（src/shared/upload-artifact.ts L11-21 の setOutput）。
                    let issued = format!("artifact_id_issued_j{j}_s{s}");
                    self.ts.boolean(&issued, false, &source);
                    self.ts.update(&issued, created, "TRUE".into());
                }
            }
            Operation::Download {
                name,
                path,
                upstream,
                authenticated,
                source_run,
                digest_mismatch,
                collection,
                merge_multiple,
                nested_single,
            } => {
                let r = self.input.jobs[j].run;
                // run-id省略は同じrunの取得とし，便宜的に上流runの保存物へ接続しない．
                let source =
                    self.download_source(r, *upstream, source_run.as_deref(), *authenticated);
                if *authenticated
                    && source.iter().any(|(owner, _)| *owner != r)
                    && self.artifact_access(j, s) == "FALSE"
                {
                    let location = self.input.jobs[j].steps[s].source.clone();
                    self.input.diagnostic("artifact-read-permission",&location,
                        "明示された権限では別run取得のactions: readが成立しない．実サービスの取得結果は未確認");
                }
                // 別 run からの取得は Actions API 呼び出しを伴う．token 明示と actions 権限が
                // 揃わない呼び出しは成功しない（単一 name 取得も候補集合取得も同じ条件）．
                let auth = if source.iter().any(|(source, _)| *source != r) {
                    and([
                        b(*authenticated),
                        self.artifact_access(j, s),
                        if *upstream {
                            format!("event_r{r} = {}", atom("workflow_run"))
                        } else {
                            "TRUE".into()
                        },
                    ])
                } else {
                    "TRUE".into()
                };
                // v8のdigest errorは展開後に発生するため，失敗しても取得済みfileを残す．
                let received = if digest_mismatch.as_deref() == Some("error") {
                    let delivered = format!("artifact_received_j{j}_s{s}");
                    if self.input.jobs[j].steps[s].path_cases.is_empty() {
                        delivered
                    } else {
                        and([delivered, execute.into()])
                    }
                } else {
                    success.into()
                };
                match collection {
                    // 単一 name 取得（従来）: 候補のどれか1つを choice_j が選ぶ．
                    None => {
                        for (_, obj, name_guard) in self.artifact_candidates(j, s, name, &source) {
                            self.restore(
                                j,
                                s,
                                path,
                                &obj,
                                and([received.clone(), auth.clone()]
                                    .into_iter()
                                    .chain(name_guard)),
                                "",
                            );
                        }
                    }
                    // 候補集合の取得: 一致して存在する物をすべて復元する（どれか1つを選ばせない）．
                    // 公式は5件ずつ Promise.all で並列取得するので完了順は決まらないが、
                    // merge-multiple: false は listArtifacts({latest: true}) が id 降並べ＋name 別1件で
                    // 同名を落とすため、1回の取得で同じ宛先へ同名 member を2件届ける経路がそもそも存在しない
                    // （@actions/artifact@6.3.1 lib/internal/find/list-artifacts.js の filterLatest）．
                    // よって候補の登録順は file 状態を決めず、choice を足さないこの encoding で足りる．
                    Some(selector) => {
                        let candidates = self.collection_candidates(j, s, selector, &source);
                        // 各候補の復元条件は「実際に受け取れた」ことと object の存在と取得元 run の
                        // 選択条件まで含む（候補配列の長さで個数を決めないための材料）。
                        let guards = candidates
                            .iter()
                            .map(|(_, obj, selection)| {
                                and([received.clone(), auth.clone(), obj.id.clone()]
                                    .into_iter()
                                    .chain(selection.clone()))
                            })
                            .collect::<Vec<String>>();
                        if *merge_multiple {
                            // merge-multiple: true は候補をすべて `path` 直下へ展開する
                            // （download-artifact.ts L189-195）。別名の artifact でも同一相対パスなら
                            // 同じ file に重なり、downloadPromises は全件を先に作って chunk ごとに
                            // await するので後着は完了順で決まる（download-artifact.ts L185-205、
                            // @actions/artifact 6.3.1 dl.js L125-131 は await 内で unzip 展開）。
                            // よって false 向けの「名前別 dir で非衝突」の根拠は使えない。
                            if let Some((relative, first, second, kind)) =
                                self.merge_blocker(&candidates)
                            {
                                let step_source = self.input.jobs[j].steps[s].source.clone();
                                let reason = kind.reason(&relative, &first, &second);
                                self.input.diagnostic(
                                    kind.code(),
                                    &step_source,
                                    &format!(
                                        "merge-multiple: true で候補 {first} と {second} は {reason}。公式は downloadPromises を全件先に作り chunk ごとに await するので後着は並列完了順で決まる（download-artifact.ts L185-205）ため、SMV の case 順（候補の登録順）を勝者にしない。復元効果は出さず、復元済み file の残存も主張しない"
                                    ),
                                );
                            } else {
                                let items = candidates
                                    .iter()
                                    .enumerate()
                                    .map(|(i, (_, obj, _))| (guards[i].clone(), obj))
                                    .collect::<Vec<(String, &SharedObject)>>();
                                for (guard, obj) in &items {
                                    // 配置は件数で分けず常に path 直下（公式の path 式）。
                                    // region は下の restore_merged_region でまとめて更新する。
                                    self.restore_at(j, path, obj, guard.clone(), false);
                                }
                                self.restore_merged_region(j, path, &items);
                            }
                        } else if *nested_single {
                            // v4 の集合取得は件数によらず名前別（d3f86a, download-artifact.ts:177）．
                            for ((_, obj, _), guard) in candidates.iter().zip(guards) {
                                let destination = artifact_path::join(path, &obj.name);
                                self.restore_at(j, &destination, obj, guard, true);
                            }
                        } else {
                            // 配置を決める個数は object の存在・取得元 run・selector guard から導く
                            // （候補配列の長さではない）。2件以上が同時に復元されるときだけ，
                            // 既定 merge-multiple: false の公式規則で path/<artifact名>/ へ分ける．
                            let mut pairs = Vec::new();
                            for i in 0..candidates.len() {
                                for k in i + 1..candidates.len() {
                                    pairs.push(and([guards[i].clone(), guards[k].clone()]));
                                }
                            }
                            let multiple = or(pairs);
                            for i in 0..candidates.len() {
                                let obj = &candidates[i].1;
                                let guard = guards[i].clone();
                                let others = or((0..candidates.len())
                                    .filter(|k| *k != i)
                                    .map(|k| guards[k].clone()));
                                // 結果1件は path 直下（単一 name 取得と同じ配置）．
                                self.restore_at(
                                    j,
                                    path,
                                    obj,
                                    and([guard.clone(), not(&others)]),
                                    true,
                                );
                                // 2件以上のときは名前別 subdir だけを重ねる（1件のときは成立しない）．
                                if candidates.len() > 1 {
                                    let destination = artifact_path::join(path, &obj.name);
                                    self.restore_at(
                                        j,
                                        &destination,
                                        obj,
                                        and([guard, multiple.clone()]),
                                        true,
                                    );
                                }
                            }
                        }
                    }
                }
            }
            Operation::Cache {
                key,
                path,
                restore_keys,
                restore,
                save,
                lookup,
                setup_binding,
                ..
            } if *restore && !*save && expression::step_output_template(key).is_some() => {
                if let Some(slot) = self.selector_output(j, s, key).cloned() {
                    for value in self.scalars.clone() {
                        let requested = crate::parser::official_trim(&value);
                        if requested.is_empty() || value == programs::OTHER {
                            continue;
                        }
                        // キー候補ごとにguardを付け，候補の順位とcache-hitを既存規則から求める．
                        let guard = and([success.into(), format!("{slot} = {}", atom(&value))]);
                        self.cache_operation(
                            j,
                            s,
                            requested,
                            path,
                            restore_keys,
                            true,
                            false,
                            *lookup,
                            &guard,
                            false,
                            *setup_binding,
                        );
                    }
                }
            }
            Operation::Cache {
                key,
                path,
                restore_keys,
                restore,
                save,
                lookup,
                setup_binding,
                ..
            } => {
                if *save
                    && !*restore
                    && let Some((owner, key)) = self.cache_primary_key_source(j, s, key)
                {
                    // 先行 restore の main が評価した primary key をそのまま使う（HFR-PRIMARY-REUSE）．
                    let key = self.cache_key_text(j, owner, 0, key);
                    let key = key.to_owned();
                    let published = format!("cache_primary_key_j{j}_s{owner}");
                    // restoreがskipしてoutputが空なら，saveは何も保存せずに終わる．
                    self.cache_operation(
                        j,
                        s,
                        &key,
                        path,
                        restore_keys,
                        false,
                        true,
                        *lookup,
                        &and([success.into(), published]),
                        false,
                        false,
                    );
                    return;
                }
                // combined Actionでは，post保存に登録した具体キーで復元も照合する．
                let keys = self.save_selectors(j, s, key);
                let has_alternatives = keys.len() > 1;
                for (key, selection) in keys {
                    // 宣言 object と同じ解決後 key で復元側も照合する．post は main の値を再利用する．
                    let key = self.cache_key_text(j, s, 0, &key);
                    let guard = if has_alternatives {
                        and([success.into()].into_iter().chain(selection))
                    } else {
                        success.into()
                    };
                    self.cache_operation(
                        j,
                        s,
                        &key,
                        path,
                        restore_keys,
                        *restore,
                        *save,
                        *lookup,
                        &guard,
                        matches!(op, Operation::Cache { internal: true, .. }),
                        *setup_binding,
                    );
                }
            }
            Operation::Program { .. } | Operation::NoEffect | Operation::Unsupported { .. } => {}
        }
    }
    /// modeの省略時はイベントと保存scopeから既定権限を導出する．
    fn cache_mode(&self, j: usize, write: bool) -> String {
        let job = &self.input.jobs[j];
        if let Some(mode) = &job.cache_mode {
            return b(if write {
                mode == "write" || mode == "write-only"
            } else {
                mode == "read" || mode == "write"
            });
        }
        if !write || self.restrictions.cache_policy.as_deref() == Some("github-historical-2025") {
            return "TRUE".into();
        }
        let r = job.run;
        // 低信頼イベントがdefault branchへ解決されるときだけ，既定の保存を制限する．
        // 現行政策で既定のwriteを許すイベントだけを列挙し，未宣言eventの比較記号は生成しない．
        let trusted = or([
            "push",
            "workflow_dispatch",
            "repository_dispatch",
            "delete",
            "registry_package",
            "page_build",
            "schedule",
            "pull_request",
            "pull_request_review",
        ]
        .iter()
        .filter(|e| {
            self.input.workflows[r]
                .triggers
                .iter()
                .any(|t| t.event == **e)
        })
        .map(|e| format!("event_r{r} = {}", atom(e))));
        or([
            trusted,
            format!("({}) != default_branch_r{r}", self.scope(r)),
        ])
    }

    /// 公式 `getCacheVersion` は **filesystem 解決前**の path 列（`getInputAsArray` 直後の生列）を
    /// hash へ混ぜる（dist L43408-43422）。よって保存対象 pattern（解決後）が同じでも、
    /// `[dist, vendor]` と `[./dist, vendor]`、単一 glob `[dist/**]` と単一静的 `[dist]` は
    /// 同じ圧縮・OS・salt でも別 version で、復元は成立しない（CPS-2）。
    /// どちらかの列が未把握（空）なら比較しない: 初期 remote Cache 在庫・飽和代表・setup-node は
    /// 保存時の生列を unknown として扱う（従来の候補選択・衝突ゲートの意味を変えない）。
    /// step の Cache 操作が持つ **version 入力列**（解決前の生列。CPS-2）。Cache 操作でなければ None。
    fn cache_path_list(&self, j: usize, s: usize, destination: &str) -> Option<Vec<String>> {
        self.input.jobs[j].steps[s]
            .operations
            .iter()
            .find_map(|op| {
                if let Operation::Cache {
                    cache_version_paths,
                    path,
                    ..
                } = op
                    && (self.input.jobs[j].steps[s].path_cases.is_empty() || path == destination)
                {
                    Some(cache_version_paths.clone())
                } else {
                    None
                }
            })
    }

    /// 復元の成否と選択順位に使う候補を同じ条件で列挙する．
    #[allow(clippy::too_many_arguments)]
    fn cache_candidates(
        &self,
        j: usize,
        s: usize,
        path: &str,
        key: &str,
        restore_keys: &[String],
        tag: &str,
    ) -> Vec<(SharedObject, String, usize, usize)> {
        let r = self.input.jobs[j].run;
        // 解決済みの key と restore-keys は解決後文字列で照合する．呼び出し側が selector の候補値や
        // 実行時 output の値を渡したときは元テンプレートと一致しないので，従来どおり素の値で照合する．
        let key = self.cache_key_text(j, s, 0, key);
        let key = key.as_str();
        let restore_keys: Vec<String> = restore_keys
            .iter()
            .enumerate()
            .map(|(slot, prefix)| self.cache_key_text(j, s, slot + 1, prefix))
            .collect();
        let restore_keys = restore_keys.as_slice();
        // 取得操作側の静的 path 列。保存物側の列と静的に違うときは候補から落とす（上記根拠）。
        let consumer_paths = self.cache_path_list(j, s, path);
        // 1候補は「保存物，存在等のguard，scope順位，key順位」を組にして保持する．
        let mut candidates: Vec<(SharedObject, String, usize, usize)> = Vec::new();
        // 同じjobで既に実行され得る保存は，先行stepの即時保存だけである．
        for obj in self.objects.iter().filter(|o| {
            o.cache
                && match o.job {
                    // 初期 remote Cache 在庫は実行開始時点で既に存在するので step 順の制限を受けない．
                    None => true,
                    Some(owner) => owner != j || (!o.post && o.step.is_some_and(|st| st < s)),
                }
        }) {
            // 名前が似ているだけで候補にせず，主keyまたは順序付きrestore-keyに一致するものだけを残す．
            let Some(rank) = cache::key_rank(&obj.name, key, restore_keys) else {
                continue;
            };
            // version 入力列（解決前の生列）が静的に違う保存物は version が一致し得ないので候補に
            // しない（上記 CPS-2）。初期 remote Cache 在庫・飽和代表は列が空（unknown）なので比較しない。
            let Some(path_check) = self.names.paths(
                consumer_paths.as_deref().unwrap_or_default(),
                &obj.cache_version_paths,
            ) else {
                continue;
            };
            let source_scope = self.object_scope_expr(obj);
            // 現在scopeと同じ候補を最優先にし，base/default branchの候補より先に検索する．
            let same = format!("({source_scope}) = ({})", self.scope(r));
            let pr = or(
                ["pull_request", "pull_request_target", "pull_request_review"]
                    .iter()
                    .filter(|e| {
                        self.input.workflows[r]
                            .triggers
                            .iter()
                            .any(|t| t.event == **e)
                    })
                    .map(|e| format!("event_r{r} = {}", atom(e))),
            );
            // PR系ではbase branchも可視にするが，同じscopeとして既に採用した候補を二重計上しない．
            let base = and([
                pr,
                format!("({source_scope}) = base_branch_r{r}"),
                not(&same),
            ]);
            // default branchの検索は現在scopeとbase branchで該当しない候補へ限定する．
            let default = and([
                format!("({source_scope}) = default_branch_r{r}"),
                not(&same),
                not(&base),
            ]);
            for (scope_rank, visible) in [same, base, default].into_iter().enumerate() {
                // versionは保存操作と取得操作の共有記号を比較し，別々の抽選にしない．
                let available = and([
                    obj.id.clone(),
                    visible,
                    format!("{}_version = version_j{j}_s{s}{tag}", obj.id),
                    self.cache_mode(j, false),
                ]);
                candidates.push((
                    obj.clone(),
                    symbolic::guard(available, path_check.clone()),
                    scope_rank,
                    rank,
                ));
            }
        }
        candidates
    }

    /// 主キーと代替キーのどれかに一致する保存物が，検索時点で存在するかを調べる．
    fn cache_restore_found(
        &self,
        j: usize,
        s: usize,
        path: &str,
        key: &str,
        restore_keys: &[String],
        save: bool,
    ) -> String {
        let candidates = |requested: &str| {
            or(self
                .cache_candidates(j, s, path, requested, restore_keys, "")
                .into_iter()
                .map(|(_, available, _, _)| available))
        };
        if !save && expression::step_output_template(key).is_some() {
            let Some(slot) = self.selector_output(j, s, key) else {
                return "FALSE".into();
            };
            return or(self.scalars.iter().filter_map(|value| {
                let requested = crate::parser::official_trim(value.as_str());
                (!requested.is_empty() && value != programs::OTHER)
                    .then(|| and([format!("{slot} = {}", atom(value)), candidates(requested)]))
            }));
        }
        or(self
            .save_selectors(j, s, key)
            .into_iter()
            .map(|(key, selected)| {
                let found = candidates(&key);
                match selected {
                    Some(guard) => and([guard, found]),
                    None => found,
                }
            }))
    }

    /// Cache検索を，scope優先→key順位→新しい保存epochの順で比較する．
    #[allow(clippy::too_many_arguments)]
    fn cache_operation(
        &mut self,
        j: usize,
        s: usize,
        key: &str,
        path: &str,
        restore_keys: &[String],
        restore: bool,
        save: bool,
        lookup: bool,
        success: &str,
        internal: bool,
        setup_binding: bool,
    ) {
        // internal（追加 Cache）は key 由来の専用 tag で version/choice 記号を主 Cache から分ける。
        let tag = if internal {
            format!("_{}", atom(key))
        } else {
            String::new()
        };
        let objects = self.objects.clone();
        let mut candidates = if restore {
            self.cache_candidates(j, s, path, key, restore_keys, &tag)
        } else {
            Vec::new()
        };
        // DEFINEは追加状態を持たない．異なるkey候補が同じstep番号を共有し得るので
        // step番号だけで再利用せず，操作ごとに異なる記号へ束縛する．
        let mut share = |expr: String| {
            if !self.restrictions.share_cache_guards {
                return expr;
            }
            let symbol = format!("cache_guard_{}", self.ts.defines.len());
            let prior = self.ts.defines.insert(symbol.clone(), expr);
            debug_assert!(prior.is_none());
            symbol
        };
        if self.restrictions.share_cache_guards {
            for (_, available, _, _) in &mut candidates {
                *available = share(std::mem::take(available));
            }
        }
        let mut eligible = Vec::new();
        if self.restrictions.compact_cache_priority || self.restrictions.constrain_cache_priority {
            let rows: Vec<_> = candidates
                .iter()
                .map(|(obj, available, scope, key)| priority::Candidate {
                    id: &obj.id,
                    available,
                    rank: (*scope, *key),
                })
                .collect();
            let guards = if self.restrictions.constrain_cache_priority {
                let bound = self.cache_epoch_domain();
                priority::constrained(&rows, &mut self.ts, bound)
            } else {
                priority::winners(&rows, share)
            };
            eligible.extend(
                candidates
                    .into_iter()
                    .zip(guards)
                    .map(|((obj, ..), guard)| (obj, guard)),
            );
        } else {
            for (obj, available, scope_rank, key_rank) in &candidates {
                // 自分より優先される「現在存在する候補」が1つでもあれば，自分を選択肢から外す．
                let better =
                    or(candidates
                        .iter()
                        .filter_map(|(other, g, other_scope, other_key)| {
                            if other_scope < scope_rank
                                || (other_scope == scope_rank && other_key < key_rank)
                            {
                                Some(g.clone())
                            } else if other_scope == scope_rank
                                && other_key == key_rank
                                && other.id != obj.id
                            {
                                Some(and([
                                    g.clone(),
                                    format!("{}_epoch > {}_epoch", other.id, obj.id),
                                ]))
                            } else {
                                None
                            }
                        }));
                eligible.push((obj.clone(), share(and([available.clone(), not(&better)]))));
            }
        }
        // 優先順位を満たす候補が1つ以上あるかを計算し，hit/missとselector制約で共有する．
        let hit = or(eligible.iter().map(|(_, g)| g.clone()));
        // cache-hit=trueは主keyの完全一致に限定し，restore-keyによる取得とは分ける．
        let exact = or(eligible
            .iter()
            .filter(|(obj, _)| obj.name == key)
            .map(|(_, g)| g.clone()));
        // 定義A.21 変種(i)⁺: armed の消費箇所だけ exact を宣言 object 制限の exact^dec で読む．
        // 表示値 cache_hit と他の exact 消費は full exact のまま．代表がないときは exact と同式．
        let exact_dec = or(eligible
            .iter()
            .filter(|(obj, _)| obj.name == key && !obj.saturation_rep)
            .map(|(_, g)| g.clone()));
        // setup Action の restore API 失敗（`self.setup_restore`）が立ったときは，復元側の効果だけを
        // 止める。step の成否は呼び出し側で既に公式どおり（main 失敗系は success が成立しない）。
        let setup_restore = self.setup_restore.clone();
        let restore_success = match &setup_restore {
            Some((var, _)) => and([success.into(), not(var)]),
            None => success.to_string(),
        };
        if restore {
            // setup-nodeはBoolean(hit)，通常Cacheはexact/prefix/missをtrue/false/空文字で返す．
            // 追加 Cache（internal）は cache-hit 出力を持たない（公式は state キーのみ・名前空間別）
            // ので、出力更新だけが internal をスキップし、選択・復元配線は全操作で通す。
            if !internal {
                let any_hit = self.input.jobs[j].steps[s].operations.iter().any(|op| {
                    matches!(
                        op,
                        Operation::Cache {
                            hit_on_any: true,
                            ..
                        }
                    )
                });
                let output_true = if any_hit { &hit } else { &exact };
                // setup binding 操作は候補0件（不一致在庫なし）でも miss で false を書く
                // （公式は Boolean 出力: 上記 ir.rs setup_binding の file:line）。
                let value = format!(
                    "case {output_true} : {}; {hit} : {}; TRUE : {}; esac",
                    atom("true"),
                    atom("false"),
                    atom(if any_hit || setup_binding {
                        "false"
                    } else {
                        ""
                    })
                );
                self.ts.update(
                    &format!("cache_hit_j{j}_s{s}"),
                    restore_success.clone(),
                    value.clone(),
                );
            }
            if let Some((var, SetupRestoreError::WarnHitFalse)) = &setup_restore {
                // python は restoreCache の例外を catch して `cache-hit=false` を書く（cache-distributor.ts:74-77）。
                // 主key完全一致・prefix一致との区別は無く，失敗時は常に false。
                self.ts.update(
                    &format!("cache_hit_j{j}_s{s}"),
                    and([success.into(), var.clone()]),
                    atom("false"),
                );
            }
            if !lookup && self.restrictions.trace_cache_sources {
                // 0 は復元効果なし（未実行，miss，取得失敗を含む）．lookup-only は復元しない．
                self.ts.declare(
                    &format!("cache_source_j{j}_s{s}{tag}"),
                    "VAR",
                    &format!("0..{}", objects.len().max(1)),
                    Some("0"),
                    &self.input.jobs[j].steps[s].source,
                );
            }
            if !lookup && !eligible.is_empty() {
                let choice = format!("choice_j{j}_s{s}{tag}");
                self.ts.input(&choice, &format!("0..{}", objects.len()));
                // 同じeligible集合から，選択入力で実際に選んだobjectの条件を作る．
                let selected = or(eligible.iter().map(|(obj, g)| {
                    let index = objects
                        .iter()
                        .position(|o| o.id == obj.id)
                        .expect("登録済みobject")
                        + 1;
                    and([g.clone(), format!("{choice} = {index}")])
                }));
                // hitなのにchoice=0で復元を省略するような架空の遷移を禁止する．
                self.ts
                    .constraints
                    .push(format!("({restore_success} & {hit}) -> {selected}"));
                self.ts
                    .constraints
                    .push(format!("({restore_success} & !({hit})) -> {choice} = 0"));
                for (obj, guard) in &eligible {
                    self.restore(
                        j,
                        s,
                        path,
                        obj,
                        and([restore_success.clone(), guard.clone()]),
                        &tag,
                    );
                }
            }
        }
        if save {
            let path_cases = !self.input.jobs[j].steps[s].path_cases.is_empty();
            for obj in objects
                .iter()
                // C4(a): 飽和代表を post hook の object フィルタから除外する．
                // 入れると代表へ armed 配線（2425–2428相当）や save 呼び出しが生える．
                .filter(|o| {
                    o.cache
                        && !o.saturation_rep
                        && !o.initial
                        && o.job == Some(j)
                        && o.step == Some(s)
                        && o.name == key
                        && (!path_cases || o.path == path)
                })
            {
                // main stepでは保存を実行せず，post-saveしてよい条件だけを記録する．
                if restore {
                    // combined Actionはexact hit時に同じkeyをpost-saveし直さない．
                    // guard の exact は定義A.21により exact^dec（宣言 object 制限）で読む．
                    // python は primaryKey を restore の後に state へ書く（cache-distributor.ts:81）ため，
                    // 復元失敗時は post 保存の前提そのものが消える。go は restore 前に書く（main.ts:95-103）
                    // ので post 保存経路を残す（contracts.json REV-01）。
                    let armed_guard = match &setup_restore {
                        Some((var, SetupRestoreError::WarnHitFalse)) => {
                            and([success.into(), not(var)])
                        }
                        _ => success.to_string(),
                    };
                    // レビュー SC-2: 公式の post 保存抑止条件は matched key == primary key，つまり
                    // 「完全一致が実際に復元された」という事実で，完全一致在庫の「存在」ではない．
                    // go は主キー state を restore 前に書き（cache-restore.ts:38），取得成功後に
                    // matched key を書く（:49）．cache-save.ts:68-82 は primaryKey===state のときだけ
                    // 保存を諦めるので，例外時（matched state 無し）は post は保存を試みる．
                    // 旧実装は例外の有無にかかわらず !exact_dec を抑止へ入れていたため，
                    // 完全一致在庫がある状態で例外が立っても post 試行が消えていた（review SC-2）．
                    // 既定 off は旧式のまま（model bytes 不変）。on のときだけ抑止を
                    // restore_success && exact_dec（実際に復元された完全一致）へ読む．
                    let suppress = match &setup_restore {
                        Some(_) => and([restore_success.clone(), exact_dec.clone()]),
                        None => exact_dec.clone(),
                    };
                    self.ts.latch(
                        &format!("{}_armed", obj.id),
                        and([armed_guard, not(&suppress)]),
                    );
                    if let Some(mode) = self.setup_post_save {
                        self.post_save_failures.insert(obj.id.clone(), mode);
                    }
                    // latch 名を登録する（IVAR は非決定なので、保存試行の抑止と job 失敗は
                    // 同じ latch 事実から導き、時点の違う 2 事象にしない）。
                    if let Some(entry) = self.setup_post_other.clone() {
                        self.post_other_by_object.insert(obj.id.clone(), entry);
                    }
                } else {
                    self.save(obj, success.into());
                }
            }
        }
    }

    /// 候補を出力元の状態変数と結び付ける．
    fn path_guard(
        &mut self,
        j: usize,
        arg: &crate::ir::PathInput,
        source: &str,
    ) -> Result<String, String> {
        let r = self.input.jobs[j].run;
        let mut matches = Vec::new();
        use crate::ir::PathSource;
        let selector = match &arg.source {
            PathSource::Symbolic { owner, step, .. } => {
                let available = format!("path_available_{}", arg.value);
                if !self.ts.variables.contains_key(&available) {
                    self.ts.frozen(&available, "boolean", source);
                }
                matches.push(available);
                if *owner != j {
                    matches.push(format!("pc_j{owner} = done"));
                }
                if let Some(s) = step {
                    matches.push(format!("outcome_j{owner}_s{s} = {}", atom("success")));
                }
                return Ok(and(matches));
            }
            PathSource::DirectoryQuery { step, .. } => {
                // 1回の書込みを複数回参照しても同一の結果．失敗・skipでは成立しない．
                let available = format!("cache_directory_available_j{j}_s{step}");
                if !self.ts.variables.contains_key(&available) {
                    self.ts.frozen(&available, "boolean", source);
                }
                return Ok(and([
                    format!("outcome_j{j}_s{step} = {}", atom("success")),
                    available,
                ]));
            }
            PathSource::Needs { job, key } => {
                let owner = self
                    .input
                    .jobs
                    .iter()
                    .position(|n| n.run == r && &n.id == job)
                    .ok_or("path: needsの生産元がありません")?;
                matches.push(format!("pc_j{owner} = done"));
                self.reference(j, &format!("needs.{job}.outputs.{key}"))
            }
            PathSource::Environment { step, key } | PathSource::Output { step, key } => {
                matches.push(format!("outcome_j{j}_s{step} = {}", atom("success")));
                if matches!(&arg.source, PathSource::Environment { .. }) {
                    self.dynamic_env.get(&(j, key.clone())).cloned()
                } else {
                    self.slots.get(&(j, *step, key.clone())).cloned()
                }
            }
        }
        .ok_or_else(|| format!("{}: pathの参照先に対応する状態がありません", source))?;

        matches.push(format!("({selector}) = {}", atom(&arg.value)));
        Ok(and(matches))
    }

    /// job開始，step順，失敗後のskip，post-saveをschedulerの選択へ接続する．
    fn transitions(&mut self) -> Result<(), String> {
        for j in 0..self.input.jobs.len() {
            let job = self.input.jobs[j].clone();
            let r = job.run;
            // actor=0はidleとして残し，job jを動かす入力にはj+1を割り当てる．
            let choose = format!("actor = {}", j + 1);
            // needsのjob IDを全体配列の添字へ解決し，同じrunに属する依存先だけを参照する．
            let needs = self.direct_needs(j);
            // 失敗やskipも完了として待機を解除するが，開始可能かは次の成功条件で別途判定する．
            let needs_done = and(needs.iter().map(|i| finished(*i)));
            // 通常のjobはneedsが全て成功した場合に限り開始する．always/failureなどの明示指定とは区別する．
            let needs_success = self.job_success_condition(j, &needs);
            // 後続workflowは，上流runのpost処理も含む全jobが終端へ到達するまで待つ．
            let upstream_done = if let Some(u) = self.up[r] {
                or([
                    format!("event_r{r} != {}", atom("workflow_run")),
                    and(self.input.workflows[u].jobs.iter().map(|i| finished(*i))),
                ])
            } else if self.up_candidates[r].len() > 1 {
                or([
                    format!("event_r{r} != {}", atom("workflow_run")),
                    or(self.up_candidates[r].iter().map(|u| {
                        and([
                            format!("upstream_r{r} = {u}"),
                            and(self.input.workflows[*u].jobs.iter().map(|i| finished(*i))),
                        ])
                    })),
                ])
            } else {
                "TRUE".into()
            };
            // schedulerがこのjobを選び，依存jobと上流runが終了して初めて開始判定へ進める．
            let capacity = if let Some(limit) = job.max_parallel {
                let active = self
                    .input
                    .jobs
                    .iter()
                    .enumerate()
                    .filter(|(_, other)| other.run == r && other.original_id == job.original_id)
                    .map(|(i, _)| {
                        format!(
                            "(case {} != waiting & !({}) : 1; TRUE : 0; esac)",
                            pc(i),
                            finished(i)
                        )
                    })
                    .collect::<Vec<_>>();
                format!("({}) < {limit}", active.join(" + "))
            } else {
                "TRUE".into()
            };
            let ready = and([
                capacity,
                choose.clone(),
                format!("{} = waiting", pc(j)),
                needs_done,
                upstream_done,
            ]);
            // 最初のworkflowは起動済みなので，後続workflowだけに起動可否の遷移条件を課す．
            let trigger = if r == 0 {
                "TRUE".into()
            } else {
                self.trigger(r)
            };
            // job ifのstatus関数は依存jobの結果を見るため，stepの評価contextを外す．
            self.evaluating_step = None;
            let condition = self.guard(j, &job.condition);
            // 文字列にalways()が含まれるだけではstatus指定とせず，AST内の実際の関数呼出しを調べる．
            let conditional = expression::has_status(&expression::parse(&job.condition));
            let enabled = and([
                trigger,
                condition,
                if conditional {
                    "TRUE".into()
                } else {
                    and([needs_success, not(&format!("cancelled_j{j}"))])
                },
            ]);
            let gate_guard = and(job.call_gates.iter().map(|name| {
                let owner = self
                    .input
                    .jobs
                    .iter()
                    .position(|n| n.run == r && n.id == *name)
                    .unwrap();
                format!("{} = done", pc(owner))
            }));
            let matrix_guard = and(job
                .matrix_conditions
                .iter()
                .map(|(reference, value)| {
                    let actual = self.string_expr(j, &expression::parse(reference));
                    format!("({actual}) = {}", self.literal(value))
                })
                .collect::<Vec<_>>());
            let enabled = if job.call_gates.is_empty() && job.matrix_conditions.is_empty() {
                enabled
            } else {
                and([enabled, gate_guard, matrix_guard.clone()])
            };
            let started = format!("literal_output_started_j{j}");
            if self.ts.variables.contains_key(&started) {
                self.ts
                    .latch(&started, and([ready.clone(), enabled.clone()]));
            }
            if !job.matrix_conditions.is_empty() {
                // 選ばれなかったJSON候補には実jobが存在しない．needsの成功待機を妨げない．
                self.ts.update(
                    &pc(j),
                    and([ready.clone(), not(&matrix_guard)]),
                    "done".into(),
                );
            }
            if let Some(call) = &job.call_completion {
                let gate = self
                    .input
                    .jobs
                    .iter()
                    .position(|n| n.run == r && n.id == call.gate)
                    .ok_or("再利用workflowの開始jobがありません")?;
                let children: Vec<_> = self
                    .input
                    .jobs
                    .iter()
                    .enumerate()
                    .filter(|(_, n)| {
                        n.run == r
                            && call
                                .children
                                .iter()
                                .any(|id| n.id == *id || n.original_id == *id)
                    })
                    .map(|(i, _)| i)
                    .collect();
                let failed = self.propagated_failures(children.iter().copied());
                let cancelled = or(children.iter().map(|i| format!("{} = cancelled", pc(*i))));
                // gateがskipなら呼出し全体もskip．子のskipだけではworkflow全体を失敗にしない．
                let result = format!(
                    "case cancelled_j{j} : cancelled; {} != done : {}; {failed} : failed; {cancelled} : cancelled; TRUE : done; esac",
                    pc(gate),
                    pc(gate)
                );
                self.ts.update(&pc(j), ready.clone(), result);
                self.ts
                    .constraints
                    .push(format!("{choose} -> {} = waiting", pc(j)));
                continue;
            }
            self.ts.update(
                &pc(j),
                and([ready.clone(), enabled.clone()]),
                if job.steps.is_empty() {
                    "done".into()
                } else {
                    "s0".into()
                },
            );
            self.ts.update(
                &pc(j),
                and([ready, not(&enabled)]),
                format!("case cancelled_j{j} : cancelled; TRUE : skipped; esac"),
            );
            // 各jobの待機・step・post位置でだけactor選択を許し，終端jobを無意味に実行し直さない．
            let mut legal = vec![format!("{} = waiting", pc(j))];
            // キー候補が複数でも，元のCache stepに対応するpost hookは1回だけ実行する．
            let mut by_step: BTreeMap<usize, Vec<SharedObject>> = BTreeMap::new();
            for object in self.objects.iter().filter(|o| o.job == Some(j) && o.post) {
                // post hook は宣言 object のみ（初期 remote Cache 在庫は job を持たない）．
                if let Some(step) = object.step {
                    by_step.entry(step).or_default().push(object.clone());
                }
            }
            let post_hooks: Vec<_> = by_step.into_values().rev().collect();
            let has_post = !post_hooks.is_empty();
            for index in 0..post_hooks.len() {
                legal.push(format!("{} = post{index}", pc(j)));
            }
            for (s, step) in job.steps.iter().enumerate() {
                self.evaluating_step = Some(s);
                // このstepのenvと，それまでに保存されたoutput/statusでifを評価する．
                let condition = self.guard(j, &step.condition);
                let special = expression::has_status(&expression::parse(&step.condition));
                let enabled = and([
                    condition,
                    if special {
                        "TRUE".into()
                    } else {
                        and([
                            not(&format!("had_failure_j{j}")),
                            not(&format!("cancelled_j{j}")),
                        ])
                    },
                ]);
                let enabled = match step.parallel {
                    Some(g) => g.enabled(j, s, enabled),
                    None => enabled,
                };
                let at = match step.parallel {
                    Some(g) => self.parallel_selection(g, j, s, &enabled),
                    None => format!("{} = s{s}", pc(j)),
                };
                legal.push(at.clone());
                // actorと現在PCが一致するstepだけがこの遷移で進む．別jobのstep更新は起こさない．
                let selected = and([choose.clone(), at]);
                // 実行される条件と，さらに成功する条件を分離し，skipを実行失敗と混同しない．
                let (selected, enabled) = self.overwrite_phases(j, s, step, selected, enabled)?;
                let execute = and([selected.clone(), enabled.clone()]);
                // 明示したoperation_outcomeがあれば固定し，なければ遷移入力operation_successで成否を探索する．
                let outcome = if job.unresolved_call.is_some() {
                    // 呼出し元の通常stepの成否を固定しても，原本のない呼出しは未確定．
                    "operation_success".into()
                } else {
                    self.restrictions
                        .operation_outcome
                        .map(b)
                        .unwrap_or("operation_success".into())
                };
                // 成否入力に加え，upload元の存在やdownloadの認証等，操作固有の前提も要求する．
                let mut success_condition = vec![outcome.clone()];
                // パスの候補は解析時に求める．保存・取得の可否は，SMV上で先行する
                // command fileの反映後の値と実行結果が一致したときだけ認める．
                let mut effect_execute = execute.clone();
                let mut path_enabled = enabled.clone();
                if !step.path_inputs.is_empty() || !step.path_cases.is_empty() {
                    let mut fixed = Vec::new();
                    for arg in &step.path_inputs {
                        fixed.push(self.path_guard(j, arg, &step.source)?);
                    }
                    if !step.path_cases.is_empty() {
                        if step.operations.len() != step.path_cases.len() {
                            return Err("pathの候補と操作が対応しません".into());
                        }
                        let mut cases = Vec::new();
                        for (i, arg) in step.path_cases.iter().enumerate() {
                            let name = path_case(j, s, i);
                            let test = self.path_guard(j, arg, &step.source)?;
                            self.ts.defines.insert(name.clone(), test);
                            cases.push(name);
                        }
                        fixed.push(or(cases));
                    }
                    let guard = format!("path_ready_j{j}_s{s}");
                    self.ts.defines.insert(guard.clone(), and(fixed));
                    effect_execute = and([execute.clone(), guard.clone()]);
                    path_enabled = and([enabled.clone(), guard.clone()]);
                    success_condition.push(guard);
                }
                // setup Action の restore API 失敗事象（`--setup-restore-failure` のときだけ立つ）。
                // 公式の帰属を分ける: main 失敗系（node/dotnet/java 主 Cache）は成否条件へ織り込んで
                // step を失敗させ，警告継続系（python/go/JDK）は成否条件を汚さず Cache の効果だけ止める
                // （効果側は `cache_operation` が `self.setup_restore` を読む）。
                // TD-2: 失敗事象は**操作別**に持つ。同一 step の主 Cache と JDK/wrapper を
                // 単一の自由入力でまとめない。step 内で唯一の失敗事象操作のときだけ旧名
                // `setup_restore_failure_j<j>_s<s>` を保つ（既存の恒久検査・凍結証拠の式名）。
                self.setup_restore = None;
                self.setup_post_save = None;
                self.setup_post_other = None;
                let restore_ops: Vec<usize> = step
                    .operations
                    .iter()
                    .enumerate()
                    .filter_map(|(n, op)| {
                        matches!(
                            op,
                            Operation::Cache {
                                restore: true,
                                restore_error: Some(_),
                                ..
                            }
                        )
                        .then_some(n)
                    })
                    .collect();
                let mut restore_var_for: std::collections::BTreeMap<
                    usize,
                    (String, SetupRestoreError),
                > = std::collections::BTreeMap::new();
                for (rank, &n) in restore_ops.iter().enumerate() {
                    let mode = match &step.operations[n] {
                        Operation::Cache {
                            restore_error: Some(mode),
                            ..
                        } => *mode,
                        _ => continue,
                    };
                    let var = if restore_ops.len() == 1 {
                        format!("setup_restore_failure_j{j}_s{s}")
                    } else {
                        format!("setup_restore_failure_j{j}_s{s}_op{rank}")
                    };
                    self.ts.input(&var, "boolean");
                    // 失敗事象は IVAR（NuSMV は CTL 式に input 変数を含められない）なので、
                    // 「この操作で restore が失敗した」を状態 latch として観察可能にする。
                    let latch = if restore_ops.len() == 1 {
                        format!("setup_restore_failed_j{j}_s{s}")
                    } else {
                        format!("setup_restore_failed_j{j}_s{s}_op{rank}")
                    };
                    self.ts.boolean(&latch, false, &step.source);
                    self.ts.latch(&latch, and([execute.clone(), var.clone()]));
                    if mode == SetupRestoreError::MainFail {
                        success_condition.push(not(&var));
                    }
                    restore_var_for.insert(n, (var, mode));
                }
                // Cache API 以外の post 例外（python の state 解析 / java の GPG home 削除）は
                // step 単位の別事象として立てる（TD-1: Cache API 例外と混ぜない）。
                let other_mode = step.operations.iter().find_map(|op| match op {
                    Operation::Cache {
                        post_other_error: Some(mode),
                        ..
                    } => Some(*mode),
                    _ => None,
                });
                if let Some(mode) = other_mode {
                    let var = format!("setup_post_other_failure_j{j}_s{s}");
                    self.ts.input(&var, "boolean");
                    self.ts.boolean(
                        &format!("setup_post_other_failed_j{j}_s{s}"),
                        false,
                        &step.source,
                    );
                    self.ts.latch(
                        &format!("setup_post_other_failed_j{j}_s{s}"),
                        and([execute.clone(), var.clone()]),
                    );
                    self.setup_post_other = Some((
                        var.clone(),
                        format!("setup_post_other_failed_j{j}_s{s}"),
                        mode,
                    ));
                }
                for op in &step.operations {
                    if let Operation::Cache {
                        save_api_failure: Some(mode),
                        ..
                    } = op
                    {
                        self.setup_post_save = Some(*mode);
                    }
                }
                let mut cache_miss = None;
                for (index, op) in step.operations.iter().enumerate() {
                    // 同じstepの異なるパスでは，選択された1件の成否だけを求める．
                    // Artifactの保存は全候補のguard付きの和，取得は取得先によらない．
                    if !step.path_cases.is_empty()
                        && index > 0
                        && !matches!(op, Operation::Cache { .. })
                    {
                        continue;
                    }
                    if let Operation::Cache {
                        key,
                        path,
                        restore_keys,
                        save,
                        restore: true,
                        fail_on_miss: true,
                        ..
                    } = op
                    {
                        let found = self.cache_restore_found(j, s, path, key, restore_keys, *save);
                        let ready = if step.path_cases.is_empty() {
                            found
                        } else {
                            or([not(&path_case(j, s, index)), found])
                        };
                        let miss = and([effect_execute.clone(), outcome.clone(), not(&ready)]);
                        cache_miss = Some(match cache_miss {
                            Some(previous) => or([previous, miss]),
                            None => miss,
                        });
                        success_condition.push(ready);
                    }
                    match op {
                        Operation::Program { program } => {
                            success_condition.push(self.lower_program(j, s, program, &execute)?);
                        }
                        Operation::Upload {
                            name,
                            paths: _,
                            if_no_files_found,
                            overwrite,
                            ..
                        } => {
                            let candidates = self.artifact_save_candidates(j, s, name);
                            self.upload_presence(j, s, &path_enabled, &candidates);
                            let choices = candidates
                                .into_iter()
                                .map(|(object, selection)| {
                                    let present = self.save_present(j, &object);
                                    let duplicates = or(self
                                        .objects
                                        .iter()
                                        .filter(|o| {
                                            !o.cache
                                                && self.object_run(o) == Some(r)
                                                && !(o.job == Some(j) && o.step == Some(s))
                                        })
                                        .filter_map(|o| {
                                            Some(symbolic::guard(
                                                o.id.clone(),
                                                self.names.equal(&o.name, &object.name)?,
                                            ))
                                        }));
                                    let collision = if *overwrite
                                        && !self.restrictions.split_artifact_overwrite
                                    {
                                        let deletion = self.overwrite_delete_input(j, s);
                                        or([not(&duplicates), deletion])
                                    } else {
                                        not(&duplicates)
                                    };
                                    // 検索0件ならToolkitの名前検査には進まない．
                                    // 解決済みの候補単位で拒否し，他の選択肢は保存可能なまま残す．
                                    let found = if artifact_name::forbidden_in_upload(&object.name)
                                    {
                                        "FALSE".to_owned()
                                    } else {
                                        and([present.clone(), collision])
                                    };
                                    let ready = if if_no_files_found == "error" {
                                        found
                                    } else {
                                        or([not(&present), found])
                                    };
                                    // 例外は「検索できたが0件」と異なり warn/ignore でも失敗する。
                                    let ready = match self.selector_errors.get(&object.id) {
                                        Some(error) => and([not(error), ready]),
                                        None => ready,
                                    };
                                    match selection {
                                        Some(guard) => and([guard, ready]),
                                        None => ready,
                                    }
                                })
                                .collect();
                            success_condition.push(selector_guard(choices));
                        }
                        Operation::MergeArtifacts { .. } => {
                            // 公式は pattern に一致する Artifact が 0 件なら throw して step 失敗
                            // （merge-artifacts.ts L34-36 → merge/index.ts L4-6 の setFailed）。
                            // download-artifact の候補 0 件（warning で成功）とは逆なので、候補の存在を
                            // step 成否そのものへ繋ぐ。候補が条件付き保存で実行時に居なくなるときも、
                            // 同じ guard が失敗を作る（候选 0 件を成功として建模しない）。
                            let plan = self.merge_plan_for(j, s);
                            let candidates = match &plan {
                                Some((_, plan)) if !plan.candidates.is_empty() => {
                                    or(plan.candidates.iter().cloned())
                                }
                                // pattern に当たり得る object が無いときは常に失敗する。
                                _ => "FALSE".into(),
                            };
                            success_condition.push(candidates);
                            // 候補が1件あっても、展開した中身をそのまま再保存できるとは限らない。
                            // 宛先衝突（同一宛先・dir/file 反転）と file 0 件は公式の失敗、
                            // 候補内容を列挙できないときは成否未決定（自由入力）とする。
                            if let Some((_, plan)) = &plan {
                                if !plan.reusability.is_empty() {
                                    success_condition.push(plan.reusability.clone());
                                }
                            }
                            // merge の再アップロードは options を立てないので overwrite を渡せず（merge/action.yml
                            // に入力がない）、公式の upload-artifact は overwrite 既定 false で「同名 Artifact が
                            // 既にあれば失敗する」（README.md L100-104）。@actions/artifact 6.3.1 の側には同名の
                            // クライアントチェックは無く（artifact631/ul.js L53-69 は CreateArtifact を呼ぶだけ）、
                            // 同名拒否は backend の CreateArtifact 応答側なので原本では追えていない。よって同名
                            // 既存の再保存は失敗経路に乗せる。候補の削除は再保存の成功後
                            // （merge-artifacts.ts L81-87）なので、候補自身や前 step の同名 object はこの時点で
                            // 消えていない。
                            if let Some((object, _)) = &plan {
                                if artifact_name::forbidden_in_upload(&object.name) {
                                    // Mergeは作成成功後にだけ元のArtifactを削除する．
                                    success_condition.push("FALSE".into());
                                }
                                let duplicates = or(self
                                    .objects
                                    .iter()
                                    .filter(|o| {
                                        !o.cache
                                            && self.object_run(o) == Some(r)
                                            && o.id != object.id
                                    })
                                    .filter_map(|o| {
                                        Some(symbolic::guard(
                                            o.id.clone(),
                                            self.names.equal(&o.name, &object.name)?,
                                        ))
                                    }));
                                success_condition.push(not(&duplicates));
                            }
                        }
                        Operation::Read { path } | Operation::Copy { from: path, .. } => {
                            success_condition.push(self.file(j, path));
                        }
                        Operation::Cache {
                            key,
                            save: true,
                            restore,
                            ..
                        } if expression::step_output_template(key).is_some() => {
                            if !restore && self.cache_primary_key_source(j, s, key).is_some() {
                                continue;
                            }
                            // 実行時のoutputが空・未解決なら，名前付き保存を成立させない．
                            let choices = self
                                .save_selectors(j, s, key)
                                .into_iter()
                                .filter_map(|(_, guard)| guard)
                                .collect();
                            success_condition.push(selector_guard(choices));
                        }
                        Operation::Download {
                            name,
                            upstream,
                            authenticated,
                            source_run,
                            digest_mismatch,
                            collection,
                            ..
                        } => {
                            let source = self.download_source(
                                r,
                                *upstream,
                                source_run.as_deref(),
                                *authenticated,
                            );
                            // workflow_run.idを認証付きで参照する場合，別イベントでは上流の
                            // 取得を成功させない．復元効果と同じ条件を単一取得と一覧に適用する．
                            if *upstream
                                && *authenticated
                                && self.input.workflows[r]
                                    .triggers
                                    .iter()
                                    .any(|t| t.event != "workflow_run")
                            {
                                success_condition
                                    .push(format!("event_r{r} = {}", atom("workflow_run")));
                            }
                            if let Some(selector) = collection {
                                // 公式は候補一覧を Actions API で取ってから展開する。token 未指定や
                                // actions 権限不足は API 呼び出しの失敗（401/403）であり、名前不一致0件
                                // （正常応答）とは違う。後続 step へ進ませず、取得 effect と同じ条件を掛ける。
                                let api_allowed = if source.iter().any(|(source, _)| *source != r) {
                                    and([b(*authenticated), self.artifact_access(j, s)])
                                } else {
                                    "TRUE".into()
                                };
                                success_condition.push(api_allowed);
                                // 実際に存在する候補（object の存在・取得元 run・selector 条件の積）。
                                // 成否・件数ともこの式から導き、compile 時の候補配列の長さでは決めない。
                                let present = or(self
                                    .collection_candidates(j, s, selector, &source)
                                    .into_iter()
                                    .map(|(_, obj, selection)| {
                                        and([obj.id].into_iter().chain(selection))
                                    }));
                                if let ArtifactCollection::Ids {
                                    steps,
                                    single_token,
                                    fallback_pattern: _,
                                } = selector
                                {
                                    // IDs 経路の throw（一覧を ID で絞って1件も無ければ失敗）は
                                    // 「入力が空でないとき」だけ起こる。単一 token が空文字に展開されて
                                    // 入力全体が空になるときだけ IDs 経路自体に入らず一覧経路なので、
                                    // そのときだけ候補0件でも成功する（併記された pattern で絞った結果が
                                    // 0件でも公式は成功する）。カンマが残る入力は展開後も空でないので、
                                    // 候補0件は公式の throw（step 失敗）のままとする。
                                    let issued_ok = if *single_token {
                                        or([
                                            present.clone(),
                                            not(&self.ids_output_issued(j, s, steps)),
                                        ])
                                    } else {
                                        present.clone()
                                    };
                                    success_condition.push(issued_ok);
                                }
                                if digest_mismatch.as_deref() == Some("error") {
                                    // digest 検査は実際に受け取った物に対して起きる。件数は object の存在・
                                    // 取得元 run・selector guard から導き、候補配列の長さでは決めない。
                                    self.ts.defines.insert(
                                        format!("artifact_received_j{j}_s{s}"),
                                        and([
                                            execute.clone(),
                                            and(success_condition.clone()),
                                            present.clone(),
                                        ]),
                                    );
                                    let matches = format!("artifact_digest_matches_j{j}_s{s}");
                                    self.ts.input(&matches, "boolean");
                                    // 0件は検査対象がないため成功。1件以上は matches で成否を分ける。
                                    success_condition.push(or([not(&present), matches]));
                                }
                            } else {
                                let choice = format!("choice_j{j}_s{s}");
                                self.ts
                                    .input(&choice, &format!("0..{}", self.objects.len()));
                                let matches = self.artifact_candidates(j, s, name, &source);
                                let candidates =
                                    or(matches.iter().map(|(index, obj, name_guard)| {
                                        and([obj.id.clone(), format!("{choice} = {index}")]
                                            .into_iter()
                                            .chain(name_guard.clone()))
                                    }));
                                let auth = if source.iter().any(|(source, _)| *source != r) {
                                    and([b(*authenticated), self.artifact_access(j, s)])
                                } else {
                                    "TRUE".into()
                                };
                                if self.restrictions.require_artifact_selection
                                    && !matches.is_empty()
                                {
                                    // 条件を満たす実在候補の中からだけ選ぶ．権限・存在・実行は強制せず，
                                    // 消失やサービス障害を許す従来側とも比較できるようにする．
                                    let available =
                                        or(matches.into_iter().map(|(_, obj, name_guard)| {
                                            and(std::iter::once(obj.id).chain(name_guard))
                                        }));
                                    let needed = and([
                                        effect_execute.clone(),
                                        outcome.clone(),
                                        auth.clone(),
                                        available,
                                        if *upstream {
                                            format!("event_r{r} = {}", atom("workflow_run"))
                                        } else {
                                            "TRUE".into()
                                        },
                                    ]);
                                    self.ts
                                        .constraints
                                        .push(format!("{needed} -> {candidates}"));
                                }
                                let ready = and([candidates, auth]);
                                if digest_mismatch.as_deref() == Some("error") {
                                    // 配送・展開の完了と，後段のdigest検査によるstep成否を分ける．
                                    self.ts.defines.insert(
                                        format!("artifact_received_j{j}_s{s}"),
                                        and([
                                            execute.clone(),
                                            and(success_condition.clone()),
                                            ready.clone(),
                                        ]),
                                    );
                                    let matches = format!("artifact_digest_matches_j{j}_s{s}");
                                    self.ts.input(&matches, "boolean");
                                    success_condition.push(matches);
                                }
                                success_condition.push(ready);
                            }
                        }
                        _ => {}
                    }
                }
                let outcome = and(success_condition);
                // 実行条件と操作前提・成否が全て成立したときだけ，成功時の効果を適用する．
                let success = and([execute.clone(), outcome.clone()]);
                let failure = and([execute.clone(), not(&outcome)]);
                // 全出力で同じ行を選ぶ．未実行・失敗なら空文字のまま．
                for (i, row) in step.matrix_output_rows.iter().enumerate() {
                    let active = if step.matrix_output_rows.len() == 1 {
                        success.clone()
                    } else {
                        and([success.clone(), format!("matrix_row_j{j}_s{s} = {i}")])
                    };
                    for (key, value) in row {
                        let symbol = &self.slots[&(j, s, key.clone())];
                        self.ts.update(symbol, active.clone(), atom(value));
                    }
                }
                let primary_key = format!("cache_primary_key_j{j}_s{s}");
                if self.ts.variables.contains_key(&primary_key) {
                    // 主キーは検索前に公開する．失敗時は公開の前後どちらで失敗したかを探索する．
                    // 検索結果が空で失敗する場合も，検索前に設定した主キーは残る．
                    let mut published = cache_miss
                        .map_or_else(|| success.clone(), |miss| or([success.clone(), miss]));
                    if self.restrictions.operation_outcome != Some(true) {
                        let after_output = format!("restore_failed_after_output_j{j}_s{s}");
                        self.ts.input(&after_output, "boolean");
                        published = or([published, and([failure.clone(), after_output])]);
                    }
                    self.ts.latch(&primary_key, published);
                }
                for role in ["outcome", "conclusion"] {
                    let target = format!("{role}_j{j}_s{s}");
                    self.ts.update(&target, success.clone(), atom("success"));
                    self.ts.update(
                        &target,
                        failure.clone(),
                        atom(if role == "conclusion" && step.continue_on_error {
                            "success"
                        } else {
                            "failure"
                        }),
                    );
                    self.ts.update(
                        &target,
                        and([selected.clone(), not(&enabled)]),
                        atom("skipped"),
                    );
                }
                if let Some(group) = step.parallel {
                    let propagated = if step.continue_on_error {
                        "FALSE".to_owned()
                    } else {
                        failure
                    };
                    self.join_uploads(j, s, group, selected, propagated, has_post);
                } else {
                    // step失敗後もPCを進め，通常stepをskipし，always()/failure()のstepは評価できる．
                    if !step.continue_on_error {
                        if job.fail_fast && !job.continue_on_error {
                            for (other, sibling) in self.input.jobs.iter().enumerate() {
                                if other != j
                                    && sibling.run == r
                                    && sibling.original_id == job.original_id
                                {
                                    self.ts.latch(
                                        &format!("cancelled_j{other}"),
                                        and([failure.clone(), not(&finished(other))]),
                                    );
                                }
                            }
                        }
                        self.ts.latch(&format!("had_failure_j{j}"), failure);
                    }
                    // 最後でなければ次stepへ進み，最後なら失敗履歴とpost処理の有無から終端を決める．
                    let next = if s + 1 < job.steps.len() {
                        format!("s{}", s + 1)
                    } else {
                        format!(
                            "case cancelled_j{j} : cancelled; had_failure_j{j} | ({} & !{}) : failed; TRUE : {}; esac",
                            if step.continue_on_error {
                                "FALSE"
                            } else {
                                &enabled
                            },
                            outcome,
                            if has_post { "post0" } else { "done" }
                        )
                    };
                    self.ts.update(&pc(j), selected, next);
                }
                // このstepに対応する操作へ，同じexecute/successの式を渡して更新規則を追加する．
                // 失敗事象の自由入力は**操作単位**で割り当てる（TD-2: 同一 step の
                // 主 Cache / wrapper / JDK で別事象を別 IVAR にする）．
                for (n, op) in step.operations.iter().enumerate() {
                    self.setup_restore = restore_var_for.get(&n).cloned();
                    self.setup_post_save = match op {
                        Operation::Cache {
                            save_api_failure: Some(mode),
                            ..
                        } => Some(*mode),
                        _ => None,
                    };
                    if step.path_cases.is_empty() {
                        self.operation(j, s, op, &success, &effect_execute);
                    } else if matches!(op, Operation::Upload { .. }) {
                        if n == 0 {
                            self.operation(j, s, op, &success, &effect_execute);
                        }
                    } else {
                        let case = path_case(j, s, n);
                        self.operation(
                            j,
                            s,
                            op,
                            &and([success.clone(), case.clone()]),
                            &and([effect_execute.clone(), case]),
                        );
                    }
                }
            }
            self.ts
                .constraints
                .push(format!("{choose} -> {}", or(legal)));
            // TD-6（レビュー WEND-1）: 終端で失敗履歴を見るかどうかは、**job 全体の post hook**
            // を見て決める。ApiSetFailed（node / dotnet）または独立 post 例外源（python の
            // state 解析・java の GPG home 削除）を 1 つも持たない job は post 中に
            // had_failure_j が立たないので、従来の done 出力をそのまま保つ
            // （既定 off の生成 bytes を変えない）。最後の hook だけの局所条件には戻さない。
            let post_can_fail = post_hooks.iter().flatten().any(|obj| {
                self.post_save_failures.get(&obj.id) == Some(&SetupSaveError::ApiSetFailed)
                    || self.post_other_by_object.contains_key(&obj.id)
            });
            // post hookを逆順に1つずつ処理し，最後の保存を終えてからrun完了を公開する．
            for (index, objects) in post_hooks.iter().enumerate() {
                let selected = and([choose.clone(), format!("{} = post{index}", pc(j))]);
                // FR-2: この post 遷移で had_failure_j を arm する項をため、job 終端の
                // pc 選択に使う。had_failure latch は 1 tick 遅れるため、最後の post で
                // 立ち上げる失敗だけでは pc=done と食い違う（review FR-2）。
                let mut post_fail_now: Vec<String> = Vec::new();
                for obj in objects {
                    let base = and([
                        selected.clone(),
                        format!("{}_armed", obj.id),
                        not(&format!("cancelled_j{j}")),
                    ]);
                    // TD-1: Cache API 以外の post 例外（python の state 解析 / java の GPG home 削除）。
                    // Cache API 失敗とは**別の自由入力**で、帰属も独立に決める。
                    let other = self.post_other_by_object.get(&obj.id).cloned();
                    // FR-1: 保存前の例外は saveCache 呼び出しに至らない（cache-save.ts:36 → :20-23）。
                    // 試行（attempt）だけでなく**保存効果（Cache entry 作成）も同一条件で止める**。
                    // latch だけでなく IVAR 自体でも同一 tick を止める。sticky な attempt/保存の
                    // 後から other が立つ実行でも「試行なし・保存物なし」を保証する
                    // （latch は状態なので 1 tick 遅れるため IVAR 成立時も止める）。
                    let before_save_guard = match &other {
                        Some((ovar, olatch, SetupPostOtherError::SetFailedBeforeSave)) => {
                            and([base.clone(), not(olatch), not(ovar)])
                        }
                        _ => base.clone(),
                    };
                    let attempt_guard = before_save_guard.clone();
                    let mut guard = before_save_guard;
                    if let Some(mode) = self.post_save_failures.get(&obj.id).copied() {
                        // post 保存 API 失敗事象（--setup-post-save-failure のときだけ立つ）。
                        // IVAR なので CTL 式には含めず、attempt / failed の latch を観察用にする。
                        // 失敗が立った実行では object（Cache entry）を作成しない。
                        let ivar = format!("setup_post_save_failure_{0}", obj.id);
                        self.ts.input(&ivar, "boolean");
                        for name in [
                            format!("setup_post_save_attempt_{}", obj.id),
                            format!("setup_post_save_failed_{}", obj.id),
                        ] {
                            self.ts.boolean(&name, false, &format!("post hook j{j}"));
                        }
                        self.ts.latch(
                            &format!("setup_post_save_attempt_{}", obj.id),
                            attempt_guard.clone(),
                        );
                        self.ts.latch(
                            &format!("setup_post_save_failed_{}", obj.id),
                            and([attempt_guard, ivar.clone()]),
                        );
                        guard = and([guard, not(&ivar)]);
                        if mode == SetupSaveError::ApiSetFailed {
                            // 公式: 例外が post run() の catch に届き setFailed（node / dotnet）。
                            // 警告継続系（python / java / go / JDK）は job 成否を立てない。
                            // FR-2: 同じ項を post_fail_now にも入れ、この遷移で立つ失敗でも
                            // 終端 pc が failed へ進むようにする。
                            let fail_now = and([base, ivar]);
                            post_fail_now.push(fail_now.clone());
                            self.ts.latch(&format!("had_failure_j{j}"), fail_now);
                        }
                    }
                    if let Some((_, olatch, _)) = &other {
                        // 両 variant とも公式は setFailed（python cache-save.ts:20-23 /
                        // java cleanup-java.ts:18-23）。SetFailedIndependent は保存を止めない
                        // （java は removeGpgHome の失敗後も ignoreError(saveCaches()) を続ける）。
                        let fail_now = and([selected.clone(), olatch.clone()]);
                        post_fail_now.push(fail_now.clone());
                        self.ts.latch(&format!("had_failure_j{j}"), fail_now);
                    }
                    self.save(obj, guard);
                }
                // FR-2: 最後の post で失敗が残る（またはこの遷移で立つ）実行は job を
                // failed 終端へ進める。pc=done は成功の事実であり、既定 needs の後続 job
                // と success()/failure() の評価はこれを信用する。had_failure は履歴を、
                // post_fail_now は同一遷移で arm される失敗を見る。
                // TD-6（review で再現）: 失敗源がある job（post_can_fail）の最後の hook では、
                // post_fail_now が空でも had_failure_j を見る。step0=setup-go（警告継続のみ）
                // + step1=setup-node（ApiSetFailed）のように失敗源が前段 hook にある並びで、
                // 前段の setFailed を無視して pc=done になり、既定 needs の後続 job が
                // 成功していた（groupA/repro_multi_post_hook_terminal2-v3）。
                // 失敗源が job 中に無いときは上の分岐で従来の done を保つ。main 終端が
                // had_failure_j を検査してから post へ進むので、この条件の下では post 中に
                // 新しい失敗履歴は立たない（had_failure_j は前段 hook 分の履歴のみ）。
                let next = if index + 1 < post_hooks.len() {
                    format!("post{}", index + 1)
                } else if !post_can_fail {
                    // 失敗源の無い job: 器導入前と同じ done 直進（既定 off の bytes 互換）。
                    "done".into()
                } else {
                    let fail =
                        or(std::iter::once(format!("had_failure_j{j}")).chain(post_fail_now));
                    format!("case {fail} : failed; TRUE : done; esac")
                };
                self.ts.update(&pc(j), selected, next);
            }
        }
        Ok(())
    }
}
