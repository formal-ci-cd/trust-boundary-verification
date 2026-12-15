# 模擬ファイルから最後の保存までの追試

168入力のBDD結果を見た後の追加確認．独立した外部評価に含めない．Cache入口の direct と replace，3操作，2値，2権限の24入力に，最後のJobで operation.txt を新しい Artifact として保存するStepを加える．入力は合成し実行しない．

正常完了時，最初の未信頼Cacheの内容が最終保存の有無に影響するのは direct/branch，保存時の引数にだけ影響するのは direct/argument．constant，replace は両値で不変．保存したメンバーの由来は direct の branchで保存が成立したときと argument のときだけ残る．ファイルがない場合の挙動はwarn．検査用ポリシーとして contents:write のあるJobだけを区別するが，これがGitHubのupload自体の必要権限とは仮定しない．保存物の存在・内容・由来と，元メンバーの利用が同じ成功実行で成り立つかを観測する．
