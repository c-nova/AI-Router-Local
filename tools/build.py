#!/usr/bin/env python3
"""core/ と adapters/ から、配布物を生成する（標準ライブラリのみ）。

  python3 tools/build.py          生成する
  python3 tools/build.py --check  生成物が最新かだけを調べる（差があれば終了コード1）

生成物：
  .github/skills/orca/                    GitHub Copilot 用（リポジトリのスキル。コミットする）
  skills/orca/                            同じ内容（gh skill install の規約 skills/*/SKILL.md 用）
  dist/scout/orchestrator-skill/          Scout 用の配布物（install.sh で導入する。Scout 版の名前は orchestrator のまま）
"""
import argparse
import os
import shutil
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COPILOT_NAME = "orca"
COPILOT_DIRS = [".github/skills/orca/", "skills/orca/"]
COPILOT_NOTE = """> **Copilot 版の注意**：この設計書は Scout 版（名前は orchestrator）を基にしています。Copilot 版（名前は orca）との違い。
> - 置き場所：スキルのフォルダ（`.github/skills/orca/` か `~/.copilot/skills/orca/`）。文中の `~/.scout/m-skills/orchestrator/` は、これに読み替える。
> - セッション記録：`~/.copilot/session-state/*/events.jsonl`（`--sessions-dir` で変更可）。
> - スキルの一覧：Scout のメタデータが無いので、スキルのフォルダ（`~/.copilot/skills`、`~/.agents/skills`、このスキルの兄弟）を探す。
> - 週次の自動実行と Teams 通知は無い。WEEKLY.md の手順で手動実行する。`m_get_skill`、`m_update_skill`、`m_list_models` は使わない（`skill` ツールを使い、SKILL.md は手で直す）。

"""
DATA_GITIGNORE = "*\n!.gitignore\n!.gitkeep\n"


def read(path):
    with open(os.path.join(ROOT, path), "rb") as f:
        return f.read()


def core_files():
    out = {}
    for f in ("routing.json", "VERIFY_PROMPT.md", "DESIGN_ROUTER.md"):
        out[f] = read("core/" + f)
    sd = os.path.join(ROOT, "core/scripts")
    for f in sorted(os.listdir(sd)):
        if f.endswith(".py"):
            out["scripts/" + f] = read("core/scripts/" + f)
    return out


def build_copilot():
    out = core_files()
    out["VERIFY_PROMPT.md"] = out["VERIFY_PROMPT.md"].replace("orchestratorは読み込まない".encode("utf-8"), "orcaは読み込まない".encode("utf-8"))
    out["DESIGN_ROUTER.md"] = COPILOT_NOTE.encode("utf-8") + out["DESIGN_ROUTER.md"]
    out["SKILL.md"] = read("adapters/copilot/SKILL.md")
    out["WEEKLY.md"] = read("adapters/copilot/WEEKLY.md")
    out["data/.gitkeep"] = b""
    out["data/.gitignore"] = DATA_GITIGNORE.encode()
    return {d + k: v for d in COPILOT_DIRS for k, v in out.items()}


def build_scout():
    base = "dist/scout/orchestrator-skill/"
    out = {"orchestrator/" + k: v for k, v in core_files().items()}
    out["orchestrator/SKILL.md"] = read("adapters/scout/SKILL.md")
    out["orchestrator/data/.gitkeep"] = b""
    out["orchestrator/data/changelog.jsonl"] = b""
    out["README.md"] = read("adapters/scout/README.md")
    out["install.sh"] = read("adapters/scout/install.sh")
    sd = os.path.join(ROOT, "adapters/scout/snippets")
    for f in sorted(os.listdir(sd)):
        out["snippets/" + f] = read("adapters/scout/snippets/" + f)
    return {base + k: v for k, v in out.items()}


def existing(prefix):
    found = {}
    top = os.path.join(ROOT, prefix)
    for d, _, fs in os.walk(top):
        for f in fs:
            if f == ".DS_Store" or d.endswith("__pycache__"):
                continue
            p = os.path.join(d, f)
            found[os.path.relpath(p, ROOT)] = p
    return found


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true")
    a = ap.parse_args()
    want = {}
    want.update(build_copilot())
    want.update(build_scout())
    prefixes = [d.rstrip("/") for d in COPILOT_DIRS] + ["dist/scout/orchestrator-skill"]
    diffs = []
    have = {}
    for pf in prefixes:
        have.update(existing(pf))
    for rel, data in want.items():
        p = os.path.join(ROOT, rel)
        if rel not in have or open(p, "rb").read() != data:
            diffs.append(("変更" if rel in have else "新規", rel))
    for rel in have:
        if rel not in want:
            diffs.append(("余分", rel))
    if a.check:
        for k, r in diffs:
            print("%s: %s" % (k, r))
        print("生成物は最新です" if not diffs else "生成物が古いか、手で変更されています（python3 tools/build.py で再生成）")
        return 1 if diffs else 0
    for pf in prefixes:
        shutil.rmtree(os.path.join(ROOT, pf), ignore_errors=True)
    for rel, data in want.items():
        p = os.path.join(ROOT, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(data)
    for rel in want:
        if rel.endswith("install.sh"):
            os.chmod(os.path.join(ROOT, rel), 0o755)
    print("生成しました：%d ファイル（変更・新規・余分 %d 件）" % (len(want), len(diffs)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
