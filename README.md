# AI-Router-Local

依頼の規模に応じて、作業を最適なモデルに振り分ける共通スキル（`orchestrator`）です。GitHub Copilot（CLI とアプリ）と、Microsoft Scout の両方で使えます。

*English: an agent skill that routes each request to the right model by size (Quick / Standard / Deep / Review / Critical), requires quoted evidence from the verifier model, and proposes routing changes from recorded usage — changes apply only after your approval.*

## 何をするか

| 機能 | 内容 |
|---|---|
| プロファイル | Quick（親のみ）、Standard（実装→検証）、Deep（計画→設計→実装→検証）、Review（読み取りのみ）、Critical（Deep＋追加レビュー、承認制） |
| 検証の型 | 検証役は観点を6つ程度に絞り、指摘は原文の引用が必須。親が重大度の高い指摘を実物で照合してから直す（`core/VERIFY_PROMPT.md`） |
| 実績ループ | 実行の記録 → 反応の付与 → 週次レポート → 割り当ての変更提案 → 承認 → 反映（`core/scripts/`） |
| 観測 | どのスキルが実際に読まれているかを、メタデータだけで記録する |

記録するのはメタデータだけです（モデル、所要時間、トークン、プロファイルなど。許可リスト方式）。依頼文、ファイルのパス、成果物の中身は記録しません。

## 使い方

| 版 | 場所 | 導入 |
|---|---|---|
| GitHub Copilot 用（CLI とアプリ） | `.github/skills/orchestrator/` | このリポジトリを開く。または `~/.copilot/skills/orchestrator/` にコピーする |
| Microsoft Scout 用 | `dist/scout/orchestrator-skill/` | 同梱の `install.sh`（手順は同梱の README.md） |

Copilot では、依頼に「orchestrator スキルを使い、Standard で…」のように書くと使えます。モデルの割り当ては `routing.json` にあります。使えるモデルは契約や環境で変わるので、必要に応じて書き換えてください。

## 構成

```
core/            共通の核（スクリプト、routing.json、検証の型、設計書）
adapters/        版ごとの差分（SKILL.md、導入手順）
tools/build.py   core と adapters から、上の2つの版を生成する
```

`.github/skills/orchestrator/` と `dist/` は生成物なので、直接は編集しません。変更の手順は次のとおりです。

1. `core/` か `adapters/` を直す
2. `python3 tools/build.py` で生成物を作り直す
3. `python3 tools/build.py --check` で最新か確かめる

実行時のデータ（実績の記録、変更履歴）は、各自の環境の `data/` に置かれ、Git の対象外です。Python 3.9 以上が必要です（標準ライブラリのみ）。

## 状況と限界

- **暫定の割り当て**：モデルの割り当ては、2026-12 の比較（各1回）に基づく暫定です。検証役どうしの優劣は、結論を出していません。
- **確認の範囲**：GitHub Copilot CLI とアプリでの動作は、各1回の試験です（`TESTLOG.md`）。再現性は未確認です。
- **内部形式への依存**：`collect.py` は、エージェントのセッション記録の形式に依存します。形式が変わると、警告と終了コード3で止まります。
- **費用は目安**：トークン数から、入力単価で計算した値です。実際の課金ではありません。
- **変更は承認制**：`routing.json` は、提案 → 承認 → `apply_change.py` の順でしか変わりません。

## ライセンス

[MIT](LICENSE)
