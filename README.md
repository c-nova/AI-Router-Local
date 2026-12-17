# orchestrator：依頼の規模に応じて、モデルを使い分ける共通スキル

依頼の規模（Quick、Standard、Deep、Review、Critical）に応じて、作業を最適なモデルに振り分けます。検証役は、原文の引用を必須にし、親が実物で照合してから直します。実績を記録し、モデルの割り当ての見直しを提案します（変更は、承認してから）。

2つの版があります。

| 版 | 場所 | 使い方 |
|---|---|---|
| GitHub Copilot 用（CLI とアプリ） | `.github/skills/orchestrator/` | このリポジトリを開く、または `~/.copilot/skills/orchestrator/` に置く |
| Microsoft Scout 用 | `dist/scout/orchestrator-skill/` | `install.sh`（手順は同梱の README.md） |

## 構成
```
core/        共通の核（スクリプト、routing.json、検証の型、設計書）
adapters/    版ごとの差分（SKILL.md、導入手順）
tools/build.py   core と adapters から、上の2つの版を生成する
```
`.github/skills/orchestrator/` と `dist/` は生成物です。直接は編集しません。

## 変更の手順
1. `core/` か `adapters/` を直す
2. `python3 tools/build.py`（生成物を作り直す）
3. `python3 tools/build.py --check`（生成物が最新か確かめる）
4. コミットする

実行時のデータ（実績の記録、変更履歴）は、各自の環境の `data/` に置かれ、Git の対象外です。

## 動作の確認状況
GitHub Copilot CLI とアプリでの試験は TESTLOG.md を見てください。各1回の試験で、再現性は未確認です。モデルの割り当ては、2026-12-14 の比較（各1回）に基づく暫定です。

## ライセンス
未定（公開前に決める）。
