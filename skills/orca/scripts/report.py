#!/usr/bin/env python3
"""runs と reactions から週次レポート（Markdown）を作る。"""
import argparse
import os
import sys
import json

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C

MIN_N = 5


def fmt_ms(ms):
    if ms is None:
        return "-"
    return "%.1f秒" % (ms / 1000.0)


def fmt_num(x, nd=0):
    if x is None:
        return "-"
    return ("%." + str(nd) + "f") % x if nd else "{:,}".format(int(round(x)))


def fmt_pct(x):
    return "-" if x is None else "%.0f%%" % (x * 100)


def fmt_sc(x):
    return "-" if x is None else "%.2f" % x


def table(title, key_name, groups, notes):
    out = ["", "### " + title, "", "| %s | 件数 | 所要中央値 | 所要P90 | トークン中央値 | 費用目安合計(USD) | 反応点 | 備考 |" % key_name,
           "|---|---:|---:|---:|---:|---:|---:|---|"]
    for k in sorted(groups):
        s = C.group_stats(groups[k])
        note = "参考（n<%d）" % MIN_N if s["n"] < MIN_N else ""
        out.append("| %s | %d | %s | %s | %s | %s | %s | %s |" % (
            k, s["n"], fmt_ms(s["median_ms"]), fmt_ms(s["p90_ms"]), fmt_num(s["median_tokens"]),
            fmt_num(s["sum_est"], 2), fmt_sc(s["score"]), note))
        if s["n"] < MIN_N:
            notes.append("%s=%s: n=%d" % (key_name, k, s["n"]))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    C.add_common_args(ap)
    ap.add_argument("--days", type=int, default=7)
    ap.add_argument("--out")
    args = ap.parse_args()
    P = C.paths(args)
    try:
        routing = C.load_routing(args.routing)
        runs, rs = C.read_jsonl(P["runs"], expect_v=1)
        reactions, xs = C.read_jsonl(P["reactions"], expect_v=1)
    except C.FormatError as e:
        print("形式エラー: %s" % e)
        return C.EXIT_FORMAT

    now = C.now_utc()
    since = now.timestamp() - args.days * 86400
    inwin = [r for r in runs if (C.parse_ts(r.get("ended_at")) or 0) >= since]
    eff = C.effective_runs(inwin, reactions)
    auto = [r for r in eff if r["eff_profile"] == "automation"]
    cmp_ = [r for r in eff if r["eff_profile"] != "automation"]

    lines = ["# Orchestrator 週次レポート", ""]
    if not runs or not inwin:
        lines += ["データなし"] if not runs else ["期間（直近%d日）にデータなし" % args.days]
        lines += skill_section(P, now, args.days)
        text = "\n".join(lines) + "\n"
        emit(text, args, now)
        return C.EXIT_OK

    state = {}
    try:
        with open(P["state"], "r", encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        pass

    lines += ["## 期間と件数", "",
              "- 期間: 直近 %d 日（〜%s UTC）" % (args.days, C.iso(now)),
              "- 完了した run: %d 件（比較対象 %d 件、automation %d 件は比較から除外）" % (len(eff), len(cmp_), len(auto)),
              "- %s" % C.COST_CAVEAT, "", "## 集計"]
    notes = []
    by = {}
    for r in cmp_:
        by.setdefault(r.get("model") or "不明", []).append(r)
    lines += table("モデル別", "モデル", by, notes)
    by = {}
    for r in cmp_:
        by.setdefault(r["eff_profile"], []).append(r)
    lines += table("プロファイル別", "プロファイル", by, notes)
    by = {}
    for r in cmp_:
        by.setdefault(r["eff_stage"], []).append(r)
    lines += table("工程別", "工程", by, notes)

    st = C.group_stats(cmp_)
    reacted = [r for r in cmp_ if r["has_reaction"]]
    lines += ["", "## 反応", "",
              "- 反応の点数（反応のある run の平均）: %s（点数のある run %d 件）" % (fmt_sc(st["score"]), st["n_score"]),
              "- 反応が未付与の run: %d 件 / %d 件" % (len(cmp_) - len(reacted), len(cmp_)),
              "", "## 検証の有効・無効", ""]
    if st["valid"] + st["invalid"]:
        lines.append("- 有効 %d / 無効 %d（有効率 %s）。検証工程(verify/verify2)の反応を、対象ごとに1回だけ集計" % (st["valid"], st["invalid"], fmt_pct(st["valid_rate"])))
        vm = {}
        for r in cmp_:
            if r["eff_stage"] in ("verify", "verify2"):
                vm.setdefault(r.get("model") or "不明", []).append(r)
        for m in sorted(vm):
            s = C.group_stats(vm[m])
            if s["valid"] + s["invalid"]:
                lines.append("  - %s: 有効 %d / 無効 %d（%s）" % (m, s["valid"], s["invalid"], fmt_pct(s["valid_rate"])))
    else:
        lines.append("- 記録なし")

    lines += ["", "## バッチのAIU差分", "", "- 注: %s" % C.AIU_CAVEAT, ""]
    seen = set()
    brows = []
    for r in sorted(cmp_, key=lambda x: x.get("ended_at") or "", reverse=True):
        if r["batch_id"] in seen or r.get("batch_aiu_delta") is None:
            continue
        seen.add(r["batch_id"])
        brows.append(r)
    if brows:
        lines += ["| バッチ | 終了 | run数 | プロファイル | AIU差分 | 目安USD(仮定) |", "|---|---|---:|---|---:|---:|"]
        for r in brows[:10]:
            lines.append("| %s | %s | %d | %s | %.1f | %.2f |" % (r["batch_id"], r["ended_at"], r.get("batch_size") or 1,
                                                                   r["eff_profile"], r["batch_aiu_delta"], r["batch_aiu_delta"] * 0.01))
    else:
        lines.append("- 算出できたバッチなし")

    untagged = sum(1 for r in cmp_ if r["eff_profile"] == "untagged")
    unfinished = 0
    for fv in (state.get("files") or {}).values():
        for key, sa in fv.get("open") or []:
            t = C.parse_ts(sa)
            if t is not None and now.timestamp() - t > 6 * 3600:
                unfinished += 1
    lines += ["", "## データの限界と警告", ""]
    lines.append("- 未タグ(untagged)の比率: %d / %d（%s）" % (untagged, len(cmp_), fmt_pct(untagged / float(len(cmp_))) if cmp_ else "-"))
    lines.append("- 未完了（中断の疑い: 開始から6時間超で完了なし）: %d 件（期間を問わず全体）" % unfinished)
    lc = state.get("last_collect")
    if lc:
        lines.append("- 直近の収集(%s): 壊れた行 %d、形式エラー %d、タグ警告 %s" % (lc.get("at"), lc.get("bad_lines", 0), lc.get("format_errors", 0), json.dumps(lc.get("warns") or {}, ensure_ascii=False)))
    else:
        lines.append("- 収集の状態ファイルなし（形式の警告は不明）")
    if rs["bad"] or xs["bad"]:
        lines.append("- 壊れた行を無視: runs %d、reactions %d" % (rs["bad"], xs["bad"]))
    lines.append("- 参考（n<%d）の区分: %d 件" % (MIN_N, len(notes)) + ("（" + "、".join(notes[:12]) + "）" if notes else ""))
    lines += skill_section(P, now, args.days)
    emit("\n".join(lines) + "\n", args, now)
    return C.EXIT_OK


def skill_section(P, now, days):
    """スキルの読み込み（観測）。委任の有無にかかわらず出す。"""
    L = ["", "## スキルの読み込み（観測）", ""]
    try:
        rows, st = C.read_jsonl(P["skill_reads"], expect_v=1)
    except C.FormatError as e:
        return L + ["- 形式の警告: %s" % e]
    if st["bad"]:
        L.append("- 警告: skill_reads.jsonl の壊れた行 %d 件を無視しました" % st["bad"])
    rows = [r for r in rows if isinstance(r.get("skill"), str)]
    if not rows:
        return L + ["- 記録なし（collect.py を実行してください）"]
    since = now.timestamp() - days * 86400
    win = [r for r in rows if (C.parse_ts(r.get("ts")) or 0) >= since]
    reads = {}
    for r in win:
        if r.get("kind") == "read":
            e = reads.setdefault(r.get("skill"), [0, "", r.get("scope")])
            e[0] += 1
            e[1] = max(e[1], r.get("ts") or "")
    L.append("- 期間: 直近 %d 日（イベントの時刻で区切り、toolCallId で重複を除く）。読み込み %d 回、スキル %d 種" % (
        days, sum(e[0] for e in reads.values()), len(reads)))
    if reads:
        L += ["", "| スキル | 範囲 | 回数 | 最後 |", "|---|---|---:|---|"]
        for nm, (n, last, sc) in sorted(reads.items(), key=lambda kv: (-kv[1][0], kv[0]))[:15]:
            L.append("| %s | %s | %d | %s |" % (nm, sc, n, last[:10]))
    enabled, _src = C.skill_catalog()
    if enabled is None:
        L += ["", "- 期間内に読み込みが0回のローカルスキル（有効）: 不明（スキルの一覧を読めません）"]
    else:
        zero = [n for n in enabled if n not in reads]
        L += ["", "- 期間内に読み込みが0回のローカルスキル（有効）: %s" % ("、".join(zero) if zero else "なし")]
    sus = {}
    for r in win:
        if r.get("kind") == "suspect_path":
            sus[r.get("skill")] = sus.get(r.get("skill"), 0) + 1
    L.append("- 参考：同じセッションで読み込まずに、スキルのフォルダを直接触った回数: %s（スクリプトの再実行などの可能性もあり、問題とは限らない）" % (
        "、".join("%s %d" % kv for kv in sorted(sus.items(), key=lambda kv: -kv[1])[:8]) if sus else "なし"))
    return L


def emit(text, args, now):
    sys.stdout.write(text)
    if args.out:
        out = args.out
        if out == "auto":
            y, w, _ = now.isocalendar()
            out = os.path.join(C.paths(args)["reports"], "%d-W%02d.md" % (y, w))
        C.atomic_write(out, text)
        sys.stderr.write("保存先: %s\n" % out)


if __name__ == "__main__":
    sys.exit(main())
