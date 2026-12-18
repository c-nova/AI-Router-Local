#!/usr/bin/env python3
"""反応（承認ゲート、次の発話、検証の有効・無効、プロファイル・工程の後付け）を reactions.jsonl に追記する。"""
import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C

FIELDS = ["gate", "next", "verify_valid", "verify_invalid", "set_profile", "set_stage", "note_code"]


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    C.add_common_args(ap, routing=False)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--run-tag")
    g.add_argument("--run-key")
    g.add_argument("--batch")
    ap.add_argument("--gate", choices=list(C.GATES))
    ap.add_argument("--next", dest="next_", choices=list(C.NEXTS))
    ap.add_argument("--verify-valid", type=int)
    ap.add_argument("--verify-invalid", type=int)
    ap.add_argument("--set-profile", choices=C.PROFILES)
    ap.add_argument("--set-stage", choices=C.STAGES)
    ap.add_argument("--note-code")
    ap.add_argument("--allow-missing", action="store_true", help="runs.jsonl に対象が無くても記録する")
    args = ap.parse_args()
    P = C.paths(args)

    if args.run_tag:
        tt, target = "run_tag", args.run_tag
        if not re.match(r"^[A-Za-z0-9]{4,12}$", target):
            print("エラー: run-tag は英数字4〜12字です")
            return C.EXIT_ERR
    elif args.run_key:
        tt, target = "run_key", args.run_key
    else:
        tt, target = "batch", args.batch
    if args.note_code is not None and not re.match(r"^[a-z_]{1,24}$", args.note_code):
        print("エラー: note-code は [a-z_]{1,24} のみ（自由文は不可）")
        return C.EXIT_ERR
    for n in (args.verify_valid, args.verify_invalid):
        if n is not None and n < 0:
            print("エラー: 件数は0以上")
            return C.EXIT_ERR
    vals = {"gate": args.gate, "next": args.next_, "verify_valid": args.verify_valid,
            "verify_invalid": args.verify_invalid, "set_profile": args.set_profile,
            "set_stage": args.set_stage, "note_code": args.note_code}
    if all(v is None for v in vals.values()):
        print("エラー: 付与する項目がありません")
        return C.EXIT_ERR

    try:
        runs, _ = C.read_jsonl(P["runs"], expect_v=1)
        old, _ = C.read_jsonl(P["reactions"], expect_v=1)
    except C.FormatError as e:
        print("形式エラー: %s" % e)
        return C.EXIT_FORMAT
    col = {"run_tag": "run_tag", "run_key": "run_key", "batch": "batch_id"}[tt]
    hit = [r for r in runs if r.get(col) == target]
    if not hit and not args.allow_missing:
        print("エラー: 対象の run が runs.jsonl に見つかりません（先に collect.py を実行。意図的なら --allow-missing）")
        return C.EXIT_ERR

    # 同じ対象の現在の有効値と同一なら何もしない（冪等）
    cur = {}
    for r in sorted([x for x in old if x.get("target_type") == tt and x.get("target") == target], key=lambda x: x.get("ts") or ""):
        for f in FIELDS:
            if r.get(f) is not None:
                cur[f] = r[f]
    if all(v is None or cur.get(k) == v for k, v in vals.items()):
        print("変更なし（同じ内容が記録済み）。対象 run %d 件" % len(hit))
        return C.EXIT_OK

    ts = C.iso(C.now_utc())
    row = {"v": 1, "reaction_id": C.sha1("%s|%s|%s|%s" % (tt, target, sorted((k, str(v)) for k, v in vals.items()), ts), 12),
           "ts": ts, "target_type": tt, "target": target}
    row.update(vals)
    row = {k: row[k] for k in C.REACTION_KEYS if k in row}
    C.append_jsonl(P["reactions"], [row])
    print("記録: %s=%s 対象 run %d 件 reaction_id=%s" % (tt, target, len(hit), row["reaction_id"]))
    return C.EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
