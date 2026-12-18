#!/usr/bin/env python3
"""提案の反映・却下と、反映の取り消し。ユーザー承認(--approved)が無ければ何もしない。"""
import argparse
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C

SYNC = "SKILL.md の『モデルの役割』『プロファイル』を、反映後の routing.json に合わせて更新すること（Scout では親が m_update_skill で同期）"


def get_path(routing, path):
    if path == "known_models":
        return routing.get("known_models")
    parts = path.split(".")
    if len(parts) != 2 or parts[0] != "roles" or parts[1] not in routing["roles"]:
        raise ValueError("未対応のパス: %s" % path)
    return routing["roles"][parts[1]]


def next_change_id(changes, ymd):
    n = sum(1 for c in changes if (c.get("change_id") or "").startswith("C-%s-" % ymd))
    return "C-%s-%02d" % (ymd, n + 1)


def backup(P, routing_path, ts):
    os.makedirs(P["backups"], exist_ok=True)
    name = "routing.%s.json" % ts
    i = 1
    while os.path.exists(os.path.join(P["backups"], name)):
        i += 1
        name = "routing.%s_%d.json" % (ts, i)
    shutil.copy2(routing_path, os.path.join(P["backups"], name))
    return name


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    C.add_common_args(ap)
    ap.add_argument("--id", help="反映・却下する提案ID")
    ap.add_argument("--approved", action="store_true", help="ユーザーが承認した")
    ap.add_argument("--evidence", help="承認の証跡 例: session:<id> turn:<n>")
    ap.add_argument("--reject", action="store_true")
    ap.add_argument("--rollback", metavar="CHANGE_ID")
    args = ap.parse_args()
    P = C.paths(args)

    if args.reject:
        if not args.id:
            print("エラー: --id が必要です")
            return C.EXIT_ERR
    elif args.rollback:
        if not args.approved:
            print("拒否: --approved がありません。ユーザーの承認なしには戻しません")
            return C.EXIT_NOT_APPROVED
    elif args.id:
        if not args.approved:
            print("拒否: --approved がありません。ユーザーの承認なしには反映しません")
            return C.EXIT_NOT_APPROVED
        if not args.evidence:
            print("エラー: --evidence（承認の証跡）が必要です")
            return C.EXIT_ERR
    else:
        print("エラー: --id か --rollback を指定してください")
        return C.EXIT_NOT_APPROVED if not args.approved else C.EXIT_ERR

    try:
        routing = C.load_routing(args.routing)
        props, _ = C.read_jsonl(P["proposals"])
        changes, _ = C.read_jsonl(P["changelog"])
    except C.FormatError as e:
        print("形式エラー: %s" % e)
        return C.EXIT_FORMAT
    now = C.now_utc()

    if args.reject:
        p = next((x for x in props if x.get("id") == args.id), None)
        if not p or p.get("status") != "open":
            print("エラー: open の提案 %s が見つかりません" % args.id)
            return C.EXIT_ERR
        p["status"] = "rejected"
        p["rejected_at"] = C.iso(now)
        C.rewrite_jsonl(P["proposals"], props)
        print("却下しました: %s" % args.id)
        return C.EXIT_OK

    ts = now.strftime("%Y%m%dT%H%M%SZ")
    if args.rollback:
        ch = next((c for c in changes if c.get("change_id") == args.rollback), None)
        if not ch or ch.get("op") != "apply":
            print("エラー: 反映(apply)の変更 %s が見つかりません" % args.rollback)
            return C.EXIT_ERR
        if any(c.get("rollback_of") == args.rollback for c in changes):
            print("エラー: %s はすでに戻し済みです" % args.rollback)
            return C.EXIT_ERR
        later = [c for c in changes if c.get("op") == "apply" and (c.get("ts") or "") > (ch.get("ts") or "")
                 and not any(x.get("rollback_of") == c.get("change_id") for x in changes)]
        if later:
            print("エラー: これより後の反映 %s があります。新しい方から順に戻してください" % later[-1].get("change_id"))
            return C.EXIT_ERR
        bpath = os.path.join(P["backups"], os.path.basename(ch.get("backup") or ""))
        if not os.path.isfile(bpath):
            print("エラー: バックアップが見つかりません: %s" % bpath)
            return C.EXIT_ERR
        cur_before = get_path(routing, ch["path"])
        bname = backup(P, args.routing, ts)
        with open(bpath, "rb") as f:
            data = f.read()
        C.atomic_write(args.routing, data)
        restored = get_path(json.loads(data.decode("utf-8")), ch["path"])
        cid = next_change_id(changes, now.strftime("%Y%m%d"))
        C.append_jsonl(P["changelog"], [{
            "change_id": cid, "proposal_id": ch.get("proposal_id"), "ts": C.iso(now), "op": "rollback",
            "path": ch["path"], "before": cur_before, "after": restored, "approved_by": "user",
            "approval_evidence": args.evidence or "", "backup": "data/backups/" + bname, "rollback_of": args.rollback}])
        for p in props:
            if p.get("id") == ch.get("proposal_id"):
                p["status"] = "rolled_back"
        C.rewrite_jsonl(P["proposals"], props)
        print("戻しました: %s（%s: %s → %s）change_id=%s" % (args.rollback, ch["path"], cur_before, restored, cid))
        print("次の作業: " + SYNC)
        return C.EXIT_OK

    p = next((x for x in props if x.get("id") == args.id), None)
    if not p or p.get("status") != "open":
        print("エラー: open の提案 %s が見つかりません" % args.id)
        return C.EXIT_ERR
    if not p.get("proposed"):
        print("エラー: この提案には移行先がありません（手動で選定してから）。却下するなら --reject")
        return C.EXIT_ERR
    path = p["current"]["path"]
    try:
        before = get_path(routing, path)
    except ValueError as e:
        print("エラー: %s" % e)
        return C.EXIT_ERR
    new = json.loads(json.dumps(routing))
    if path == "known_models":
        after = list(before or [])
        if p["proposed"] not in after:
            after.append(p["proposed"])
        new["known_models"] = after
    else:
        if before != p["current"].get("value"):
            print("エラー: routing.json の現在値（%s）が提案作成時（%s）と違います。提案を出し直してください" % (before, p["current"].get("value")))
            return C.EXIT_ERR
        after = p["proposed"]
        new["roles"][path.split(".")[1]] = after
    new["updated_at"] = now.strftime("%Y-%m-%d")
    bname = backup(P, args.routing, ts)
    C.atomic_write(args.routing, json.dumps(new, ensure_ascii=False, indent=2) + "\n")
    cid = next_change_id(changes, now.strftime("%Y%m%d"))
    C.append_jsonl(P["changelog"], [{
        "change_id": cid, "proposal_id": p["id"], "ts": C.iso(now), "op": "apply", "path": path,
        "before": before, "after": after, "approved_by": "user", "approval_evidence": args.evidence,
        "backup": "data/backups/" + bname}])
    p["status"] = "applied"
    p["change_id"] = cid
    C.rewrite_jsonl(P["proposals"], props)
    print("反映しました: %s %s → %s  change_id=%s  戻す: apply_change.py --rollback %s --approved" % (path, before, after, cid, cid))
    print("次の作業: " + SYNC)
    return C.EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
