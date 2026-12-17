# Orchestrator スキル（Scout 用）

依頼の規模に応じて、作業を最適なモデルに振り分ける共通ルールと、その実績を記録して見直す仕組み（AI Hybrid Router のローカル版）です。2026-12-14〜15 に作成し、暫定の運用です。

## 何ができるか

| 部品 | 内容 |
|---|---|
| プロファイル | Quick（親のみ）、Standard（実装→検証）、Deep（計画→設計→実装→検証）、Review（読み取りのみ）、Critical（Deep＋追加レビュー、承認制） |
| 検証の型 | 観点は 6 つ程度、指摘は原文の引用が必須、親が重大度「高」「中」を実物で照合してから直す（`VERIFY_PROMPT.md`） |
| 実績ループ | 実行を記録→反応を付与→週次レポート→変更の提案→承認→反映（`scripts/`、`routing.json`） |
| 再帰防止 | サブエージェントのプロンプトに `[ORCH-DEPTH:1]` を付け、さらなる委任を止める |

## 同梱物

```
orchestrator-skill/
├── README.md                       このファイル
├── install.sh                      導入スクリプト（バックアップを取り、data/ は上書きしない）
├── orchestrator/
│   ├── SKILL.md                    スキル本体（Scout に登録する内容）
│   ├── VERIFY_PROMPT.md            検証役への依頼文の型
│   ├── routing.json                モデルの割り当ての正本
│   ├── DESIGN_ROUTER.md            実績ループの設計書（仕様）
│   ├── scripts/                    collect / log_reaction / report / propose / apply_change / common
│   └── data/changelog.jsonl        変更履歴（空）
├── snippets/
│   ├── skill_header.md             業務スキルの冒頭に足す 1 段落
│   └── weekly_automation_prompt.md 週次の自動実行のプロンプト
```

実績データ（`runs.jsonl` など、個人の利用記録）は同梱していません。導入後に収集されます。

## 前提

- Microsoft Scout（このスキルは Scout のスキルとサブエージェントの機能を使います）
- Python 3（標準ライブラリだけ。3.9 以上）
- 使うモデルが Scout で選べること（既定は下表。`m_list_models` で確認）

| 役割 | 既定のモデル |
|---|---|
| 親・実装 | claude-sonnet-5.5 |
| 計画・調査 | gemini-4-carbon |
| 設計、検証（意味の判断） | claude-opus-5.5 |
| 検証（形式と整合性） | gemini-4-neon と gpt-6.3-astra の交互（実績を溜めて既定を決める） |
| 深掘りレビュー（任意） | gemini-4-carbon |
| エスカレーション | gpt-6.3-astra |

モデルが使えない環境では、`routing.json` と `SKILL.md` の「モデルの役割」を、使えるモデルに書き換えてください。

## 導入の手順

1. **ファイルを置く**：`./install.sh`（既定の導入先は `~/.scout/m-skills/orchestrator`。変えるときは `SCOUT_SKILLS_DIR` を指定）。既存のスキルがあればバックアップを取ります。
2. **Scout にスキルとして登録する**：Scout の `m_create_skill`（または設定画面）で、名前 `orchestrator`、説明は次の文、指示は `orchestrator/SKILL.md` の本文（frontmatter を除く）を登録します。
   > 自然文の制作・設計・複雑な分析・検証の依頼を、規模に応じて最適モデルへ振り分けて進める共通オーケストレーション。業務スキルの冒頭から参照される。プロファイル指定（Quick/Standard/Deep/Review/Critical）や「orchestratorで」で明示発動できる。雑談・短い質問・単純な事実確認には使わない。
   - 注意：スキルの本文は、登録した内容（Scout のスキル一覧）と、`SKILL.md` の 2 か所にあります。両方をそろえてください。
3. **業務スキルから呼ぶ**：orchestrator を使わせたいスキルの冒頭に、`snippets/skill_header.md` の 1 段落を足します。その業務スキルの承認ゲート、非委任、dry-run の規定は、orchestrator より優先されます。
4. **（任意）週次の自動実行**：`snippets/weekly_automation_prompt.md` のプロンプトで、Scout の automation を作ります（例：毎週月曜 10 時）。提案は出しますが、適用はしません。

## 使い方

- 普通に依頼します。プロファイルを指定するときは、「Deep で」「Quick で」のように言います（明示指定が最優先）。
- 自然文での自動発動は保証されません。確実にしたいときは、プロファイル名を添えてください。
- 委任するときは、サブエージェントのプロンプトの先頭に次のタグを入れます。
  `[ORCH-TAG v=1 profile=<p> stage=<s> run=<短ID>]  [ORCH-DEPTH:1]`
- 完了したら、記録を取り込みます。
  ```
  python3 ~/.scout/m-skills/orchestrator/scripts/collect.py
  ```
- 反応を付けます（承認ゲートの結果、次の発話の種類、検証の有効／無効）。
  ```
  python3 ~/.scout/m-skills/orchestrator/scripts/log_reaction.py --run-tag <ID> --gate approved --next accepted --verify-valid 3 --verify-invalid 1
  ```
- レポートと提案：
  ```
  python3 ~/.scout/m-skills/orchestrator/scripts/report.py --days 7 --out auto
  python3 ~/.scout/m-skills/orchestrator/scripts/propose.py --available <利用可能モデルの一覧ファイル>
  ```
- 提案を承認したら反映します（承認なしでは何も変わりません）。
  ```
  python3 ~/.scout/m-skills/orchestrator/scripts/apply_change.py --id <提案ID> --approved --evidence "<承認の根拠>"
  ```
  反映後に、`SKILL.md` の既定値と Scout のスキルの本文を同期します。戻すときは `--rollback`。

## 動作確認

`install.sh` が構文を確認します。そのうえで、実データがなくても動くかを見るには、次を実行します（何も書き込みません）。

```
python3 ~/.scout/m-skills/orchestrator/scripts/report.py --data-dir /tmp/empty_orch --days 7
```
「データなし」と出て、終了コード 0 なら正常です。

## 記録するもの、しないもの

`collect.py` は、Scout のセッション記録（`~/.scout/copilot/session-state/*/events.jsonl`）から、**メタデータだけ**を `data/runs.jsonl` に書きます（モデル、所要時間、トークン、プロファイルなど。許可リスト方式）。プロンプトの本文、顧客名、ファイルパス、成果物の中身は書きません。

## 制約と注意

- **暫定の割り当て**：モデルの割り当ては、2026-12-14 の比較（各 1 回）に基づく暫定です。検証の品質は、Carbon、Opus、Astra、Neon で差が出ませんでした（検査は易しめ）。実績が溜まったら、見直してください。
- **内部形式への依存**：`collect.py` は、Scout の内部記録の形式に依存します。形式が変わると、警告と終了コード 3 で止まります（黙って 0 件にはなりません）。
- **費用は目安**：トークン数から、入力単価で計算した値です（入出力の内訳やキャッシュは反映されません）。実際の課金（AIU）は、バッチ単位の参考値で、親の作業を含みます。時間と費用の実測は、記録がある分だけ言います。
- **変更は承認制**：routing.json は、提案→承認→`apply_change.py` の順でしか変わりません。
- **Copilot Cowork では動きません**：サブエージェントへのモデル指定、ローカルのスクリプト実行、Scout の記録がないためです。考え方（検証の型）だけは、別のスキルとして移せます。

## 更新履歴

- 2026-12-15：初版。実績ループ、検証の型、routing.json を追加。検証役の既定を Neon に変更。
- 2026-12-15：collect.py を修正。durationMs か totalTokens のどちらかが欠けた旧形式の完了イベントを、警告つきで飛ばす（以前は終了コード3になっていた）。値が数値でないなど、本物の形式変更は引き続き終了コード3。
- 2026-12-15：検証（形式と整合性）を Neon と Astra の交互に変更し、Carbon を計画・調査と深掘りレビュー（任意）に。難しい検査（嘘12件）で、全モデルが12件を検出し、速さは Sonnet 10 秒、Opus 13 秒、Astra 17 秒、Neon 65 秒、Carbon 235 秒だった（各1回）。変更履歴は data/changelog.jsonl の形式（手動反映）。

- 2026-12-17：実績の観測（skill_reads.jsonl）、Copilot 版との共通化（記録の場所を環境から判定）、propose.py の IndexError の修正。このパッケージは Repo の tools/build.py で生成する。
