# 第381回　Composite内でファイルを生成する場所

[第378回](../v378/README.md)で別の入力条件と併存した作業ディレクトリの規則を，合成入力で単独に調べる．

[公式のActionメタデータ](https://docs.github.com/en/actions/reference/workflows-and-actions/metadata-syntax#runsstepsworking-directory)では内部runにworking-directoryを与えられる．[CompositeActionHandler](https://github.com/actions/runner/blob/main/src/Runner.Worker/Handlers/CompositeActionHandler.cs)は空でない子スコープで内部stepを作り，[ScriptHandler](https://github.com/actions/runner/blob/main/src/Runner.Worker/Handlers/ScriptHandler.cs)は子スコープでjobのrunの既定作業ディレクトリを参照しない．内部run自身の指定をワークスペースから解決し，なければワークスペース直下とする．公式Uploadのwith.pathにはrun用の既定値を使わない．

同じnote.txtを，通常のrun，Composite内で指定なし，内部runで固定ディレクトリ，固定した入力全体の直接参照の4通りで生成する．呼出し側に既定なし，workflowだけ，jobだけ，両方の4通り．保存箇所を定義内部と直後に変え，保存元の4通りをそれぞれ試す．通常runに内部保存の区別はない．作業場所は既に存在すると仮定する．保存対象の存在を別途仮定しない．

元の実行物では内部の作業ディレクトリを指定した場合は変換拒否，指定しない場合は外の既定値が漏れ込むと予測する．修正後は上の4×4×7＝112設定の全件を扱い，生成場所と保存元が同じ場合だけ当該世代の受信を認める．定義外のrunの既定はそのまま維持する．動的なディレクトリや作業領域外への参照を，固定ディレクトリとして受理しない．
