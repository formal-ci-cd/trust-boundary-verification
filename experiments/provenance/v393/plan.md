# 第393回　Composite入力で決まる内部のif

[呼出しと内部ifの分類](../v390/README.md)にあった固定入力の条件を扱う．[runnerの入力格納処理](https://github.com/actions/runner/blob/main/src/Runner.Worker/Handlers/CompositeActionHandler.cs)はCompositeの値を文字列にしている．[式の比較と真偽](https://docs.github.com/en/actions/reference/workflows-and-actions/expressions#operators)に従い，空文字と非空文字を分け，英数字の文字列比較は大文字小文字を区別しない．文字列のfalseをBooleanのfalseに置き換えない．

- 呼出しごとに入力と固定値だけで閉じた条件を計算する．実行順，失敗によるスキップ，保存や復元の成立はSMVで検査する．呼出し元のガードを消さない．runnerや環境変数，実行中の状態を読む条件は既存の範囲以外に拡張しない．
- 空文字，false，0，YES，noの5入力と6式を組み合わせ，呼出し許可／禁止と，直接記述，1，2，9階層での受渡しを比較．旧版は直接記述60件のみ，新版は240件全て受理する予測．直接記述のifは予想したBooleanを使う．各回で受渡しが可能になるのは呼出しが許可されていて式が真のときだけ．
- 判定はNuSMVで保存元を指定した復元を照会し，初期集合と全域性を確認する．条件が異なるだけの入力を独立した実例として合算しない．誤った式や未対応分岐をfalseにしないことは別の回帰検査で確認する．
