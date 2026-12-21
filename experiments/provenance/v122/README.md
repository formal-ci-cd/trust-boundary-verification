# 公式Actionの配布物を用いたファイル選択の確認

外部へ送信しない単体試験．[upload-artifactの検索処理](https://github.com/actions/upload-artifact/blob/ea165f8d65b6e75b540449e92b4886f43607fa02/src/shared/search.ts)と[Cacheの保存処理](https://github.com/actions/cache/blob/0057852bfaa89a56745cba8c7296529d2fc39830/src/saveImpl.ts)が使用する関数を，各版の配布物から呼び出した．[固定した版とSHA](sources.json)．

1. LinuxでDockerのNode 22 slimイメージを[手順](reproduce.sh)のdigestで事前取得する．[Artifact](https://github.com/actions/upload-artifact/blob/ea165f8d65b6e75b540449e92b4886f43607fa02/dist/upload/index.js) と [Cache](https://github.com/actions/cache/blob/0057852bfaa89a56745cba8c7296529d2fc39830/dist/save/index.js) のJS原本だけをそれぞれ `upload-artifact.js`，`cache.js` として専用ディレクトリに置く．
2. リポジトリ直下で `sh experiments/provenance/v122/reproduce.sh 原本ディレクトリ 新規の出力先` を実行する．両系列それぞれ2回の一致と，保存した正本との一致が必要．
3. モデルとの照合は[第123回](../v123/README.md)を参照．

入力は12通りの作業領域と18通りの指定．[実測](selection.json)は通常のArtifact，隠しファイルを含むArtifact，Cacheについて別々に記録した．初回試行では通常ファイルの配下を指定するとENOTDIRで止まった．エラーを明記して2回取り直した．

[実行部](select.cjs)は配布物のSHAを確かめ，起動部を除いた上で対象モジュールを読み出す．CacheはローカルのGNU tarで再帰的に格納した通常ファイルを比較した．Action全体の起動，GitHubのサーバ，実際のランナーのNodeやOS，圧縮方式，保持期間は検証対象外．
