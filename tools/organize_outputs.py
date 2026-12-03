"""原本を動かさず，outputs/00_確認用へ相対リンクによる閲覧用の分類を作る．"""
import argparse
import json
import os
from pathlib import Path

VIEW = "00_確認用"
GROUPS = {
    "01_最新結果": {
        "200件比較.xlsx": "oss100-compare-2026-12-01/OSS200比較まとめ.xlsx",
        "公開条件200件の評価": "public-policy-2026-12-03",
        "追加実装の検証（回収未完）": "literal-output-2026-12-03",
    },
    "02_入力データ": {
        "比較用100件": "oss-sample-2026-12-01",
        "検出候補100件（正解未確定）": "risk100-2026-12-02",
    },
    "03_実験証拠": {
        "公式Actionの原本確認": "action-contract-review-2026-12-02",
        "200件の構成分類": "case-classification-2026-12-02",
        "変換対応の拡張": "compiler-coverage-2026-12-02",
        "Boolean入力のmatrix": "input-matrix-2026-12-03",
        "setup-node内部Cache": "setup-cache-2026-12-03",
        "比較表の元データと旧測定": "oss100-compare-2026-12-01",
        "Web画面の検証": "visualizer-evaluation-20261202.Yohab8",
    },
    "04_過去の試行と作業記録": {
        "Rustモデル・証明・回帰検査": "rust",
        "旧モデルと画面": "runs",
        "比較用の予備評価": "oss100-compare-pilot",
        "候補収集の予備評価": "risk100-smoke",
        "文書整理の確認": "docs-cleanup-2026-12-03",
    },
}


def organize(root, check=False):
    root = root.resolve()
    if not root.is_dir():
        raise ValueError(f"保存先がありません: {root}")
    view = root / VIEW
    if view.is_symlink() or (view.exists() and not view.is_dir()):
        raise ValueError(f"閲覧先が通常のディレクトリではありません: {view}")
    links = []
    known = {Path(target).parts[0] for entries in GROUPS.values() for target in entries.values()}
    for group, entries in GROUPS.items():
        links.extend((view / group / name, root / target)
                     for name, target in entries.items() if (root / target).exists())
    for source in sorted(root.iterdir()):
        if not source.name.startswith('.') and source.name != VIEW and source.name not in known:
            links.append((view / "05_未分類" / source.name, source))

    # 全件を事前点検し，既存ファイルや別の場所を指すリンクを上書きしない．
    for link, target in links:
        if not target.exists():
            raise ValueError(f"参照先がありません: {target}")
        if not target.resolve().is_relative_to(root):
            raise ValueError(f"outputs外への参照です: {target}")
        for parent in (view, link.parent):
            if parent.is_symlink() or (parent.exists() and not parent.is_dir()):
                raise ValueError(f"分類先が通常のディレクトリではありません: {parent}")
        expected = os.path.relpath(target, link.parent)
        if link.is_symlink():
            if os.readlink(link) != expected:
                raise ValueError(f"別のリンクが既にあります: {link}")
        elif link.exists():
            raise ValueError(f"既存ファイルを上書きしません: {link}")
        elif check:
            raise ValueError(f"閲覧用リンクがありません: {link}")

    catalog = {"generated_by": "tools/organize_outputs.py", "format": 1,
               "originals_moved": False,
               "links": [{"view": str(link.relative_to(root)), "source": str(target.relative_to(root))}
                         for link, target in links]}
    index = view / "catalog.json"
    if index.is_symlink():
        raise ValueError(f"一覧へのシンボリックリンクは使いません: {index}")
    if index.exists():
        saved = json.loads(index.read_text())
        if not isinstance(saved, dict) or saved.get("generated_by") != catalog["generated_by"]:
            raise ValueError(f"別の一覧を上書きしません: {index}")
    if check:
        if not index.is_file() or json.loads(index.read_text()) != catalog:
            raise ValueError(f"閲覧用一覧が未作成か，更新が必要です: {index}")
    else:
        view.mkdir(exist_ok=True)
        for link, target in links:
            link.parent.mkdir(exist_ok=True)
            if not link.is_symlink():
                link.symlink_to(os.path.relpath(target, link.parent), target_is_directory=target.is_dir())
        index.write_text(json.dumps(catalog, ensure_ascii=False, indent=2) + "\n")
    return catalog


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="変更せず，保存済みリンクと一覧を点検します")
    args = parser.parse_args()
    try:
        catalog = organize(Path(__file__).resolve().parents[1] / "outputs", args.check)
    except (OSError, ValueError) as error:
        parser.exit(1, f"エラー: {error}\n")
    print(f"outputs/{VIEW}: {len(catalog['links'])}リンク確認済み．原本の移動・削除なし")


if __name__ == "__main__":
    main()
