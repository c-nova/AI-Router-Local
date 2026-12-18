#!/usr/bin/env python3
"""Scout のセッション記録から subagent の完了実行を集めて data/runs.jsonl へ追記する（増分・冪等）。"""
import argparse
import bisect
import glob
import json
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import common as C

TYPE_RE = re.compile(r'^\{\s*"type"\s*:\s*"([^"]+)"')
TAG_RE = re.compile(r"\[ORCH-TAG v=(\d+)((?: [a-z]+=[\w-]+)*)\]")
KV_RE = re.compile(r" ([a-z]+)=([\w-]+)")
RUNTAG_RE = re.compile(r"^[A-Za-z0-9]{4,12}$")
SKILL_PATH_RE = re.compile(r"\.(?:scout/m-skills|copilot/skills|agents/skills|github/skills|claude/skills)/([A-Za-z0-9][A-Za-z0-9._-]{0,80})/")
SKILL_TOOL_LINE_RE = re.compile(r'"name"\s*:\s*"skill"')
SKILL_READ_TOOLS = {"m_get_skill": "name", "skill": "skill"}
SKILL_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")
TAG_WINDOW = 400
OPEN_AFTER_S = 6 * 3600
WANT = ("session.start", "subagent.started", "subagent.completed", "session.usage_checkpoint", "assistant.message")


def parse_tag(prompt, warn):
    if not isinstance(prompt, str):
        return None
    m = TAG_RE.search(prompt.lstrip()[:TAG_WINDOW])
    if not m:
        return None
    if int(m.group(1)) >= 2:
        warn("tag_version_gt1")
    kv = dict(KV_RE.findall(m.group(2)))
    out = {"profile": "untagged", "stage": "unknown", "run_tag": None}
    if "profile" in kv:
        if kv["profile"] in C.PROFILES:
            out["profile"] = kv["profile"]
        else:
            out["profile"] = "invalid"
            warn("tag_invalid_profile")
    if "stage" in kv:
        if kv["stage"] in C.STAGES:
            out["stage"] = kv["stage"]
        else:
            out["stage"] = "invalid"
            warn("tag_invalid_stage")
    if "run" in kv:
        if RUNTAG_RE.match(kv["run"]):
            out["run_tag"] = kv["run"]
        else:
            warn("tag_invalid_run")
    return out


def collect_skill_events(d, reqs, ts):
    """スキルの読み込みと、スキルのフォルダへの直接アクセスを集める。スキル名とツール呼び出しIDだけを残す。"""
    for r in reqs:
        if not isinstance(r, dict) or not r.get("toolCallId"):
            continue
        a = r.get("arguments") if isinstance(r.get("arguments"), dict) else {}
        key = SKILL_READ_TOOLS.get(r.get("name"))
        if key:
            nm = a.get(key)
            if isinstance(nm, str) and SKILL_NAME_RE.match(nm):
                d["skill_reads"].append({"tid": r["toolCallId"], "skill": nm, "ts": ts, "kind": "read"})
            continue
        if r.get("name") in ("task", "m_update_skill", "m_create_skill", "m_delete_skill"):
            continue
        for nm in set(SKILL_PATH_RE.findall(json.dumps(a, ensure_ascii=False))):
            d["skill_reads"].append({"tid": r["toolCallId"], "skill": nm, "ts": ts, "kind": "suspect_path"})


def build_skill_rows(d, folder_sid, scopes, collected_at):
    """同じセッションで読み込み済みのスキルへのパス参照は、疑いとして数えない。"""
    sid = d["session_id"] or folder_sid
    read = set(e["skill"] for e in d["skill_reads"] if e["kind"] == "read")
    rows = []
    for e in d["skill_reads"]:
        if e["kind"] == "suspect_path" and (e["skill"] in read or e["skill"] in ("orchestrator", "orca")):
            continue
        rows.append({
            "v": 1, "read_key": C.sha1("%s|%s|%s|%s" % (sid, e["tid"], e["skill"], e["kind"]), 16),
            "session_id": sid, "ts": C.epoch_iso(e["ts"]) if e["ts"] is not None else None,
            "skill": e["skill"], "scope": scopes.get(e["skill"], "other"), "kind": e["kind"],
            "collector": "collect.py/1"})
    return rows


def local_scopes():
    names, _ = C.skill_catalog()
    return dict((n, "local") for n in (names or []))


def scan_file(path, st):
    """1ファイルを1行ずつ読み、必要なイベントだけ集める。"""
    d = {"skill_reads": [], "session_id": None, "started": {}, "completed": {}, "tasks": {}, "msgs": {},
         "cps_t": [], "cps_v": [], "sub_lines": 0, "started_ok": 0, "completed_ok": 0,
         "completed_seen": 0, "legacy": 0, "fmt_err": 0, "bad": 0, "malformed": 0, "partial_tail": 0}
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        prev_bad = False
        for line in f:
            prev_bad = False
            if not line.strip():
                continue
            m = TYPE_RE.match(line[:120])
            if not m:
                st = line.lstrip()
                if not st.startswith("{"):
                    d["bad"] += 1
                    prev_bad = True
                elif not st.rstrip().endswith("}"):
                    if line.endswith("\n"):
                        d["bad"] += 1
                    else:
                        d["partial_tail"] += 1
                    prev_bad = True
                continue
            t = m.group(1)
            if t not in WANT:
                continue
            if t == "assistant.message" and not ('"task"' in line or '"m_get_skill"' in line
                                                 or SKILL_TOOL_LINE_RE.search(line) or "skills/" in line):
                continue
            if t.startswith("subagent."):
                d["sub_lines"] += 1
            try:
                o = json.loads(line)
            except ValueError:
                if line.endswith("\n"):
                    d["bad"] += 1
                else:
                    d["partial_tail"] += 1
                prev_bad = True
                continue
            data = o.get("data") if isinstance(o, dict) else None
            ts = C.parse_ts(o.get("timestamp")) if isinstance(o, dict) else None
            if not isinstance(data, dict):
                d["malformed"] += 1
                continue
            if t == "session.start":
                sid = data.get("sessionId")
                if isinstance(sid, str) and sid:
                    d["session_id"] = sid
            elif t == "session.usage_checkpoint":
                v = data.get("totalNanoAiu")
                if ts is not None and isinstance(v, (int, float)):
                    d["cps_t"].append(ts)
                    d["cps_v"].append(v)
            elif t == "assistant.message":
                mid = data.get("messageId")
                reqs = data.get("toolRequests")
                if not isinstance(reqs, list) or not mid:
                    continue
                collect_skill_events(d, reqs, ts)
                tasks = [r for r in reqs if isinstance(r, dict) and r.get("name") == "task" and r.get("toolCallId")]
                for r in tasks:
                    a = r.get("arguments") if isinstance(r.get("arguments"), dict) else {}
                    wl = []
                    tag = parse_tag(a.get("prompt"), lambda k: d.setdefault("warns", {}).__setitem__(k, d.get("warns", {}).get(k, 0) + 1))
                    d["tasks"][r["toolCallId"]] = {
                        "msg": mid, "tag": tag,
                        "model_req": a.get("model") if isinstance(a.get("model"), str) else None,
                        "agent_type": a.get("agent_type") if isinstance(a.get("agent_type"), str) else None,
                        "mode": a.get("mode") if isinstance(a.get("mode"), str) else "sync",
                    }
                if tasks:
                    d["msgs"][mid] = len(tasks)
            elif t == "subagent.started":
                tid = data.get("toolCallId")
                if tid and ts is not None:
                    d["started"][tid] = ts
                    d["started_ok"] += 1
                else:
                    d["fmt_err"] += 1
            elif t == "subagent.completed":
                d["completed_seen"] += 1
                tid = data.get("toolCallId")
                dur = data.get("durationMs")
                tok = data.get("totalTokens")
                num = (int, float)
                # 旧形式：durationMs と totalTokens のどちらか、または両方が無い完了イベント（実データで確認済み）。
                # 形式変更ではなく、集計に使えない行として警告つきで飛ばす。
                if tid and ts is not None and (dur is None or tok is None):
                    d["legacy"] += 1
                    continue
                if (not tid or ts is None or isinstance(dur, bool) or not isinstance(dur, num)
                        or isinstance(tok, bool) or not isinstance(tok, num)):
                    d["fmt_err"] += 1
                    continue
                d["completed_ok"] += 1
                tc = data.get("totalToolCalls")
                d["completed"][tid] = {
                    "ts": ts, "dur": int(dur), "tok": int(tok),
                    "model": data.get("model") if isinstance(data.get("model"), str) else None,
                    "agent": data.get("agentName") if isinstance(data.get("agentName"), str) else None,
                    "calls": int(tc) if isinstance(tc, num) and not isinstance(tc, bool) else None,
                }
    return d


def build_runs(d, folder_sid, routing, collected_at):
    sid = d["session_id"] or folder_sid
    runs = []
    batches = {}
    for tid, c in d["completed"].items():
        task = d["tasks"].get(tid)
        mid = task["msg"] if task else None
        bkey = mid or tid
        batches.setdefault(bkey, []).append(tid)
    cps_t, cps_v = d["cps_t"], d["cps_v"]
    for bkey, tids in batches.items():
        size = d["msgs"].get(bkey, 1) if bkey in d["msgs"] else 1
        aiu = None
        if len(tids) == size and cps_t:
            starts = []
            for t in tids:
                s = d["started"].get(t)
                starts.append(s if s is not None else d["completed"][t]["ts"] - d["completed"][t]["dur"] / 1000.0)
            t0 = min(starts)
            t1 = max(d["completed"][t]["ts"] for t in tids)
            i = bisect.bisect_left(cps_t, t0) - 1
            j = bisect.bisect_right(cps_t, t1)
            if i >= 0 and j < len(cps_t):
                aiu = round((cps_v[j] - cps_v[i]) / 1e9, 3)
        batch_id = C.sha1(sid + bkey, 12)
        for t in tids:
            c = d["completed"][t]
            task = d["tasks"].get(t) or {}
            tag = task.get("tag")
            model = c["model"] or task.get("model_req")
            started = d["started"].get(t)
            if started is None:
                started = c["ts"] - c["dur"] / 1000.0
            runs.append({
                "v": 1, "run_key": C.sha1(sid + t, 16), "session_id": sid, "batch_id": batch_id,
                "batch_size": size, "started_at": C.epoch_iso(started), "ended_at": C.epoch_iso(c["ts"]),
                "duration_ms": c["dur"], "model": model, "model_req": task.get("model_req"),
                "agent_type": task.get("agent_type") or c["agent"], "mode": task.get("mode") or "sync",
                "total_tokens": c["tok"], "tool_calls": c["calls"],
                "profile": tag["profile"] if tag else "untagged",
                "stage": tag["stage"] if tag else "unknown",
                "run_tag": tag["run_tag"] if tag else None,
                "tag_source": "prompt" if tag else "none",
                "est_usd": C.est_usd(routing, model, c["tok"]), "est_basis": C.EST_BASIS,
                "batch_aiu_delta": aiu, "aiu_note": C.AIU_NOTE,
                "collector": "collect.py/1", "collected_at": collected_at,
            })
    opens = []
    for t, s in d["started"].items():
        if t not in d["completed"]:
            opens.append([C.sha1(sid + t, 16), C.epoch_iso(s)])
    return runs, opens


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    C.add_common_args(ap)
    ap.add_argument("--sessions-dir", default=C.default_sessions_dir())
    ap.add_argument("--session", help="このセッションIDだけを処理する")
    ap.add_argument("--full", action="store_true", help="状態を無視して全ファイルを読み直す（重複は書かない）")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()
    P = C.paths(args)
    try:
        routing = C.load_routing(args.routing)
        existing, est = C.read_jsonl(P["runs"], expect_v=1)
    except C.FormatError as e:
        print("形式エラー: %s" % e)
        return C.EXIT_FORMAT
    seen_keys = set(r.get("run_key") for r in existing)
    try:
        sk_existing, sks = C.read_jsonl(P["skill_reads"], expect_v=1)
    except C.FormatError as e:
        print("形式エラー: %s" % e)
        return C.EXIT_FORMAT
    sk_seen = set(r.get("read_key") for r in sk_existing)
    if sks["bad"]:
        print("警告: skill_reads.jsonl の壊れた行 %d 件を無視しました" % sks["bad"])
    scopes = local_scopes()
    try:
        with open(P["state"], "r", encoding="utf-8") as f:
            state = json.load(f)
        if state.get("v") != 1:
            raise C.FormatError("collect_state.json の形式バージョンが想定外です")
    except FileNotFoundError:
        state = {"v": 1, "files": {}}
    except C.FormatError as e:
        print("形式エラー: %s" % e)
        return C.EXIT_FORMAT
    except ValueError:
        state = {"v": 1, "files": {}}
        print("警告: collect_state.json が壊れていたため全件を読み直します")

    first_skill_pass = (state.get("features") or {}).get("skill_reads") != 1
    reread_all = args.full or first_skill_pass
    new_skill = []
    if not args.session and not os.path.isdir(args.sessions_dir):
        print("エラー: セッション記録の場所が見つかりません: %s（--sessions-dir か環境変数 ORCH_SESSIONS_DIR で指定してください）" % args.sessions_dir)
        return C.EXIT_ERR
    if args.session:
        files = [os.path.join(args.sessions_dir, args.session, "events.jsonl")]
        files = [p for p in files if os.path.exists(p)]
        if not files:
            print("エラー: セッションが見つかりません: %s" % args.session)
            return C.EXIT_ERR
    else:
        files = sorted(glob.glob(os.path.join(args.sessions_dir, "*", "events.jsonl")))
    collected_at = C.iso(C.now_utc())
    tot = {"read": 0, "skipped": 0, "new": 0, "dup": 0, "open": 0, "bad": 0, "partial": 0,
           "malformed": 0, "legacy": 0, "completed_seen": 0, "completed_ok": 0, "fmt_err": 0, "sub_zero": 0, "unreadable": 0}
    warns = {}
    new_runs = []
    t0 = time.time()
    for idx, path in enumerate(files):
        if not args.quiet and len(files) > 50 and idx and idx % 100 == 0:
            sys.stderr.write("  進捗 %d/%d (%.0fs)\n" % (idx, len(files), time.time() - t0))
        try:
            stt = os.stat(path)
        except OSError:
            tot["unreadable"] += 1
            continue
        sig = {"size": stt.st_size, "mtime": round(stt.st_mtime, 3)}
        old = state["files"].get(path)
        if not reread_all and old and old.get("size") == sig["size"] and old.get("mtime") == sig["mtime"]:
            tot["skipped"] += 1
            if old.get("open"):
                tot["open"] += len(old["open"])
            continue
        folder_sid = os.path.basename(os.path.dirname(path))
        try:
            d = scan_file(path, stt)
        except OSError:
            tot["unreadable"] += 1
            continue
        tot["read"] += 1
        for k, v in d.get("warns", {}).items():
            warns[k] = warns.get(k, 0) + v
        for k_src, k_dst in (("bad", "bad"), ("partial_tail", "partial"), ("malformed", "malformed"), ("fmt_err", "fmt_err")):
            tot[k_dst] += d[k_src]
        tot["legacy"] += d["legacy"]
        tot["completed_seen"] += d["completed_seen"]
        tot["completed_ok"] += d["completed_ok"]
        file_fmt_bad = d["fmt_err"] > 0
        if d["sub_lines"] > 0 and d["started_ok"] + d["completed_ok"] + d["legacy"] == 0:
            tot["sub_zero"] += 1
            file_fmt_bad = True
        for r in build_skill_rows(d, folder_sid, scopes, collected_at):
            if r["read_key"] not in sk_seen:
                sk_seen.add(r["read_key"])
                new_skill.append(r)
        runs, opens = build_runs(d, folder_sid, routing, collected_at)
        for r in runs:
            if r["run_key"] in seen_keys:
                tot["dup"] += 1
            else:
                seen_keys.add(r["run_key"])
                new_runs.append(r)
                tot["new"] += 1
        tot["open"] += len(opens)
        if not file_fmt_bad:
            state["files"][path] = {"size": sig["size"], "mtime": sig["mtime"], "open": opens}
        else:
            state["files"].pop(path, None)

    # 許可リストだけを書く
    for r in new_runs:
        for k in list(r.keys()):
            if k not in C.RUN_KEYS:
                del r[k]
    C.append_jsonl(P["runs"], new_runs)
    for r in new_skill:
        for k in list(r.keys()):
            if k not in C.SKILL_READ_KEYS:
                del r[k]
    C.append_jsonl(P["skill_reads"], new_skill)
    if not args.session and tot["unreadable"] == 0:
        state.setdefault("features", {})["skill_reads"] = 1
    if tot["completed_seen"] > 0 and tot["completed_ok"] == 0 and tot["fmt_err"] == 0 and tot["read"] > 0:
        tot["fmt_err"] += tot["completed_seen"]
    fmt_fail = tot["fmt_err"] > 0 or tot["sub_zero"] > 0
    state["last_collect"] = {
        "at": collected_at, "bad_lines": tot["bad"], "malformed": tot["malformed"],
        "format_errors": tot["fmt_err"] + tot["sub_zero"], "warns": warns,
    }
    os.makedirs(P["dir"], exist_ok=True)
    C.atomic_write(P["state"], json.dumps(state, ensure_ascii=False, indent=1) + "\n")

    print("スキル読み込み: 新規 %d 件（読み込み %d、パス直参照の疑い %d）%s" % (
        len(new_skill), sum(1 for r in new_skill if r["kind"] == "read"),
        sum(1 for r in new_skill if r["kind"] == "suspect_path"), "（初回は全ファイルを読み直し）" if first_skill_pass else ""))
    print("処理: ファイル %d 件（読込 %d / 変更なしで省略 %d）、新規 run %d 件、既存 %d 件、未完了(開始のみ) %d 件、%.1f 秒"
          % (len(files), tot["read"], tot["skipped"], tot["new"], tot["dup"], tot["open"], time.time() - t0))
    msgs = []
    if tot["bad"]:
        msgs.append("壊れた行を %d 件飛ばしました" % tot["bad"])
    if tot["partial"]:
        msgs.append("書きかけの末尾行を %d 件飛ばしました（実行中のセッション）" % tot["partial"])
    if tot["legacy"]:
        msgs.append("所要時間またはトークンの無い旧形式の完了イベントを %d 件飛ばしました（durationMs と totalTokens のどちらかが無いもの）" % tot["legacy"])
    if tot["malformed"]:
        msgs.append("data の無いイベントを %d 件飛ばしました" % tot["malformed"])
    if est["bad"]:
        msgs.append("runs.jsonl の壊れた行 %d 件を無視しました" % est["bad"])
    if tot["unreadable"]:
        msgs.append("読めないファイルが %d 件ありました" % tot["unreadable"])
    for k, v in sorted(warns.items()):
        msgs.append("タグの問題 %s: %d 件" % (k, v))
    for m in msgs:
        print("警告: " + m)
    if fmt_fail:
        print("警告: 形式エラー: subagent イベントの必須項目（toolCallId/durationMs/totalTokens）を読めない行が %d 件、"
              "subagent 行はあるのに読めた件数が0のファイルが %d 件。Scout の内部形式が変わった可能性があります。"
              % (tot["fmt_err"], tot["sub_zero"]))
        return C.EXIT_FORMAT
    return C.EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
