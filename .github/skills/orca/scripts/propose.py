#!/usr/bin/env python3
"""実績から routing.json の変更案を最大1件作り data/proposals.jsonl に追記する（適用はしない）。"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C

TYPE_ORDER = {"retire": 0, "quality": 1, "speed": 2, "cost": 2, "new_model": 3}


def arm_ok(s, ms):
    return s["n"] >= ms["per_arm"] and s["days"] >= ms["distinct_days"]


def confidence(sc, sn, factor_ok, score_known):
    if not score_known:
        return "低"
    if sc["n"] >= 10 and sn["n"] >= 10 and factor_ok:
        return "高"
    return "中"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    C.add_common_args(ap)
    ap.add_argument("--available", help="利用可能なモデルID（1行1件）のファイル")
    ap.add_argument("--days", type=int, default=90, help="集計に使う直近の日数（既定90）")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()
    P = C.paths(args)
    try:
        routing = C.load_routing(args.routing)
        runs, _ = C.read_jsonl(P["runs"], expect_v=1)
        reactions, _ = C.read_jsonl(P["reactions"], expect_v=1)
        props, _ = C.read_jsonl(P["proposals"])
    except C.FormatError as e:
        print("形式エラー: %s" % e)
        return C.EXIT_FORMAT

    available = None
    if args.available:
        try:
            with open(args.available, "r", encoding="utf-8") as f:
                available = set(l.strip() for l in f if l.strip())
        except OSError as e:
            print("エラー: --available を読めません: %s" % e)
            return C.EXIT_ERR
        if not available:
            print("注意: --available が空のため、廃止の判定は行いません")
            available = None

    if not runs and available is None:
        print("データなし（提案なし）")
        return C.EXIT_OK

    openp = [p for p in props if p.get("status") == "open"]
    if openp:
        print("提案なし: open の提案があります（%s）。先に反映か却下をしてください" % ", ".join(p.get("id", "?") for p in openp))
        return C.EXIT_OK
    now = C.now_utc()
    week_ago = now.timestamp() - 7 * 86400
    recent = [p for p in props if (C.parse_ts(p.get("created_at")) or 0) >= week_ago]
    if recent:
        print("提案なし: 直近7日にすでに提案を出しています（%s）。週に1件まで" % recent[0].get("id", "?"))
        return C.EXIT_OK

    ms = routing.get("min_samples") or {"per_arm": 5, "distinct_days": 2}
    since = now.timestamp() - args.days * 86400
    win = [r for r in runs if (C.parse_ts(r.get("ended_at")) or 0) >= since]
    eff = [r for r in C.effective_runs(win, reactions) if r["eff_profile"] != "automation"]
    roles = routing["roles"]
    cands = []

    # critical は plan を別のモデル（routing.json の profile_overrides）で動かすので、roles の比較には混ぜない
    overridden = set((routing.get("profile_overrides") or {}).keys())
    stage_models = {}
    for r in eff:
        if r["eff_profile"] in overridden and r["eff_stage"] in (routing["profile_overrides"][r["eff_profile"]] or {}):
            continue
        if r["eff_stage"] in C.STAGE_ROLE and r.get("model"):
            stage_models.setdefault(r["eff_stage"], {}).setdefault(r["model"], []).append(r)

    # 廃止
    if available is not None:
        for role, model in sorted(roles.items()):
            if model in available:
                continue
            stages = [s for s, ro in C.STAGE_ROLE.items() if ro == role]
            alts = []
            for m, rs in (stage_models.get(stages[0], {}) if stages else {}).items():
                if m != model and m in available:
                    alts.append((len(rs), m))
            alts.sort(reverse=True)
            prop = alts[0][1] if alts else None
            cands.append({"type": "retire", "role": role, "proposed": prop, "rank": 0,
                          "evidence": {"unavailable_model": model, "alt_n": alts[0][0] if alts else 0},
                          "confidence": "高" if prop else "中",
                          "note": "" if prop else "代替候補が実績に無いため、移行先は手動で選定が必要"})

    # 比較（同じ工程で現行 vs 候補）
    for stage, role in C.STAGE_ROLE.items():
        cur = roles.get(role)
        groups = stage_models.get(stage, {})
        if cur not in groups:
            continue
        sc = C.group_stats(groups[cur])
        if not arm_ok(sc, ms):
            continue
        for m, rs in groups.items():
            if m == cur or (available is not None and m not in available):
                continue
            sn = C.group_stats(rs)
            if not arm_ok(sn, ms):
                continue
            ev = {"n_cur": sc["n"], "n_new": sn["n"], "model_new": m,
                  "median_ms": [sc["median_ms"], sn["median_ms"]], "score": [sc["score"], sn["score"]],
                  "valid_rate": [sc["valid_rate"], sn["valid_rate"]],
                  "median_est_usd": [sc["median_est"], sn["median_est"]], "est_note": C.COST_CAVEAT}
            score_known = sc["score"] is not None and sn["score"] is not None
            d_score = (sn["score"] - sc["score"]) if score_known else None
            d_valid = (sn["valid_rate"] - sc["valid_rate"]) if (sn["valid_rate"] is not None and sc["valid_rate"] is not None) else None
            not_worse = (d_score is None) or d_score >= -0.05 - 1e-9
            base = {"role": role, "proposed": m, "evidence": ev}
            q = (d_score is not None and d_score >= 0.15) or (d_valid is not None and d_valid >= 0.20)
            if q:
                two = (d_score is not None and d_score >= 0.30) or (d_valid is not None and d_valid >= 0.40)
                cands.append(dict(base, type="quality", rank=1, confidence=confidence(sc, sn, two, True),
                                  strength=max(d_score or 0, d_valid or 0)))
            if sc["median_ms"] and sn["median_ms"] is not None and sn["median_ms"] <= 0.5 * sc["median_ms"] and not_worse:
                ratio = sn["median_ms"] / sc["median_ms"]
                cands.append(dict(base, type="speed", rank=2, confidence=confidence(sc, sn, ratio <= 0.25, score_known),
                                  strength=1 - ratio))
            if sc["median_est"] and sn["median_est"] is not None and sn["median_est"] <= 0.5 * sc["median_est"] and not_worse:
                ratio = sn["median_est"] / sc["median_est"]
                cands.append(dict(base, type="cost", rank=2, confidence=confidence(sc, sn, ratio <= 0.25, score_known),
                                  strength=1 - ratio))

    # 新モデル
    known = set(routing.get("known_models") or [])
    seen_models = {}
    for r in eff:
        if r.get("model") and r["model"] not in known:
            seen_models[r["model"]] = seen_models.get(r["model"], 0) + 1
    for m, n in sorted(seen_models.items(), key=lambda x: -x[1]):
        cands.append({"type": "new_model", "role": None, "proposed": m, "rank": 3, "confidence": "低",
                      "evidence": {"n_observed": n},
                      "note": "割り当ては変えない。Review での試用と known_models への追加のみ"})

    if not cands:
        print("提案なし（条件を満たす変更なし）")
        return C.EXIT_OK
    cands.sort(key=lambda c: (c["rank"], 0 if c["type"] == "speed" else 1, -(c.get("strength") or 0)))
    c = cands[0]
    ymd = now.strftime("%Y%m%d")
    if c["type"] == "new_model":
        cur = {"path": "known_models", "value": list(routing.get("known_models") or [])}
    else:
        cur = {"path": "roles." + c["role"], "value": roles[c["role"]]}
    pid = "P-%s-%s" % (ymd, C.sha1("%s|%s|%s" % (c["type"], cur["path"], c["proposed"]), 4))
    prop = {"id": pid, "status": "open", "created_at": C.iso(now), "type": c["type"], "current": cur,
            "proposed": c["proposed"], "evidence": c["evidence"], "confidence": c["confidence"],
            "rollback": "apply_change.py --rollback C-… --approved（反映後の change_id を指定）"}
    if c.get("note"):
        prop["note"] = c["note"]
    if c["type"] == "new_model":
        prop["trial"] = "review"
    if not args.dry_run:
        C.append_jsonl(P["proposals"], [prop])
    import json
    print(("（dry-run）" if args.dry_run else "") + "提案: " + json.dumps(prop, ensure_ascii=False))
    if len(cands) > 1:
        print("見送り（週1件のため）: " + ", ".join("%s:%s" % (x["type"], x.get("role") or x["proposed"]) for x in cands[1:]))
    return C.EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
