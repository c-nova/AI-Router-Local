> **Copilot 版の注意**：この設計書は Scout 版（名前は orchestrator）を基にしています。Copilot 版（名前は orca）との違い。
> - 置き場所：スキルのフォルダ（`.github/skills/orca/` か `~/.copilot/skills/orca/`）。文中の `~/.scout/m-skills/orchestrator/` は、これに読み替える。
> - セッション記録：`~/.copilot/session-state/*/events.jsonl`（`--sessions-dir` で変更可）。
> - スキルの一覧：Scout のメタデータが無いので、スキルのフォルダ（`~/.copilot/skills`、`~/.agents/skills`、このスキルの兄弟）を探す。
> - 週次の自動実行と Teams 通知は無い。WEEKLY.md の手順で手動実行する。`m_get_skill`、`m_update_skill`、`m_list_models` は使わない（`skill` ツールを使い、SKILL.md は手で直す）。

# Orchestrator 実績ループ（ローカル版 AI Hybrid Router）設計
設計: Opus 5.5（2026-12-15）。親の修正：Astra の長文単価規則（27.2万超で入力$16）は適用しない（totalTokens は1実行の累計で、1回の入力の長さではないため）。

## 目的と制約
実行の記録→反応の付与→週次レポート→変更の提案（承認制）→routing.json の更新。記録はメタデータだけ（本文、プロンプト、顧客名、パス、成果物の中身は入れない。許可リストで出力）。変更は自動にしない（提案→ユーザー承認→反映、証跡と履歴を残し戻せる）。最小サンプル未満では結論を出さない。標準ライブラリだけの Python3（3.9でも動く）。冪等。壊れた行は飛ばして続行。Scout の内部形式が変わったら黙って失敗せず警告。

## 1. ファイル構成（~/.scout/m-skills/orchestrator/）
routing.json（割り当ての正本）
scripts/common.py（読み書き、許可リスト、語彙、単価計算）、collect.py（増分の収集→data/runs.jsonl）、log_reaction.py、report.py、propose.py（→data/proposals.jsonl）、apply_change.py（反映と戻す処理）
data/runs.jsonl、reactions.jsonl、changelog.jsonl、proposals.jsonl、collect_state.json（ファイルごとの {size, mtime}。変わっていないファイルは読み飛ばす）、backups/、reports/、available.txt

## 2. 事実（実データで確認済み）
- セッション記録：~/.scout/copilot/session-state/*/events.jsonl（約785個、1行1JSON）。session.start の data.sessionId でセッションIDが読める（無ければフォルダ名）。
- subagent.started data: toolCallId, agentName, model。subagent.completed data: toolCallId, agentName, model, totalToolCalls, totalTokens（入出力の内訳なし。1実行の累計）, durationMs。時刻はイベントの timestamp（UTC）。
- assistant.message の data.toolRequests のうち name=task のものが、subagent の toolCallId と結び付く。arguments に name, description, model, prompt, mode, agent_type。同じ assistant.message（messageId）の task の束が「バッチ」。
- session.usage_checkpoint data: totalNanoAiu（セッション累計、約3分おき。サブエージェント分を含むが実行単位には分けられない。単位は未確認で、1 AI credit=$0.01 と同じなら 1 AIU=$0.01 の仮定）、totalPremiumRequests。
- 検証用の実データ：ある実セッションは、完了21件（開始22件、差は実行中の自分）。例：検証ベンチの Astra 198,783 トークン 27秒、Neon 484,877・83秒、Carbon 903,473・416秒、Opus 5.5 1,132,779・36秒。

## 3. タグの規約
親は委任プロンプトの先頭行に `[ORCH-TAG v=1 profile=deep stage=verify run=r7k2]` を入れる。collect は正規表現 `\[ORCH-TAG v=(\d+)((?: [a-z]+=[\w-]+)*)\]` で読む。採るのは profile、stage、run の3キーだけ。
- profile: quick/standard/deep/review/critical/automation。stage: plan/design/implement/verify/verify2/escalate/other。run: 英数字4〜12字。語彙外は invalid として警告。v が2以上は警告のうえ読める分だけ読む。
- タグが無い（過去分）は profile="untagged"、stage="unknown"、tag_source="none"。推測で埋めない。後から付けるときは log_reaction の --set-profile／--set-stage（reactions.jsonl に追記、最新優先）。

## 4. runs.jsonl（許可リスト。外のキーは書かない）
{"v":1,"run_key":"sha1(session_id+toolCallId)[:16]","session_id":"…","batch_id":"sha1(session_id+messageId)[:12]","batch_size":3,"started_at":"ISO UTC","ended_at":"ISO UTC","duration_ms":23563,"model":"…","model_req":"…","agent_type":"general-purpose","mode":"sync","total_tokens":124154,"tool_calls":0,"profile":"untagged","stage":"unknown","run_tag":null,"tag_source":"none","est_usd":0.497,"est_basis":"total_tokens×入力単価・キャッシュなし仮定の目安","batch_aiu_delta":12.3,"aiu_note":"バッチ全体・親の作業を含む・約3分粒度","collector":"collect.py/1","collected_at":"ISO UTC"}
- 重複排除キーは run_key（書く前に既存を読み込み、あるものは飛ばす）。完了した実行だけ書く。開始から6時間過ぎても完了がないものは、レポートで「未完了（中断の疑い）」として数えるだけ。
- バッチの AIU 差分：始点＝バッチの最初の開始より前で最後の checkpoint の totalNanoAiu、終点＝最後の完了より後で最初の checkpoint。差分/1e9 を AIU とする。どちらか欠ければ null。「1 AIU=$0.01」は仮定で、レポートに明記する。バッチ単位でのみ使う。
- 費用の目安：est_usd = total_tokens/1e6 × 入力単価（routing.json の prices。長文単価は使わない）。入出力の内訳が無いので、出力分は過小、キャッシュ分は過大になる。値を出すたびにこの注意を併記する。
- 書かない：prompt, description, name, content, 他の arguments, cwd, パス, 顧客名。（この禁止は runs.jsonl の規則。スキルの識別子だけを許す skill_reads.jsonl は、4b に別に定める）

## 4b. skill_reads.jsonl（観測。許可リスト。2026-12-16 追加）
{"v":1,"read_key":"sha1(session_id|toolCallId|skill|kind)[:16]","session_id":"…","ts":"ISO UTC","skill":"スキル名","scope":"local|other","kind":"read|suspect_path","collector":"collect.py/1"}
- 目的：どのスキルが実際に読まれているかを知る（登録簿の前段）。スキル名は、スキルの識別子であって、依頼の内容ではない。許す項目はこの8つだけ（common.py の SKILL_READ_KEYS）。
- read：m_get_skill（arguments.name）と組み込みの skill（arguments.skill）の呼び出し。
- suspect_path：ツール引数に `.scout/m-skills/<name>/` が含まれる呼び出しのうち、同じセッションで read が無いスキル。スクリプトの再実行などもあり、問題とは限らない。orchestrator 自身は除く。ツールは task、m_update_skill、m_create_skill、m_delete_skill の呼び出しを対象外にする（スキルの編集・委任は、利用ではないため）。
- 書かない：発話、引数のその他の値、ファイルのパス全体、スキルの本文、結果。`/スキル名` で始まる発話の照合（suspect_slash）は、発話の先頭に触れるので採用しない。
- scope：skills-metadata.json にある名前は local、それ以外は other（グローバルなど）。
- 壊れた行は collect と report が警告して無視する。v が想定外なら collect は形式エラー（終了コード3）、report の節は警告だけ出して他の節は出す（週次レポート全体を止めない）。skills-metadata.json が読めないときは、0回のスキルは「不明」と出す。
- 期間の数え方：イベントの時刻（ts）。重複は read_key で除く（同じ toolCallId は1回）。
- 冪等：collect_state.json の features.skill_reads が 1 でなければ、初回だけ全ファイルを読み直す（runs は run_key、skill_reads は read_key で重複しない）。--full でも同様。読めないファイルがあった回は、feature の印を付けず、次回も読み直す。
- suspect_path は、書いた時点のファイル全体で判定する。あとから同じセッションに read が増えても、書いた行は消さない（過小評価ではなく過大評価の側）。

## 5. reactions.jsonl と log_reaction.py
log_reaction.py (--run-tag r7k2 | --run-key … | --batch …) [--gate approved|revised|held|na] [--next accepted|minor_fix|redo|rejected] [--verify-valid N --verify-invalid M] [--set-profile P --set-stage S] [--note-code short_code]
行: {"v":1,"reaction_id":"sha1(対象+各フィールド+ts)[:12]","ts":"ISO","target_type":"run_tag|run_key|batch","target":"…","gate":…,"next":…,"verify_valid":N,"verify_invalid":M,"set_profile":null,"set_stage":null,"note_code":null}
自由文は持たない。note-code は [a-z_]{1,24}。同じ対象と同じフィールドは ts 最新が有効。点数：next は accepted 1、minor_fix 0.75、redo 0.25、rejected 0。gate は approved 1、revised 0.5、held 0。反応の点数は、その対象の run のうち反応があるものの平均。

## 6. routing.json と changelog.jsonl
routing.json（現行の SKILL.md と一致させる）：
{"version":1,"updated_at":"2026-12-15","source_of_truth":true,
"roles":{"parent_impl":"claude-sonnet-5.5","plan":"gemini-4-carbon","design":"claude-opus-5.5","verify_format":"gemini-4-neon","verify_meaning":"claude-opus-5.5","escalate":"gpt-6.3-astra"},
"profiles":{"quick":[],"standard":["implement:parent_impl","verify:verify_format"],"deep":["plan:plan","design:design","implement:parent_impl","verify:verify_format","verify2:verify_meaning?"],"review":["verify:verify_format","verify2:verify_meaning?"],"critical":["deep","escalate:escalate(承認後)"]},
"prices":{"as_of":"2026-12-14","unit":"USD per 1M tokens (input, output)","table":{"claude-haiku-5.5":[0.10,0.50],"claude-sonnet-5.5":[2,10],"gemini-4-carbon":[4,20],"claude-opus-5.5":[4,20],"gemini-4-neon":[3,15],"gpt-6.3-astra":[8,40]}},
"min_samples":{"per_arm":5,"distinct_days":2},"rules":{"max_proposals_per_week":1,"auto_apply":false},"known_models":[routing と prices にあるもの＋観測済みのもの]}
`?` は条件付き（意味の判断が要るとき）。changelog.jsonl: {"change_id":"C-YYYYMMDD-NN","proposal_id":"P-…","ts":"ISO","op":"apply|rollback","path":"roles.verify_format","before":"…","after":"…","approved_by":"user","approval_evidence":"session:<id> turn:<n>","backup":"data/backups/routing.<ts>.json"}

## 6b. profile_overrides（2026-12-17 追加）
routing.json の `profile_overrides.<profile>.<stage>` は、そのプロファイルだけ、roles の既定と違うモデルを使う指定。現在は critical の plan を gemini-4-carbon にしている（roles.plan は deep などの既定で gemini-4-neon）。
- propose.py は、profile_overrides で上書きされた工程の実績を、roles の比較から除く（critical の Carbon を、deep の Neon と比べて、誤った変更案を出さないため）。
- 決めた根拠：Opal の Deep（各1回）で、計画役が Carbon、Astra、Neon の全体の所要は約25分、約9分、約12.6分。事実の誤りはいずれもなかった。

## 7. report.py
--days 7（既定）、--out data/reports/YYYY-Www.md（省略時は標準出力も可）。Markdown。節：期間と件数／モデル別（件数、所要時間の中央値と P90、トークンの中央値、費用の目安の合計）／プロファイル別／工程別／反応（点数と未付与の件数）／検証の有効・無効（有効率）／バッチのAIU差分（親の作業を含むこと、単位は仮定であることを注記）／データの限界と警告（未タグの比率、未完了、形式の警告、n<5 の区分）。n<5 の区分は「参考（n<5）」。データが空なら「データなし」だけ書き、終了コード0。profile=automation は比較から外す。

## 8. propose.py
比較は同じ工程で「現行のモデル」vs「候補のモデル」。両方 n>=5 かつ2日以上。種別と条件：廃止（現行の割り当てのモデルが --available に無い。最優先）／品質（反応の点数の差>=0.15、または検証の有効率の差>=0.20）／速度（所要時間の中央値が現行の0.5倍以下で、反応の点数が0.05を超えて悪化しない）／費用（費用の目安が現行の0.5倍以下で、反応の点数が0.05を超えて悪化しない）／新モデル（known_models に無いモデルを観測。割り当ては変えず、Review での試用と known への追加だけを提案）。優先順：廃止→品質→速度・費用→新モデル。週に1件だけ。open の提案がある間は新しい提案を出さない。
提案: {"id":"P-YYYYMMDD-xxxx","status":"open","type":"speed","current":{"path":"roles.verify_format","value":"…"},"proposed":"…","evidence":{"n_cur":9,"n_new":6,"median_ms":[83000,27000],"score":[0.82,0.85]},"confidence":"中","rollback":"apply_change.py --rollback C-… --approved"}
確度：両方 n>=10 で差が閾値の2倍以上なら「高」、閾値ちょうどなら「中」、他は「低」。
apply_change.py：反映 `--id P-… --approved --evidence "…"`、却下 `--id P-… --reject`、戻す `--rollback C-… --approved`。--approved が無ければ何もせず終了コード2。反映の手順：バックアップ→一時ファイルに書いて rename→changelog に追記→proposals を更新。最後に必ず「SKILL.md の『モデルの役割』『プロファイル』を親が m_update_skill で同期すること」と表示。

## 9. 週次 automation のプロンプト（全文）
[ORCH-TAG v=1 profile=automation stage=other run=wkly] orchestrator の週次集計。設定・routing.json・スキルは変更しない。
1. export PATH=$HOME/miniconda3/bin:$PATH; cd ~/.scout/m-skills/orchestrator
2. python3 scripts/collect.py を実行。終了コードが0以外、または「警告」を含む出力はそのまま報告に含める。
3. m_list_models の結果のモデルIDを data/available.txt に1行ずつ書く。
4. python3 scripts/report.py --days 7 を実行し、保存先を控える。
5. python3 scripts/propose.py --available data/available.txt を実行する。apply_change.py は実行しない。
6. 反応が未付与の run を新しい順に最大3件選ぶ（run_tag のあるものを優先）。日時・プロファイル・工程・モデルだけを示し、「承認ゲートの結果／次の発話の種類／検証の有効・無効」を質問として並べる。本文やプロンプトは書かない。
7. 次のどれかを満たすときだけ Teams に送る：新しい提案がある、形式の警告がある、未付与が3件以上ある。送る内容は、要約3行、提案のIDと変更案、質問3件、レポートの保存先。どれも満たさなければ「通知なし」とだけ記録する。
設定：schedule「every Monday at 9am」、teamsNotify=auto。

## 10. SKILL.md に足す文（親が m_update_skill で入れる）
## 実績ループ
- 委任プロンプトの先頭行に `[ORCH-TAG v=1 profile=<p> stage=<s> run=<依頼ごとの短ID>]` を入れる。
- 完了時に `python3 ~/.scout/m-skills/orchestrator/scripts/collect.py` を実行する。
- 承認ゲートの結果、次の発話の種類、検証の有効／無効を `log_reaction.py --run-tag <ID> …` で付与する。
- モデルの割り当ての正本は routing.json。変更は提案→承認→apply_change.py の順で行い、ここに同期する。
（既存の「実績の記録」の節は、この節に置き換える。）

## 11. テスト計画
- バックフィル：`collect.py --session <セッションID>` で、完了21件・未完了0件が runs に入る（開始22件のうち1件は実行中の自分なので書かない）。検証ベンチ4件のトークン・所要時間が既知の値と一致。log_reaction の --set-stage verify を付けると、その工程の件数が反映される。
- 冪等性：2回実行して runs.jsonl の行数と sha1 が変わらない。
- 混入の検査：既知のプロンプトの20字の断片が runs.jsonl に含まれない。`/Users/`、`@` が含まれない。全行のキーが許可リストの部分集合。
- 壊れた行：途中で切れたJSON、空行、data の欠落を混ぜても続行し、件数が警告に出る。completed に durationMs が無い形を与えると、形式変更の警告が出て終了コード3。subagent.* の行はあるのに読めた件数が0なら、明示的にエラー。
- 空のデータ：data/ が空でも report と propose が終了コード0で「データなし」を出す。
- 合成データ（一時フォルダ。本番の data/ を汚さない：--data-dir で切り替えられるようにする）：速度の差が0.4倍で両方5件以上→提案1件／片方4件→出ない／複数条件→優先度の高い1件のみ／available に無いモデル→廃止／未知のモデル→新モデル／open の提案がある→新しい提案が出ない。
- 反映と戻し：--approved が無ければ拒否（終了コード2）。反映後に --rollback すると routing.json がバイト単位で元に戻る。

## 12. 落とし穴
1. 重複排除は session_id と toolCallId を組み合わせる。2. 実行中のセッションの最後の行は書きかけのことがある。完了だけを書き、書きかけの行は飛ばす。3. AIU は親の作業を含み約3分粒度。実行ごとに割り振らない。4. トークンは累計の合計だけ。費用は目安で、モデル間の比較にだけ使う。5. 週次 automation 自身の実行は profile=automation として比較から外す。6. 形式の変更は件数0として黙って出る。「subagent.* の行はあるのに読めた件数が0」なら明示的にエラーにする。
