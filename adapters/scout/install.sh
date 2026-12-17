#!/bin/bash
# Orchestrator スキルの導入（Scout 用）。既存の data/ は上書きしない。
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
DEST="${SCOUT_SKILLS_DIR:-$HOME/.scout/m-skills}/orchestrator"

echo "導入先: $DEST"
if [ -d "$DEST" ]; then
  BK="$DEST.backup.$(date +%Y%m%d%H%M%S)"
  echo "既存のスキルがあります。バックアップを作ります: $BK"
  cp -R "$DEST" "$BK"
fi
mkdir -p "$DEST/scripts" "$DEST/data"

# 本体（data/ は既存を残す。無いときだけ空の履歴ファイルを作る）
cp "$HERE/orchestrator/SKILL.md" "$HERE/orchestrator/VERIFY_PROMPT.md" "$HERE/orchestrator/DESIGN_ROUTER.md" "$DEST/"
cp "$HERE/orchestrator/scripts/"*.py "$DEST/scripts/"
if [ -f "$DEST/routing.json" ]; then
  echo "routing.json は既にあります。上書きしません（新しい版は routing.json.new として置きます）"
  cp "$HERE/orchestrator/routing.json" "$DEST/routing.json.new"
else
  cp "$HERE/orchestrator/routing.json" "$DEST/routing.json"
fi
[ -f "$DEST/data/changelog.jsonl" ] || : > "$DEST/data/changelog.jsonl"

# 動作確認（Python 3 が必要）
PY="$(command -v python3 || true)"
if [ -z "$PY" ]; then echo "python3 が見つかりません。スクリプトは動きません。"; exit 1; fi
"$PY" - <<PYEOF
import ast,glob,json,os
d=os.path.expanduser("$DEST")
for f in glob.glob(d+"/scripts/*.py"): ast.parse(open(f,encoding="utf8").read())
r=json.load(open(d+"/routing.json")); print("構文OK / routing.json v%s のロール: %s" % (r.get("version"), ", ".join(r["roles"])))
PYEOF

cat <<MSG

導入しました。次の手順は README.md の「導入の手順」を見てください（Scout への登録は手動です）。
  1. Scout で /orchestrator スキルを登録する（SKILL.md の内容。README の 2 を参照）
  2. 業務スキルの冒頭に snippets/skill_header.md を 1 段落足す
  3. 必要なら、週次の automation を作る（snippets/weekly_automation_prompt.md）
MSG
