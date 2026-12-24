# 第300回　非圧縮の単一ファイルを指定した場合の規則

[公式upload-artifact v7.0.2](https://github.com/actions/upload-artifact/blob/cf430e030ddbb5b0abf93d22962f4752f3646cd9/action.yml#L45-L50) の `archive: false` では1ファイル限定で，そのファイル名をArtifact名とする．[実装の複数ファイル拒否と保存](https://github.com/actions/upload-artifact/blob/cf430e030ddbb5b0abf93d22962f4752f3646cd9/src/upload/upload-artifact.ts#L56-L84)，[toolkitのbasename選択](https://github.com/actions/toolkit/blob/main/packages/artifact/src/internal/upload/upload-artifact.ts)，[取得時の展開分岐](https://github.com/actions/toolkit/blob/main/packages/artifact/src/internal/download/download-artifact.ts)も参照した．toolkitのmainは版の固定証拠ではないため，以下は明示する仮定のもとで適用する．

1. 既存の `upload_file_roots` で，展開済みjob・stepと同一の固定パスに通常ファイルの型指定があるときのみ扱う．ファイルの存在は仮定しない．存在の制約は従来の別設定．ファイル名に拡張子があることを型の根拠にしない．
2. アーカイブ化のない単一の通常ファイルについて，サービスが同じ名前で非ZIPファイルを返し，取得側がそのまま配置する場合だけを扱う．保存候補はbasename，復元先は既存の単一ファイル配置規則に従う．通常のZIPに使う処理をそのまま当てはめられるとの一般化はしない．
3. 今回は固定の移植可能なパス，明示的な上書きなし，[v8系の取得](https://github.com/actions/download-artifact/blob/9000827ccba6bdab643e8b6fd33ac0654aef8333/src/download-artifact.ts)の組に限定．ZIP名，glob，複数パス，動的な名前やパス，旧取得，合成，削除時に指定名と実際の名前が異なり得る上書きは未対応とする．仮定のない既定出力を維持する．
4. 期待は，指定名とファイル名が違うときはファイル名だけが受信可能，空・skip時は保存なし．型指定の欠落，位置不一致，追跡中の子との矛盾，非対応の形式で通常保存に紛れないことを確認する．固定OSSへ根拠のない追加仮定を一括指定しない．
