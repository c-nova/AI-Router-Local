# 試験の記録（Copilot CLI 1.0.118、2026-12-16）

| 項目 | 結果 |
|---|---|
| スキルの検出（`copilot skill list`） | 「Project skills」に orchestrator が出た |
| スキルの読み込み | `skill` ツールで読めた |
| 委任とモデル指定（task の model 引数） | 検証が gemini-4-neon で動いた（実行の記録の subagent.completed で確認。所要17秒、トークン約3.6万） |
| 通常の環境（~/.copilot）での実行 | 動いた（Scout の環境変数を外して実行） |
| Scout の collect.py での集計 | 同じ記録形式で読めた（タグ、モデル、所要時間を取得） |
| 交互の検証役 | 記録なしのため先頭の Neon。12-17 の clone での試験で、Astra と Neon に交互に替わることを確認 |
| GitHub Copilot アプリ（GUI）での実行 | 動いた（Repo を開いて実行。親は既定の gpt-6.1-sol。skill の読み込み、実装を Sonnet 5.5、検証を Neon に委任できた。記録で確認） |

## 注意
- 試験は各1回。再現性は未確認。
- 検証役の「指摘なし」は、README の要約という易しい題材のため、検証の品質の根拠にならない。

## アプリでの試験（2026-12-16）
- 親モデルがアプリの既定（gpt-6.1-sol）でも、orchestrator は実装を claude-sonnet-5.5、検証を gemini-4-neon に委任し、task の model 引数が効いた（実行の記録の subagent.completed で確認）。
- 委任の1回目が一瞬で失敗し、2回目で成功した。1回目の呼び出しには name 引数が無く、2回目にある。原因は推測（未確認）。
- アプリの実行記録の保存先は ~/.copilot/session-state（Scout の ~/.scout/copilot/session-state とは別）。collect.py は --sessions-dir で指定すれば読める見込み（CLI の記録では確認済み、アプリの記録は未確認）。
- 画面の MCP 拡張（fabric-skills）のサインイン通知は、この試験とは無関係。

## 公開リポジトリを clone しての試験（2026-12-17、Copilot CLI 1.0.127）
- 公開した Repo を新しく clone し、Scout の環境変数を外して、Standard を2回続けて実行した。
- 1回目の検証は gpt-6.3-astra、2回目は gemini-4-neon に替わった（実行の記録の subagent.completed で確認）。交互の規則は、記録を見て次のモデルを選ぶ動きとして働いた。
- 前の試験（2026-12-16）の記録が、同じ端末の ~/.copilot/session-state に残っていたため、1回目は「直近の verify が Neon」と判定された。記録が一件もない状態での先頭（Neon）の選択は、この試験では確認していない。
- clone 先の data/ に、runs、skill_reads、reactions が書かれ、Git の変更にはならなかった。
- 週次レポートと提案を実行できた（提案は、実績が少ないため「なし」）。承認なしの反映は拒否された。
- 各2回の試験で、再現性は引き続き限られる。Deep と Critical、アプリでの集計は未確認。
