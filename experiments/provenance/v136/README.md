# 同じ値のファイルを展開したとき，既存の値と区別できるか

[固定したdownload-artifact v4](https://github.com/actions/download-artifact/blob/d3f86a106a0bac45b974a628896c90dbdf5c8093/src/download-artifact.ts)の配布物から，ZIP展開に使うライブラリだけを取り出した．[参照版とSHA](sources.json)．Action全体，取得API，認証は実行していない．

[12条件](plan.md)を2回実行した．同じマーカーを元から持つ2条件では，展開しても読める内容は同じだった．既存ファイルの更新時刻は変化し，展開しなかった対照では保持された．[結果](results1.json)．このため，受信側に存在することと，そのファイルを復元したことは区別する必要がある．

再現は第122回と同じLinuxのDocker環境を使う．JS原本を `download-artifact.js` として専用ディレクトリに置き，`sh experiments/provenance/v136/reproduce.sh 原本のディレクトリ 空の出力先` を実行する．[固定した2個のZIP](archives.py)はSHAが異なる場合に停止する．[展開](extract.cjs)ではNode 22で依存ライブラリの古いBuffer APIへの警告が出た．実際のランナー環境での実験ではない．
