# 第404回　呼出し時と内部stepの間で変わらないref条件

第402回で，明示idを持たずrefと固定文字列を直接比較する呼出しを観測した．この入力の比較結果は未知．式を消したり，本体内でstepごとに別の自由入力を使ったりせず，全stepで同じrunの値を参照できるか調べる．

[公式の文脈](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#github-context)に従い，ブランチへのpushと，未マージの通常PRのmerge refを区別する．[文字列比較](https://docs.github.com/en/actions/reference/workflows-and-actions/expressions#operators)はASCIIの大文字小文字を無視する．タグ，マージ後のclosedイベント，merge refの番号等はこの比較に含めない．既存のref-context診断を維持し，実サービスの全refに一般化しない．

1. 比較はgithub.refと単純な固定のrefs/heads/文字列との等値・不等値に限る．値の組立てはコンパイラの既存のrun別条件を使う．普通のstepに直接同じ条件を付けた場合と，1階層，2階層呼出しに付けた場合を比べる．
2. 1組2stepで，メモの生成とその保存を行う．固定したmainと別branch，未マージPR，大小文字だけの差，条件の中にだけ出現する新しい名前，の5種で左右反転・否定を切り替える．計60入力．
3. 変更前は通常の20件だけ変換を予測．大小文字の差と新しい名前の2種は既存の変換に不足が疑われるので，事前期待と異なっても記録する．変更後は全60件で，対応する通常記述と同一のSMVと回答を期待する．実行，保存，両方のスキップ，終了，部分実行の5問を確認．

初回は2ファイル用の検査関数が存在しないreader.ymlを要求したため集計前に停止した．今回の対象は送信側1ファイルのみ．compileの呼出しを修正し，入力と事前期待の指紋574efd71…を維持した．
