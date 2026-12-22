# 第187回　保存物の世代と受信箇所を指定して検査する

[判定契約](plan.md) ／ [事前の期待20対](../v186/README.md) ／ [初回](first.json) ／ [仮定の対照](premise.json)

## 操作

`--trace-run-pair 0:1 --trace-pr-placement generations` を追加した．通常の `workflow-smv verify` でSMV内の全CTL式を検査する．`--safety-only bdd-stages` は従来の集約4式に限り，世代別の問いには答えない．

~~~sh
B=target/release/workflow-smv
"$B" compile source.yml reader.yml --scenario settings.json --trace-run-pair 0:1 --trace-pr-placement generations --output pair.smv
"$B" verify pair.smv --log result.log --dynamic-reordering
~~~

受信先と保存箇所の対応は `pair.smv.map.json` の `run_pair.artifact_queries` にある．保存操作のobject IDから `saves`，受信記号から `restored` と `writable` を引き，記号の前に `no_` を付けた名前の式を照合する．これらの AG 否定の式で false は到達を表す．主式は従来の集約値で，世代を混ぜない判定には個別式を使う．

`branches` では，同じ生成job，同じモデル上の名前，同じ受信job・step・宛先を持つ2世代について，先の保存直後を調べる．対象は通常のArtifact，動的な異なる名前が特定の実行で一致する場合まで組を作るものではない．並列ジョブ間の世代順もここでは決めない．1組当たり前提状態の到達，同時受信履歴の到達，共通の状態からの分岐の3式．分岐式は `no_branch_property` で引く．履歴は保持されるので，別経路を主張するときは同じ実行で両方届く場合がないかも検査する．

## 初回の結果を保持する

|対象|入力設定|通常モードから既存の式・状態遷移を保持|期待全一致|期待と差|変換停止|
|---|---:|---:|---:|---:|---:|
|第181回の36対，head設定3種|108|108|108|0|0|
|新規20対，入力の存在制約なし|20|19|14|5|1|
|同じ20対，入力ありを明示|20|19|19|0|1|
|同じ20対，除外後も非空と仮定|20|19|19|0|1|

異なる設定の結果を足して入力数とはしない．各行の到達をNuSMVで検査した．追加のDEFINE行とCTLSPEC行だけを除くと，従来の objects と同じSMVになることを確認した．前提に合わせ，両方の実行を対象にする研究上の検査では取消しを禁止した．新規入力の主な事前前提は「各保存入力は存在する」なので，初回の制約なしは過大近似への感度試験である．全ての検査済み入力に初期Cache空の診断あり．新規入力にはこの時点でprintfのShell契約と領域未表現の診断もあり，ファイル内容やサービス上での実行結果の一致は保証しない．

- 08，12，15，18，20は制約なしで正例側にずれた．入力存在を要求すると5件とも解消した．この差はCSV等への転記誤りではなく，モデルに許される実行の差である．
- 04は上流名が別のWorkflowを指し，既存の objects 変換が受信候補なしで停止した．集計器はこの段階で止めたので，generations の成功にも不達にも数えていない．
- 旧108設定との一致は第181回の設計時の期待と新しい実装の間の一致を指す．元の全照会のバイト同一性を意味しない．

## 再現

このディレクトリの初版のコミットに固定し，NuSMV 2.7.0，Python 3.11以降で実行する．後続のShell対応によって初回結果が変わる可能性がある．再生成した実行物のハッシュは環境に依存する．

~~~sh
cargo build --release --locked
V=experiments/provenance/v187
D=outputs/repeat187
mkdir "$D"
for a in '' --audit; do
  python3 -B "$V/evaluate.py" "$D/first" target/release/workflow-smv $a
  python3 -B "$V/premise.py" "$D/pre" target/release/workflow-smv $a
done
~~~
