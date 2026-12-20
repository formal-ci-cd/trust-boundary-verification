# 第78回　外部PRの仮定と，前回の評価単位の再点検

**第77回の97件はすべて同じrun内での受信である．** 既存標本を二つの独立したWorkflowの受渡し評価にそのまま使えないため，[脅威モデル](../../../docs/provenance/threat-model.md)に合わせ，生成側runと固定した受信側runを分ける．これは第77回の結果を見てから行った対象の見直しである．

## 1．前回のモデルが含む範囲

[集計](units.json)は第76回の保存済み対応表と第77回の照会記録を再利用した．4設定すべてで階層展開に成功した971入力は各1 run．主系列の13,315受信候補は同じjobが17，同じrunの別jobが13,298，別runが0．別jobだけが候補の110入力中94件，同じjobの候補も含む4入力中3件で受信が成立した．後者の3件でどちらの候補が成立したかは集約命題から判定しない．

これは入力の構成に関する集計であり，実際のリポジトリに別のWorkflowが存在しないことを意味しない．参照先の再利用WorkflowやComposite Actionを展開しても，別のrunを追加したことにはならない．

## 2．実装との対応

|条件|現在の変換器で確認できること|P2で追加確認すること|
|---|---|---|
|起点|[influence](../../../src/compiler.rs) は pull_request の影響を広めに認める．同一リポジトリのPRも含む|fork，イベント，実行許可を独立に固定する．PRから実際に変更できる範囲と仮定を区別する|
|受信側|[trigger，download_source](../../../src/compiler.rs) が上流と対象runを選ぶ|受信側の版がPRから独立である根拠を記録．先行runが入力外なら不足とする|
|保存物|[observe_member_receipts](../../../src/compiler/boundary.rs) は配置に使う効果とメンバーの存在・由来を結ぶ|同一メンバー，復元先，複数候補，保存世代の対応を点検する．物全体のフラグでは代用しない|
|権限|[permission](../../../src/compiler.rs) と受信地点の scoped_write で対象権限を分ける|既定権限に依存する入力は設定ごとの仮定として分ける．管理者による承認はモデル外の前提|
|生成側の変更|固定した合成入力対を変換できる|任意の生成側YAMLの全変更を含む保証はない．方式Bの有限範囲を明示する|

## 3．小規模な対照

[追加した二つの回帰試験](../../../tests/regression/member_receipts.rs)は固定した無害な文字列と入力対を使う．NuSMVの初期状態と全域性を確認した．外部forkへの書込み権限付与は無効．後続で内容を読まない例を用いた．

|生成側|受信側contents|Artifactの指定メンバー受信|従来の未信頼印|forkかつ未信頼印かつ受信側write|
|---|---|---|---|---|
|外部forkのPR|write|到達|到達|到達|
|外部forkのPR|read|到達|到達|不達|
|同一リポジトリのPR|write|到達|到達|不達|
|push|write|到達|不達|不達|

4条件とも権限付き利用は不達．これはモデルの印に関する対照であり，固定文字列の悪意や内容の改変を検証していない．Cacheの対照は2条件．外部PRのマージ参照からmainへの転送は不達，mainでのpushからmainへの転送は到達．どちらも保存は到達した．Cache側は物単位の転送を調べた．

## 4．再現

基準は 44049d7 に上記試験を追加した版．XEONのオフライン環境で2試験の後，workspace全体720件通過，既存の除外2件．fmtとClippyも成功．監査ログは手元の `outputs/provenance-v78/` に保存した．

~~~sh
cargo test --offline --locked --test regression threat_model_ -- --test-threads=2
cargo fmt --all -- --check
cargo clippy --workspace --offline --locked --all-targets -- -D warnings
cargo test --workspace --offline --locked -- --test-threads=10
python3 experiments/provenance/v78/units.py /out/stage76/final/oss /out/stage77 /out/stage78/units.json
~~~

[units.py](units.py)は保存済みの表をハッシュで固定し，jobのrun番号とWorkflow側のjob一覧を相互照合する．取得したOSSのコードは実行しない．
