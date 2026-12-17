# 週次の自動実行（Scout の automation）に渡すプロンプト

- 名前の例：Orchestrator 週次集計と見直し提案
- スケジュールの例：every Monday at 10am（teamsNotify は auto）
- 注意：このプロンプトは、設定、routing.json、スキルを変更しません。提案は出しますが、適用は人が apply_change.py で行います。

```
[ORCH-TAG v=1 profile=automation stage=other run=wkly] orchestrator の週次集計。設定、routing.json、スキルは変更しない。apply_change.py は実行しない。

1. export PATH=$HOME/miniconda3/bin:$PATH; cd ~/.scout/m-skills/orchestrator
2. python3 scripts/collect.py を実行する。終了コードが0以外、または「警告」を含む出力は、そのまま報告に含める（終了コード3は、Scout の内部形式が変わった可能性を示すので、必ず報告する）。
3. m_list_models の結果のモデルIDを、data/available.txt に1行ずつ書く（「auto」は除く）。
4. python3 scripts/report.py --days 7 --out auto を実行し、保存先を控える。
5. python3 scripts/propose.py --available data/available.txt を実行する。出力の提案（ID、種類、現状、変更案、根拠、確度、戻し方）を控える。
6. 反応が未付与の run を、新しい順に最大3件選ぶ（run_tag のあるものを優先、profile=automation は除く）。日時、プロファイル、工程、モデルだけを示し、次の3点を質問として並べる：承認ゲートの結果（承認／修正／保留）、次のユーザー発話の種類（そのまま受理／軽微な修正／やり直し／却下）、検証の有効・無効の指摘数。本文やプロンプト、顧客名は書かない。
7. 次のどれかを満たすときだけ、Teams に送る：新しい提案がある、形式の警告または終了コード3がある、未付与が3件以上ある。送る内容は、要約3行、提案のIDと変更案と確度、質問3件、レポートの保存先。どれも満たさなければ「通知なし」とだけ記録する。送るのは自分宛て（ユーザー本人）だけ。

注意：提案の件数が少ない（n<5）うちは、結論を出さず「参考」と伝える。費用はトークンからの目安で、実際の課金ではない。
```
