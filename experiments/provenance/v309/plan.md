# 第309回　Composite内部で決めたArtifact名を引き渡す

[第303回](../v303/README.md)の未対応位置のうち31位置にはCompositeの内部stepがなかった．[第278回](../v278/README.md)で公式Artifact操作を持つ6定義のうち4定義に `with` からのstep参照があった．この4定義に今回の構文が現れるかは未確認である．特定のリポジトリやActionの名前に合わせた規則は作らない．

## 変換規則

[Compositeのstep定義](https://docs.github.com/en/actions/reference/workflows-and-actions/metadata-syntax#runsstepsid)，[steps文脈](https://docs.github.com/en/actions/reference/workflows-and-actions/contexts#steps-context)，[入力欄](https://docs.github.com/en/actions/reference/workflows-and-actions/metadata-syntax#runsstepswith)と，既存の[内部条件](../v296/README.md)・[動的名](../v298/README.md)の規則を組み合わせる．

1. 公式UploadとDownloadの `with.name` に含む先行内部stepの出力参照1個を，固定の前後文字列とともに扱う．出力元は同じ定義内の先行run stepに限る．入力のすり替えを避けるため，未定義・前方・自己参照，添字，複数式，名前以外の内部参照は既存対応の条件式を除き拒否する．
2. 内部IDは大文字小文字を区別せず，定義内の位置を記録する．呼出しごとに展開開始位置を加え，そのjobの出力スロットを参照する．出力元は内部の位置名に揃える．呼出し側の同名IDは参照しない．呼出し側で展開位置名と衝突する場合や参照がある場合は拒否する．
3. 名前の選択と取得可否は通常の直接記述の規則に委ねる．名前の候補を列挙しても，その実行で出力されていなければ対応する保存世代は選べない．未解決名，未発行の空出力，出力の値域にある制限は直接記述の診断と同じ扱いとする．

## 実装前の合成対照

- 保存だけ動的，取得だけ動的，両方動的，固定部ありとなし，異なる指定名．同じ値が渡る場合だけ受信できる．直接記述とSMVを照合する．
- 内部ifと名前を併用し，同じ定義を2回呼ぶ．1回目をskipしても2回目の出力だけから受信できることを確認する．外部に元のIDと同名の先行stepを置く．
- 生成元をskipした場合，固定部付きの名前は固定部だけが残る．カタログの全候補を到達扱いにしない．
- 未束縛，重複，非runの出力元，呼出しとの衝突，対象外の欄を負対照とする．

この評価で扱うのは無害な合成入力に対する変換とNuSMVの照会である．現実のActionの実行，実OSSでの改善率，実際の脆弱性の有無は評価しない．
