# 第275回　単独の内部IDが展開を妨げていないか

[Compositeのstep ID](https://docs.github.com/en/actions/reference/workflows-and-actions/metadata-syntax#runsstepsid)は内部のstepを参照するために使う．[stepsの文脈](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#steps-context)と区別し，内部のIDを呼出し元のstep IDとして公開しない．

- 呼出し元にIDのない直列Compositeを対象とする．内部の有効なIDがどの内部処理からも参照されないとき，そのIDを付けた場合と省いた場合で，保存・復元・権限付き復元の判定が同じか確認する．内部出力を呼出し元で利用できるとは仮定しない．
- IDの重複，無効なID，内部のsteps文脈への参照，呼出し元のID，IDが影響し得るアクション名の観測を含む例は拒否する．公式Artifactの保存，取得，公式Cacheで操作位置と由来を確認する．未使用のラベルを除去できるだけで，step間の入出力の意味までは移植しない．
- 小さい合成例を先に検査する．第270回の測定方法で再集計し，実OSSの適用範囲が変わらなくてもそのまま報告する．既存テストで未参照IDを一律に拒否していた1件を，受理すべき対照と拒否すべき対照に分離する．

合成の受渡しは第254回の72設定を使い，直接記述，内部IDなしのラッパ，未参照の内部IDありのラッパを比較する．3か所で同じ内部IDを再利用し，呼出し元に漏れないことを要求する．修正後は各設定でSMVのバイト列と13回答の一致，最初の3回答は第254回の保存・禁止復元・権限付き禁止復元の期待とも一致すると予測する．CacheについてはRustで保存位置とモデルの同一性を調べる．
