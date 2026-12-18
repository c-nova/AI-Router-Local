"""orchestrator 実績ループの共通処理（標準ライブラリのみ、Python 3.9 互換）。"""
import argparse
import hashlib
import json
import os
import sys
import tempfile
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))

EXIT_OK = 0
EXIT_ERR = 1
EXIT_NOT_APPROVED = 2
EXIT_FORMAT = 3

RUN_KEYS = [
    "v", "run_key", "session_id", "batch_id", "batch_size", "started_at", "ended_at",
    "duration_ms", "model", "model_req", "agent_type", "mode", "total_tokens", "tool_calls",
    "profile", "stage", "run_tag", "tag_source", "est_usd", "est_basis", "batch_aiu_delta",
    "aiu_note", "collector", "collected_at",
]
REACTION_KEYS = [
    "v", "reaction_id", "ts", "target_type", "target", "gate", "next", "verify_valid",
    "verify_invalid", "set_profile", "set_stage", "note_code",
]
SKILL_READ_KEYS = ["v", "read_key", "session_id", "ts", "skill", "scope", "kind", "collector"]
SKILL_KINDS = ["read", "suspect_path"]
PROFILES = ["quick", "standard", "deep", "review", "critical", "automation"]
STAGES = ["plan", "design", "implement", "verify", "verify2", "escalate", "other"]
GATES = {"approved": 1.0, "revised": 0.5, "held": 0.0, "na": None}
NEXTS = {"accepted": 1.0, "minor_fix": 0.75, "redo": 0.25, "rejected": 0.0}
STAGE_ROLE = {
    "plan": "plan", "design": "design", "implement": "parent_impl",
    "verify": "verify_format", "verify2": "verify_meaning", "escalate": "escalate",
}
EST_BASIS = "total_tokens×入力単価・キャッシュなし仮定の目安"
AIU_NOTE = "バッチ全体・親の作業を含む・約3分粒度"
COST_CAVEAT = "費用は目安（入出力内訳なし: 出力分は過小、キャッシュ分は過大。モデル間比較用）"
AIU_CAVEAT = "1 AIU=$0.01 は仮定。バッチ全体の値で、親の作業を含み、約3分粒度"


class FormatError(Exception):
    """内部形式が想定と異なる（終了コード3）。"""


def add_common_args(p, routing=True):
    p.add_argument("--data-dir", default=os.path.join(ROOT, "data"))
    if routing:
        p.add_argument("--routing", default=os.path.join(ROOT, "routing.json"))


def now_utc():
    return datetime.now(timezone.utc)


def iso(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_ts(s):
    """ISO8601(UTC) を epoch 秒にする。読めなければ None。"""
    if not isinstance(s, str):
        return None
    t = s.strip()
    if t.endswith("Z"):
        t = t[:-1]
    t = t.split("+")[0]
    for fmt in ("%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(t, fmt).replace(tzinfo=timezone.utc).timestamp()
        except ValueError:
            pass
    return None


def epoch_iso(ep):
    return iso(datetime.fromtimestamp(ep, tz=timezone.utc))


def sha1(s, n):
    return hashlib.sha1(s.encode("utf-8")).hexdigest()[:n]


def under_scout():
    """このスキルが ~/.scout 配下にあるか（区切りを含めて判定し、~/.scout2 などを除く）。"""
    base = os.path.realpath(os.path.expanduser("~/.scout")) + os.sep
    return (ROOT + os.sep).startswith(base)


def default_sessions_dir():
    """セッション記録の既定の場所。環境変数 ORCH_SESSIONS_DIR、COPILOT_HOME、Scout、Copilot の順。"""
    env = os.environ.get("ORCH_SESSIONS_DIR")
    if env:
        return os.path.expanduser(env)
    if under_scout():
        return os.path.expanduser("~/.scout/copilot/session-state")
    home = os.environ.get("COPILOT_HOME")
    if home:
        return os.path.join(os.path.expanduser(home), "session-state")
    return os.path.expanduser("~/.copilot/session-state")


def skill_catalog():
    """利用できるスキルの名前の一覧 (names, source)。Scout のメタデータがあればそれを、なければスキルのフォルダを探す。読めなければ (None, None)。"""
    meta = os.path.expanduser("~/.scout/m-skills/skills-metadata.json")
    if under_scout():
        try:
            with open(meta, "r", encoding="utf-8") as f:
                m = json.load(f)
            lst = m if isinstance(m, list) else (m.get("skills") if isinstance(m, dict) else None)
            if isinstance(lst, list):
                return [x["name"] for x in lst if isinstance(x, dict) and x.get("enabled", True) and isinstance(x.get("name"), str)], "scout"
        except (OSError, ValueError):
            pass
        return None, None
    names = set()
    cands = [os.path.expanduser("~/.copilot/skills"), os.path.expanduser("~/.agents/skills")]
    d = os.path.dirname(ROOT)
    cands.append(d)
    for base in cands:
        try:
            for n in os.listdir(base):
                if os.path.isfile(os.path.join(base, n, "SKILL.md")):
                    names.add(n)
        except OSError:
            continue
    return (sorted(names), "dirs") if names else (None, None)


def paths(args):
    d = os.path.abspath(args.data_dir)
    return {
        "dir": d,
        "runs": os.path.join(d, "runs.jsonl"),
        "skill_reads": os.path.join(d, "skill_reads.jsonl"),
        "reactions": os.path.join(d, "reactions.jsonl"),
        "changelog": os.path.join(d, "changelog.jsonl"),
        "proposals": os.path.join(d, "proposals.jsonl"),
        "state": os.path.join(d, "collect_state.json"),
        "backups": os.path.join(d, "backups"),
        "reports": os.path.join(d, "reports"),
    }


def read_jsonl(path, expect_v=None):
    """(rows, stats)。壊れた行・空行は飛ばして数える。v が想定外なら FormatError。"""
    stats = {"bad": 0, "blank": 0}
    rows = []
    if not os.path.exists(path):
        return rows, stats
    with open(path, "r", encoding="utf-8", errors="replace") as f:
        for line in f:
            if not line.strip():
                stats["blank"] += 1
                continue
            try:
                o = json.loads(line)
            except ValueError:
                stats["bad"] += 1
                continue
            if not isinstance(o, dict):
                stats["bad"] += 1
                continue
            if expect_v is not None and o.get("v") != expect_v:
                raise FormatError("%s: 想定外の形式バージョン v=%r（期待 %r）" % (os.path.basename(path), o.get("v"), expect_v))
            rows.append(o)
    return rows, stats


def atomic_write(path, data):
    if isinstance(data, str):
        data = data.encode("utf-8")
    d = os.path.dirname(path)
    os.makedirs(d, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp_", dir=d)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except Exception:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise


def append_jsonl(path, rows):
    if not rows:
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    text = "".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in rows)
    with open(path, "a", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())


def rewrite_jsonl(path, rows):
    atomic_write(path, "".join(json.dumps(r, ensure_ascii=False, separators=(",", ":")) + "\n" for r in rows))


def load_routing(path):
    try:
        with open(path, "r", encoding="utf-8") as f:
            r = json.load(f)
    except (OSError, ValueError) as e:
        raise FormatError("routing.json を読めません: %s" % e)
    if not isinstance(r, dict) or r.get("version") != 1 or not isinstance(r.get("roles"), dict):
        raise FormatError("routing.json の形式が想定外です（version=1 が必要）")
    return r


def input_price(routing, model):
    try:
        v = routing["prices"]["table"].get(model)
        return float(v[0]) if v else None
    except (KeyError, TypeError, ValueError, IndexError):
        return None


def est_usd(routing, model, tokens):
    p = input_price(routing, model)
    if p is None or not isinstance(tokens, (int, float)):
        return None
    return round(tokens / 1e6 * p, 4)


def median(xs):
    xs = sorted(xs)
    if not xs:
        return None
    n = len(xs)
    return xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2.0


def pctl(xs, p):
    xs = sorted(xs)
    if not xs:
        return None
    k = int(-(-p * len(xs) // 100))  # nearest rank
    return xs[max(0, min(len(xs) - 1, k - 1))]


def effective_runs(runs, reactions):
    """反応を重ねた run のリスト。同一対象・同一フィールドは ts 最新。対象間は run_key > batch > run_tag。"""
    spec = {"run_key": 3, "batch": 2, "run_tag": 1}
    by_target = {}
    for r in reactions:
        by_target.setdefault((r.get("target_type"), r.get("target")), []).append(r)
    fields = ["gate", "next", "verify_valid", "verify_invalid", "set_profile", "set_stage", "note_code"]
    latest = {}
    for key, rs in by_target.items():
        cur = {}
        for r in sorted(rs, key=lambda x: x.get("ts") or ""):
            for f in fields:
                if r.get(f) is not None:
                    cur[f] = r[f]
        latest[key] = cur
    out = []
    for run in runs:
        e = dict(run)
        e["eff_profile"] = run.get("profile") or "untagged"
        e["eff_stage"] = run.get("stage") or "unknown"
        cands = [
            (3, ("run_key", run.get("run_key"))),
            (2, ("batch", run.get("batch_id"))),
            (1, ("run_tag", run.get("run_tag"))),
        ]
        merged = {}
        srcs = []
        vsrcs = []
        for pri, k in sorted(cands):
            if k in latest:
                merged.update(latest[k])
                srcs.append(k)
                if latest[k].get("verify_valid") is not None or latest[k].get("verify_invalid") is not None:
                    vsrcs.append(k)
        if merged.get("set_profile"):
            e["eff_profile"] = merged["set_profile"]
        if merged.get("set_stage"):
            e["eff_stage"] = merged["set_stage"]
        e["gate"] = merged.get("gate")
        e["next"] = merged.get("next")
        parts = []
        if e["gate"] in GATES and GATES[e["gate"]] is not None:
            parts.append(GATES[e["gate"]])
        if e["next"] in NEXTS:
            parts.append(NEXTS[e["next"]])
        e["score"] = sum(parts) / len(parts) if parts else None
        e["verify_valid"] = merged.get("verify_valid")
        e["verify_invalid"] = merged.get("verify_invalid")
        e["verify_srcs"] = vsrcs[-1:]  # 優先度の最も高い（最後に上書きした）ソースだけ。同じ有効・無効を二重に数えない
        e["has_reaction"] = bool(merged)
        out.append(e)
    return out


def group_stats(rs):
    """run 群の集計。検証の有効・無効は反応の対象ごとに1回だけ数え、検証工程の run にだけ付ける。"""
    durs = [r["duration_ms"] for r in rs if isinstance(r.get("duration_ms"), (int, float))]
    toks = [r["total_tokens"] for r in rs if isinstance(r.get("total_tokens"), (int, float))]
    ests = [r["est_usd"] for r in rs if isinstance(r.get("est_usd"), (int, float))]
    scores = [r["score"] for r in rs if r.get("score") is not None]
    valid = invalid = 0
    seen = set()
    for r in rs:
        if r.get("eff_stage") not in ("verify", "verify2") or not r.get("verify_srcs"):
            continue
        key = tuple(r["verify_srcs"])
        if key in seen:
            continue
        seen.add(key)
        valid += r.get("verify_valid") or 0
        invalid += r.get("verify_invalid") or 0
    days = set((r.get("ended_at") or "")[:10] for r in rs if r.get("ended_at"))
    return {
        "n": len(rs),
        "days": len(days),
        "median_ms": median(durs),
        "p90_ms": pctl(durs, 90),
        "median_tokens": median(toks),
        "median_est": median(ests),
        "sum_est": round(sum(ests), 4) if ests else None,
        "score": (sum(scores) / len(scores)) if scores else None,
        "n_score": len(scores),
        "n_unreacted": len(rs) - sum(1 for r in rs if r.get("has_reaction")),
        "valid": valid,
        "invalid": invalid,
        "valid_rate": (valid / float(valid + invalid)) if (valid + invalid) else None,
    }


def parse_since(days):
    return now_utc().timestamp() - days * 86400


def err(msg):
    sys.stderr.write(msg + "\n")
