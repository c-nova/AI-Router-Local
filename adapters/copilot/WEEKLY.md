# 週次の集計と提案（手動）

週に1回、次の順で実行する。設定、routing.json、スキルは変更しない（提案までで止める）。

1. `python3 scripts/collect.py`（増分。警告と終了コードをそのまま報告する）
2. 使えるモデルのIDを `data/available.txt` に1行ずつ書く（Copilot の `/model` の一覧など）
3. `python3 scripts/report.py --days 7 --out auto`（保存先を控える）
4. `python3 scripts/propose.py --available data/available.txt`（提案のID、種類、現状、変更案、根拠、確度、戻し方を控える）
5. 反応が未付与の run を、新しい順に最大3件選び、承認ゲートの結果、次の発話の種類、検証の有効・無効の件数を、ユーザーに質問する（本文、プロンプト、顧客名は書かない）
6. 提案があれば、ユーザーに伝えて承認を求める。承認されたときだけ `apply_change.py --id … --approved --evidence "…"` を実行する

注意：実績が少ない（n が5件未満）うちは、結論を出さず「参考」と伝える。

依頼の例（Copilot で）：「orchestrator スキルの WEEKLY.md に従って、週次の集計をして」
