# 第349回　stepとjobの失敗許容を分けた結果

[事前の規則](plan.md) ／ [旧実装での対照](../v348/README.md) ／ [実装](../../../src/compiler/job_result.rs) ／ [修正後の実測](../v350/results.json) ／ [恒久テスト](../../../tests/regression/job_result.rs)

**同名の保存が失敗する場合も，別名の保存対象が欠けて失敗する場合も，jobの失敗を許容した8設定で受信先が切り替わった．** 受信の有無だけではこの差は現れない．

| 送信job単位の失敗許容 | 設定数 | jobの生の失敗が可能 | 成功時の受信先が復元可能（旧→新） | 失敗時の受信先が復元可能（旧→新） |
|---|---:|---:|---:|---:|
| 指定なし | 8 | 8 | 0→0 | 8→8 |
| false | 8 | 8 | 0→0 | 8→8 |
| true | 8 | 8 | 0→8 | 8→0 |

後続の書込み権限が成功時だけの4設定では，違反が不達から到達へ，失敗時だけの4設定では到達から不達へ変わった．全体の陽性件数は同じでも，どの設定が陽性かは違う．[公式文書の説明](https://docs.github.com/en/actions/reference/workflows-and-actions/workflow-syntax#jobsjob_idcontinue-on-error)を前提とした比較である．[既定の実行での挙動に関する異なる報告](https://www.kenmuse.com/blog/how-to-handle-step-and-job-errors-in-github-actions/)がある点も含め，実サービス上の成否を断定しない．

step単位の許容では通常の次のstepも実行できる．job単位の許容だけでは，そのjob内の失敗は残る．ほかに許容されなかったjobの失敗がある場合はrunは失敗になり，取消し判定には許容を適用しない．依存先のneedsとstatus式で許容失敗を成功と扱う箇所には assumed-tolerated-job-result の仮定を記録する．

再集計はリポジトリ直下から `python3 -B experiments/provenance/v350/replay350.py`．測定版6d2b3bdにはこの対照の外でjob出力の由来を落とす退行があり，565b265で対処した．
