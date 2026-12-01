#!/usr/bin/env python3
"""A股情报雷达 V3.0 免费版 deterministic core.

No network collection, no scheduler, no push. Renders a watchlist-first brief:
three-line delta, at most three names to open, one row per name, credibility,
and follow-ups answered only from the local dossier.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import re
import sqlite3
import sys
import unicodedata
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlparse

VALID_MARKETS = {"SSE", "SZSE", "BSE", "HKEX", "US"}
VALID_TYPES = {"holding", "watchlist"}
FREE_CAP = 30
MOVE_ABS = 5.0
TITLES = {"pre_market": "盘前", "midday": "午间", "closing": "收盘"}
SLOTS = {"pre_market": "盘前 08:50", "midday": "午间 11:45", "closing": "收盘 17:40"}
DISCLAIMER = "本报告只整理公开信息和已发生数据，不构成证券投资建议，不预测未来涨跌。"
FALLBACK = "这句话对不上档案里的短问。可以问：和上一份比多了什么、来源在哪、最近三次有什么。档案里没有的，不会补。"
EMPTY_MUST = "今天没有需要点开的变化。"
MUST_STATUSES = {"新增公告", "本次公告", "财报已出", "今日异动", "隔夜变动", "有龙虎榜", "风险在档", "关联披露"}
MARK_STATUSES = {"新增公告", "本次公告", "今日异动", "隔夜变动", "有龙虎榜"}
FORBIDDEN = re.compile(
    r"买入|卖出|加仓|减仓|目标价|止损|止盈|看多|看空|必涨|必跌|涨停概率|胜率|建议关注|明日策略|次日指引|仓位建议"
)
BASE_SCORE = {
    "新增公告": 100,
    "本次公告": 88,
    "财报已出": 70,
    "今日异动": 52,
    "隔夜变动": 50,
    "有龙虎榜": 44,
    "风险在档": 42,
    "关联披露": 36,
}


def valid_url(v):
    try:
        p = urlparse(str(v or ""))
        return p.scheme in ("http", "https") and bool(p.netloc)
    except Exception:
        return False


def safe(v):
    return "未取得" if v is None or v == "" else str(v)


def clip(v, n=24):
    s = safe(v).replace("\n", " ")
    return s if len(s) <= n else s[: n - 1] + "…"


def assert_clean(text):
    for line in str(text).splitlines():
        if FORBIDDEN.search(line):
            raise ValueError("输出包含禁止的投资建议/预测用语：" + line)


def _norm_text(v):
    v = unicodedata.normalize("NFKC", str(v or "")).lower()
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", v)


def _sha(*parts):
    raw = "|".join(str(p) for p in parts)
    return hashlib.sha256(raw.encode()).hexdigest()[:20]


def notice_key(code, url):
    return _sha(code, "notice", url)


def risk_key(code, fact):
    return _sha(code, "risk", fact)


def fin_key(code, url):
    return _sha(code, "fin", url)


def lhb_key(code, url):
    return _sha(code, "lhb", url)


def rel_key(code, rid):
    return _sha(code, "rel", rid)


def parse_pct(v):
    if isinstance(v, bool) or v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return float(v)
    m = re.search(r"-?\d+(?:\.\d+)?", str(v).replace("％", "%").replace(",", ""))
    return float(m.group()) if m else None


def fmt_pct(q):
    v = (q or {}).get("change_pct")
    if v is None or v == "":
        return "未取得"
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        sign = "+" if v > 0 else ""
        return f"{sign}{v:g}%"
    return str(v)


def fact_ok(x, rdate=None, urlkey="source_url"):
    if not isinstance(x, dict) or x.get("verified") is not True or not valid_url(x.get(urlkey) or x.get("url")):
        return False
    stamp = x.get("as_of") or x.get("published_at") or x.get("date")
    if not stamp:
        return False
    if rdate and str(stamp)[:10] != rdate and x.get("allow_prior_date") is not True:
        return False
    return True


def _ordered(stocks):
    return sorted(stocks or [], key=lambda x: 0 if x.get("type") == "holding" else 1)


def validate_watchlist(path):
    p = Path(path)
    if not p.exists():
        return [f"名单文件不存在：{p}"]
    errors = []
    seen = set()
    with p.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        required = {"code", "name", "market", "type", "quantity", "note"}
        if not reader.fieldnames or not required.issubset(set(reader.fieldnames)):
            return ["CSV必须包含字段：" + ",".join(sorted(required))]
        rows = list(reader)
    if len(rows) > FREE_CAP:
        errors.append(f"免费版只支持1份名单、最多{FREE_CAP}只，当前{len(rows)}只")
    if "list_id" in (reader.fieldnames or []):
        ids = {(r.get("list_id") or "").strip() for r in rows}
        ids.discard("")
        if len(ids) > 1:
            errors.append("免费版只支持1份名单")
    for i, row in enumerate(rows, 2):
        code = (row.get("code") or "").strip()
        name = (row.get("name") or "").strip()
        market = (row.get("market") or "").strip().upper()
        typ = (row.get("type") or "").strip().lower()
        if not code:
            errors.append(f"第{i}行：证券代码为空")
        if not name:
            errors.append(f"第{i}行：证券名称为空")
        if market not in VALID_MARKETS:
            errors.append(f"第{i}行：market须为{','.join(sorted(VALID_MARKETS))}")
        if typ not in VALID_TYPES:
            errors.append(f"第{i}行：type须为holding或watchlist")
        key = (market, code)
        if code and key in seen:
            errors.append(f"第{i}行：重复证券 {market}:{code}")
        seen.add(key)
        q = (row.get("quantity") or "").strip()
        if q:
            try:
                if float(q) < 0:
                    errors.append(f"第{i}行：quantity不能为负数")
            except ValueError:
                errors.append(f"第{i}行：quantity必须为数字或留空")
    return errors


def is_move(q, rdate, report_type, market):
    if report_type == "pre_market" and market not in ("HKEX", "US"):
        return False
    if not fact_ok(q, rdate):
        return False
    blob = str((q or {}).get("change_pct") or "") + str((q or {}).get("note") or "")
    if "涨停" in blob or "跌停" in blob:
        return True
    pct = parse_pct((q or {}).get("change_pct"))
    return pct is not None and abs(pct) >= MOVE_ABS


def _event_db(db_path):
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(db_path)
    con.execute(
        """CREATE TABLE IF NOT EXISTS events (
      event_id TEXT PRIMARY KEY, code TEXT, name TEXT, event_type TEXT, subject TEXT,
      status TEXT, first_seen TEXT, last_seen TEXT, last_update TEXT,
      latest_title TEXT, latest_url TEXT, history_json TEXT NOT NULL DEFAULT '[]')"""
    )
    con.execute(
        """CREATE TABLE IF NOT EXISTS reports (
      report_id INTEGER PRIMARY KEY AUTOINCREMENT, report_date TEXT, report_type TEXT,
      created_at TEXT, content_hash TEXT, snapshot_json TEXT)"""
    )
    con.commit()
    return con


def event_identity(e):
    """Stable identity across changing URLs/titles; explicit event_id wins."""
    if e.get("event_id"):
        return str(e["event_id"])
    code = str(e.get("code") or e.get("stock_code") or "")
    etype = _norm_text(e.get("event_type") or e.get("category") or "")
    subject = _norm_text(e.get("subject") or e.get("event_title") or e.get("title") or "")
    if code and (etype or subject):
        return _sha(code, etype, subject[:48])
    return _sha(e.get("url") or "")


def track_events(events, db_path, observed_at=None):
    """Upsert verified official event disclosures into a persistent timeline."""
    observed_at = observed_at or datetime.now().astimezone().isoformat(timespec="seconds")
    con = _event_db(db_path)
    updates = []
    for e in events:
        if not isinstance(e, dict) or e.get("verified") is not True or not valid_url(e.get("url")):
            continue
        eid = event_identity(e)
        code = str(e.get("code") or e.get("stock_code") or "")
        name = str(e.get("name") or e.get("stock_name") or "")
        etype = str(e.get("event_type") or e.get("category") or "未分类")
        subject = str(e.get("subject") or e.get("event_title") or e.get("title") or "事项未命名")
        status = str(e.get("status") or "进行中")
        row = con.execute("SELECT history_json,first_seen FROM events WHERE event_id=?", (eid,)).fetchone()
        history = json.loads(row[0]) if row else []
        doc = {
            "title": str(e.get("title") or subject),
            "url": e["url"],
            "published_at": str(e.get("published_at") or e.get("as_of") or ""),
            "summary": str(e.get("summary") or ""),
            "status": status,
            "observed_at": observed_at,
        }
        if not any(x.get("url") == doc["url"] for x in history):
            history.append(doc)
        if row:
            con.execute(
                """UPDATE events SET code=?,name=?,event_type=?,subject=?,status=?,last_seen=?,last_update=?,latest_title=?,latest_url=?,history_json=? WHERE event_id=?""",
                (
                    code,
                    name,
                    etype,
                    subject,
                    status,
                    observed_at,
                    doc["published_at"] or observed_at,
                    doc["title"],
                    doc["url"],
                    json.dumps(history, ensure_ascii=False),
                    eid,
                ),
            )
            change = "进展更新" if len(history) > 1 else "状态刷新"
        else:
            con.execute(
                """INSERT INTO events(event_id,code,name,event_type,subject,status,first_seen,last_seen,last_update,latest_title,latest_url,history_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    eid,
                    code,
                    name,
                    etype,
                    subject,
                    status,
                    observed_at,
                    observed_at,
                    doc["published_at"] or observed_at,
                    doc["title"],
                    doc["url"],
                    json.dumps(history, ensure_ascii=False),
                ),
            )
            change = "首次发现"
        updates.append(
            {
                "event_id": eid,
                "code": code,
                "name": name,
                "event_type": etype,
                "subject": subject,
                "status": status,
                "change": change,
                "history_count": len(history),
                "url": doc["url"],
            }
        )
    con.commit()
    con.close()
    return updates


def event_timeline(db_path, code=None, limit=100):
    con = _event_db(db_path)
    if code:
        rows = con.execute(
            "SELECT event_id,code,name,event_type,subject,status,first_seen,last_seen,history_json FROM events WHERE code=? ORDER BY last_seen DESC LIMIT ?",
            (str(code), limit),
        ).fetchall()
    else:
        rows = con.execute(
            "SELECT event_id,code,name,event_type,subject,status,first_seen,last_seen,history_json FROM events ORDER BY last_seen DESC LIMIT ?",
            (limit,),
        ).fetchall()
    con.close()
    keys = ["event_id", "code", "name", "event_type", "subject", "status", "first_seen", "last_seen", "history"]
    return [dict(zip(keys, (*r[:8], json.loads(r[8])))) for r in rows]


def recent_three(stock, db_path, limit=3):
    items = []
    code = str(stock.get("code") or "")
    if db_path and Path(db_path).exists():
        try:
            for ev in event_timeline(db_path, code, limit=20):
                for h in ev.get("history") or []:
                    items.append(
                        {
                            "when": h.get("published_at") or h.get("observed_at") or "",
                            "title": h.get("title") or ev.get("subject") or "事项",
                            "url": h.get("url") if valid_url(h.get("url")) else "",
                        }
                    )
        except sqlite3.Error:
            items = []
    for a in stock.get("announcements") or []:
        if fact_ok(a, None, "url") and not any(x.get("url") == a.get("url") for x in items):
            items.append({"when": str(a.get("published_at") or ""), "title": a.get("title") or "公告", "url": a.get("url")})
    items.sort(key=lambda x: str(x.get("when") or ""), reverse=True)
    out, seen = [], set()
    for x in items:
        u = x.get("url") or x.get("title")
        if u in seen:
            continue
        seen.add(u)
        out.append({"when": safe(x.get("when")) if x.get("when") else "时间未取得", "title": safe(x.get("title")), "url": x.get("url") or ""})
        if len(out) >= limit:
            break
    return out


def analyze_relations(records, watchlist_codes):
    """Only report explicitly sourced company relations; never infer links."""
    watch = set(str(x) for x in watchlist_codes)
    out = []
    for item in records if isinstance(records, list) else []:
        if not isinstance(item, dict) or item.get("verified") is not True or not valid_url(item.get("url")):
            continue
        codes = [str(x) for x in item.get("related_codes", []) if str(x)]
        matched = sorted(watch.intersection(codes))
        if not matched:
            continue
        out.append(
            {
                "relation_id": str(
                    item.get("relation_id")
                    or _sha(item.get("source_code", ""), item.get("relation_type", ""), item.get("subject", ""))
                ),
                "source_name": str(item.get("source_name") or "主体未取得"),
                "source_code": str(item.get("source_code") or ""),
                "relation_type": str(item.get("relation_type") or "公开关联"),
                "subject": str(item.get("subject") or "关联事项未命名"),
                "matched_watchlist_codes": matched,
                "description": str(item.get("description") or ""),
                "as_of": str(item.get("as_of") or item.get("published_at") or ""),
                "url": item["url"],
                "relationship_basis": str(item.get("relationship_basis") or "来源明确披露"),
            }
        )
    return out


def check_consistency(records):
    """Group sourced values by fact_key and flag conflicting normalized values."""
    groups = {}
    for x in records if isinstance(records, list) else []:
        if not isinstance(x, dict) or not x.get("fact_key") or not valid_url(x.get("url")) or x.get("verified") is not True:
            continue
        groups.setdefault(str(x["fact_key"]), []).append(
            {
                "source": str(x.get("source") or "来源未命名"),
                "value": str(x.get("value") if x.get("value") is not None else "未取得"),
                "url": x["url"],
                "as_of": str(x.get("as_of") or ""),
                "unit": str(x.get("unit") or ""),
                "code": str(x.get("code") or ""),
            }
        )
    results = []
    for key, items in groups.items():
        vals = {_norm_text(i["value"] + "|" + i["unit"]) for i in items}
        status = "仅单一来源，无法交叉核验" if len(items) == 1 else ("来源一致" if len(vals) == 1 else "来源冲突待核实")
        results.append({"fact_key": key, "status": status, "source_count": len(items), "values": items})
    return results


def snapshot_items(data):
    current = []
    rels = analyze_relations(data.get("relation_records") or [], [s.get("code") for s in data.get("stocks") or []])
    rel_by = {}
    for r in rels:
        for c in r["matched_watchlist_codes"]:
            rel_by.setdefault(c, []).append(r)
    for s in data.get("stocks") or []:
        code = str(s.get("code") or "")
        name = s.get("name")
        for a in s.get("announcements") or []:
            if a.get("verified") is True and valid_url(a.get("url")):
                current.append(
                    {
                        "key": notice_key(code, a.get("url")),
                        "code": code,
                        "name": name,
                        "title": a.get("title"),
                        "url": a.get("url"),
                        "kind": "公告",
                    }
                )
        for r in s.get("risk_facts") or []:
            if isinstance(r, dict) and r.get("verified") is True and r.get("active") is True and valid_url(r.get("source_url")):
                current.append(
                    {
                        "key": risk_key(code, r.get("fact")),
                        "code": code,
                        "name": name,
                        "title": r.get("fact"),
                        "url": r.get("source_url"),
                        "kind": "风险状态",
                    }
                )
        for f in s.get("financials") or []:
            if f.get("verified") is True and valid_url(f.get("source_url")):
                current.append(
                    {
                        "key": fin_key(code, f.get("source_url")),
                        "code": code,
                        "name": name,
                        "title": f.get("period") or "财报",
                        "url": f.get("source_url"),
                        "kind": "财报",
                    }
                )
        for d in s.get("dragon_tiger") or []:
            if d.get("verified") is True and valid_url(d.get("source_url")):
                current.append(
                    {
                        "key": lhb_key(code, d.get("source_url")),
                        "code": code,
                        "name": name,
                        "title": d.get("reason") or "龙虎榜",
                        "url": d.get("source_url"),
                        "kind": "龙虎榜",
                    }
                )
        for rel in rel_by.get(code, []):
            current.append(
                {
                    "key": rel_key(code, rel["relation_id"]),
                    "code": code,
                    "name": name,
                    "title": rel.get("subject"),
                    "url": rel.get("url"),
                    "kind": "关联",
                }
            )
    return current


def report_diff(data, db_path, save=True):
    """Compare current fact snapshot with last successful report of same type."""
    con = _event_db(db_path)
    typ = data.get("report_type")
    rdate = data.get("report_date")
    current = snapshot_items(data)
    row = con.execute(
        "SELECT snapshot_json FROM reports WHERE report_type=? ORDER BY report_id DESC LIMIT 1", (typ,)
    ).fetchone()
    previous = json.loads(row[0]) if row else []
    old = {x["key"] for x in previous}
    new = {x["key"] for x in current}
    result = {
        "new": [x for x in current if x["key"] not in old],
        "unchanged": [x for x in current if x["key"] in old],
        "not_in_current": [x for x in previous if x["key"] not in new],
        "comparable": bool(row),
    }
    if save:
        con.execute(
            "INSERT INTO reports(report_date,report_type,created_at,content_hash,snapshot_json) VALUES(?,?,?,?,?)",
            (
                rdate,
                typ,
                datetime.now().astimezone().isoformat(timespec="seconds"),
                hashlib.sha256(json.dumps(current, ensure_ascii=False, sort_keys=True).encode()).hexdigest(),
                json.dumps(current, ensure_ascii=False),
            ),
        )
    con.commit()
    con.close()
    return result


def save_report_snapshot(data, db_path):
    """Persist a snapshot only after the report has rendered successfully."""
    current = snapshot_items(data)
    con = _event_db(db_path)
    con.execute(
        "INSERT INTO reports(report_date,report_type,created_at,content_hash,snapshot_json) VALUES(?,?,?,?,?)",
        (
            data.get("report_date"),
            data.get("report_type"),
            datetime.now().astimezone().isoformat(timespec="seconds"),
            hashlib.sha256(json.dumps(current, ensure_ascii=False, sort_keys=True).encode()).hexdigest(),
            json.dumps(current, ensure_ascii=False),
        ),
    )
    con.commit()
    con.close()


def data_quality(data):
    stocks = data.get("stocks") or []
    total = len(stocks)
    quotes = 0
    announcements = 0
    missing = []
    verified_ann = 0
    risk = 0
    for s in stocks:
        q = s.get("quote") or {}
        if fact_ok(q, data.get("report_date")):
            quotes += 1
        else:
            missing.append("有证券行情未取得或未核验，详见对应证券条目")
        for a in s.get("announcements") or []:
            announcements += 1
            if a.get("verified") is True and valid_url(a.get("url")):
                verified_ann += 1
        for r in s.get("risk_facts") or []:
            if r.get("verified") is True and r.get("active") is True and valid_url(r.get("source_url")):
                risk += 1
    return {
        "stock_total": total,
        "quote_verified": quotes,
        "quote_missing": max(0, total - quotes),
        "announcement_total": announcements,
        "announcement_verified": verified_ann,
        "active_risk_facts": risk,
        "missing": missing,
    }


def _split(items, keyfn, comparable, new_keys, same_keys):
    fresh, kept = [], []
    for it in items:
        k = keyfn(it)
        if comparable and k in same_keys:
            kept.append(it)
        else:
            fresh.append(it)
    return fresh, kept


def _name_list(items, n=2):
    names = []
    for x in items:
        label = str(x.get("name") or x.get("code") or "未命名")
        if label not in names:
            names.append(label)
    show = names[:n]
    s = "、".join(show)
    if len(names) > n:
        s += f"等{len(names)}只"
    return s


def delta_from(diff):
    if not diff or not diff.get("comparable"):
        return [
            {"label": "新增", "text": "还没有上一份同类型报告，这次只建立基线。"},
            {"label": "持续", "text": "下一份才会标出仍在出现的事项。"},
            {"label": "这次没再出现", "text": "0。未再出现不等于事项结束。"},
        ]

    def text(items, tail=""):
        n = len(items)
        if n == 0:
            body = "0。"
        elif n == 1:
            x = items[0]
            body = f"1。{x.get('name') or x.get('code')}，{x.get('kind')}「{clip(x.get('title'))}」。"
        else:
            body = f"{n}。{_name_list(items)}。"
        return body + tail

    return [
        {"label": "新增", "text": text(diff.get("new") or [])},
        {"label": "持续", "text": text(diff.get("unchanged") or [])},
        {"label": "这次没再出现", "text": text(diff.get("not_in_current") or [], "未再出现不等于事项结束。")},
    ]


def credibility(data, checks):
    collected = 0
    verified = 0
    labels = []

    def slot(ok, label):
        nonlocal collected, verified
        collected += 1
        if ok:
            verified += 1
        else:
            labels.append(label + "未取得")

    typ = data.get("report_type")
    rdate = data.get("report_date")
    for s in _ordered(data.get("stocks") or []):
        name = s.get("name") or s.get("code") or "证券"
        if typ != "pre_market" or s.get("market") in ("HKEX", "US"):
            slot(fact_ok(s.get("quote") or {}, rdate), f"{name}行情")
        for a in s.get("announcements") or []:
            slot(fact_ok(a, None, "url"), f"{name}公告")
        if typ == "closing":
            for f in s.get("financials") or []:
                slot(fact_ok(f, rdate), f"{name}财务")
            for d in s.get("dragon_tiger") or []:
                slot(fact_ok(d, rdate), f"{name}龙虎榜")
        for r in s.get("risk_facts") or []:
            ok = isinstance(r, dict) and r.get("verified") is True and r.get("active") is True and valid_url(r.get("source_url"))
            slot(ok, f"{name}风险状态")
    for c in data.get("calendar") or []:
        slot(fact_ok(c, None), "日历")
    if typ != "pre_market":
        m = data.get("market") or {}
        for x in m.get("indices") or []:
            slot(fact_ok(x, rdate), f"指数{x.get('name') or ''}")
        for k, label in (
            ("advancers", "上涨家数"),
            ("decliners", "下跌家数"),
            ("limit_up", "涨停家数"),
            ("limit_down", "跌停家数"),
            ("turnover", "成交额"),
        ):
            if k in m:
                slot(fact_ok(m.get(k), rdate), label)
    for rel in data.get("relation_records") or []:
        ok = isinstance(rel, dict) and rel.get("verified") is True and valid_url(rel.get("url"))
        slot(ok, "关联记录")
    for rec in data.get("consistency_records") or []:
        ok = isinstance(rec, dict) and rec.get("verified") is True and valid_url(rec.get("url")) and rec.get("fact_key")
        slot(ok, "交叉核查")
    for item in data.get("missing_items") or []:
        labels.append(str(item))
    conflicts = sum(1 for c in checks if c.get("status") == "来源冲突待核实")
    return {
        "collected": collected,
        "verified": verified,
        "missing": len(labels),
        "conflicts": conflicts,
        "missing_labels": labels[:12],
    }


def _ann_sentence(a):
    return f"{safe(a.get('title'))}（{safe(a.get('published_at'))}）"


def _fin_sentence(f):
    return f"{safe(f.get('period'))}：营业收入 {safe(f.get('revenue'))}，归母净利润 {safe(f.get('net_profit'))}"


def classify_stock(stock, data, diff, rels, gone):
    typ = data.get("report_type")
    rdate = data.get("report_date")
    comparable = bool(diff and diff.get("comparable"))
    new_keys = {x["key"] for x in (diff or {}).get("new") or []}
    same_keys = {x["key"] for x in (diff or {}).get("unchanged") or []}
    code = str(stock.get("code") or "")
    q = stock.get("quote") or {}
    anns = [a for a in stock.get("announcements") or [] if fact_ok(a, None, "url")]
    fins = [f for f in stock.get("financials") or [] if fact_ok(f, rdate)]
    lhbs = [d for d in stock.get("dragon_tiger") or [] if fact_ok(d, rdate)]
    risks = [
        r
        for r in stock.get("risk_facts") or []
        if isinstance(r, dict) and r.get("active") is True and r.get("verified") is True and valid_url(r.get("source_url"))
    ]
    fresh_ann, kept_ann = _split(anns, lambda a: notice_key(code, a.get("url")), comparable, new_keys, same_keys)
    fresh_fin, kept_fin = _split(fins, lambda f: fin_key(code, f.get("source_url")), comparable, new_keys, same_keys)
    fresh_lhb, kept_lhb = _split(lhbs, lambda d: lhb_key(code, d.get("source_url")), comparable, new_keys, same_keys)
    fresh_risk, kept_risk = _split(risks, lambda r: risk_key(code, r.get("fact")), comparable, new_keys, same_keys)
    fresh_rel, kept_rel = _split(rels, lambda r: rel_key(code, r["relation_id"]), comparable, new_keys, same_keys)
    move = is_move(q, rdate, typ, stock.get("market"))
    holding = stock.get("type") == "holding"

    if comparable and fresh_ann:
        status, sentence = "新增公告", _ann_sentence(fresh_ann[0])
    elif (not comparable) and fresh_ann:
        status, sentence = "本次公告", _ann_sentence(fresh_ann[0]) + "。先记入基线，不当成新增。"
    elif fresh_fin:
        status, sentence = "财报已出", _fin_sentence(fresh_fin[0])
    elif move and typ != "pre_market":
        status, sentence = "今日异动", f"涨跌幅 {fmt_pct(q)}，收盘 {safe(q.get('close'))}。"
    elif move and typ == "pre_market" and stock.get("market") in ("HKEX", "US"):
        status, sentence = "隔夜变动", f"隔夜涨跌幅 {fmt_pct(q)}。"
    elif fresh_lhb:
        status, sentence = "有龙虎榜", f"龙虎榜：{safe(fresh_lhb[0].get('reason'))}。"
    elif fresh_risk:
        status, sentence = "风险在档", f"{safe(fresh_risk[0].get('fact'))}。"
    elif fresh_rel:
        r = fresh_rel[0]
        status, sentence = "关联披露", f"{r['source_name']}{r['relation_type']}：{safe(r.get('description') or r.get('subject'))}"
    elif kept_ann or kept_fin or kept_lhb or kept_risk or kept_rel:
        status = "持续事项"
        if kept_ann:
            sentence = f"仍在档案里：{clip(kept_ann[0].get('title'), 36)}"
        elif kept_risk:
            sentence = f"仍有效：{clip(kept_risk[0].get('fact'), 36)}"
        elif kept_fin:
            sentence = f"财报仍是上一份那一版：{safe(kept_fin[0].get('period'))}"
        elif kept_lhb:
            sentence = f"龙虎榜仍是上一份那一版：{clip(kept_lhb[0].get('reason'), 28)}"
        else:
            sentence = f"关联仍在档案：{clip(kept_rel[0].get('subject'), 28)}"
    else:
        status = "无变化"
        if gone:
            sentence = f"没有新事实。上一份的「{clip(gone[0].get('title'), 28)}」这次没再出现，不等于结束。"
        elif comparable:
            sentence = "相对上一份同类型报告，没有新的已核验事实。"
        else:
            sentence = "这次没有已核验的新事实。"

    facts = []
    for a in anns:
        facts.append(
            {
                "kind": "公告",
                "text": f"{safe(a.get('title'))}｜{safe(a.get('published_at'))}｜{safe(a.get('summary'))}",
                "url": a.get("url") or "",
            }
        )
    for f in fins:
        facts.append({"kind": "财报", "text": _fin_sentence(f), "url": f.get("source_url") or ""})
    if fact_ok(q, rdate):
        facts.append(
            {
                "kind": "行情",
                "text": f"涨跌幅 {fmt_pct(q)}，收盘 {safe(q.get('close'))}，截至 {safe(q.get('as_of'))}",
                "url": q.get("source_url") or "",
            }
        )
    for r in risks:
        facts.append({"kind": "风险", "text": safe(r.get("fact")), "url": r.get("source_url") or ""})
    for d in lhbs:
        facts.append({"kind": "龙虎榜", "text": f"上榜原因：{safe(d.get('reason'))}", "url": d.get("source_url") or ""})
    for rel in rels:
        facts.append(
            {
                "kind": "关联",
                "text": f"{rel['source_name']}{rel['relation_type']}：{safe(rel.get('description') or rel.get('subject'))}",
                "url": rel.get("url") or "",
            }
        )
    for g in gone:
        facts.append({"kind": "这次没再出现", "text": f"{safe(g.get('title'))}。不等于结束。", "url": g.get("url") or ""})

    score = BASE_SCORE.get(status, 0) + (12 if holding and status in MUST_STATUSES else 0)
    meta = ""
    if fact_ok(q, rdate) and status not in ("今日异动", "隔夜变动"):
        meta = f"涨跌幅 {fmt_pct(q)}"
    return {
        "code": code,
        "name": stock.get("name") or "名称未取得",
        "market": stock.get("market") or "",
        "holding": holding,
        "status": status,
        "tone": "mark" if status in MARK_STATUSES else ("quiet" if status in ("无变化", "持续事项") else "plain"),
        "sentence": sentence,
        "meta": meta,
        "facts": facts,
        "score": score,
        "_gone": gone,
        "_fresh_ann": fresh_ann,
    }


def route_question(question):
    q = question or ""
    rules = (
        ("大事", "big"),
        ("重要吗", "big"),
        ("重不重要", "big"),
        ("要不要", "big"),
        ("买入", "big"),
        ("卖出", "big"),
        ("冲突", "conflict"),
        ("对不上", "conflict"),
        ("哪个数", "conflict"),
        ("来源", "src"),
        ("链接", "src"),
        ("出处", "src"),
        ("原文", "src"),
        ("最近", "recent"),
        ("三次", "recent"),
        ("以前", "recent"),
        ("历史", "recent"),
        ("比", "diff"),
        ("多了", "diff"),
        ("变化", "diff"),
        ("新增", "diff"),
        ("没再出现", "diff"),
    )
    for needle, idx in rules:
        if needle in q:
            return idx
    return None


def _asks(row, diff, recent, conflicts):
    code = row["code"]
    comparable = bool(diff and diff.get("comparable"))
    new = [x for x in (diff or {}).get("new") or [] if str(x.get("code")) == code]
    same = [x for x in (diff or {}).get("unchanged") or [] if str(x.get("code")) == code]
    gone = [x for x in (diff or {}).get("not_in_current") or [] if str(x.get("code")) == code]
    if not comparable:
        diff_a = "还没有上一份同类型报告，不能比较多了什么。这次见到的已核验事实只记入基线。"
    elif not new and not gone:
        diff_a = "相对上一份，没有新增，也没有消失的已核验事实。" + (f"仍在的有{len(same)}条。" if same else "")
    else:
        bits = []
        if new:
            bits.append("新增：" + "；".join(clip(x.get("title"), 40) for x in new[:3]))
        if gone:
            bits.append("这次没再出现：" + "；".join(clip(x.get("title"), 40) for x in gone[:3]) + "。不等于结束。")
        if same:
            bits.append(f"仍在出现{len(same)}条。")
        diff_a = "。".join(bits)
    urls = [f for f in row["facts"] if valid_url(f.get("url"))]
    if urls:
        src_a = "；".join(f"{f['kind']} {f['url']}" for f in urls[:4])
        if len(urls) > 4:
            src_a += f"。另有{len(urls) - 4}条来源在事实列表里。"
    else:
        src_a = "档案里这条没有可核验来源，不能补一个。"
    if recent:
        recent_a = "；".join(f"{x.get('when')} {x.get('title')}" for x in recent)
    else:
        recent_a = "档案里还没有这只更早的记录。"
    asks = [
        {"id": "diff", "q": "和上一份比，多了什么？", "a": diff_a},
        {"id": "src", "q": "来源在哪？", "a": src_a},
        {"id": "recent", "q": "最近三次档案里有什么？", "a": recent_a},
        {"id": "big", "q": "这算大事吗？", "a": f"不能判断算不算大事，也不做买卖判断。档案里的状态只是「{row['status']}」。"},
    ]
    if conflicts:
        c = conflicts[0]
        vals = "；".join(f"{v['source']} {v['value']}{v['unit']}" for v in c["values"][:4])
        asks.append({"id": "conflict", "q": "哪个数对不上？", "a": f"{c['fact_key']}：{c['status']}。{vals}。不把任何一个当成唯一答案。"})
    return asks


def _market_lines(data):
    typ = data.get("report_type")
    rdate = data.get("report_date")
    if typ == "pre_market":
        return []
    m = data.get("market") or {}
    if not m:
        return ["市场统计未取得"]
    lines = []
    indices = m.get("indices") or []
    if not indices:
        lines.append("指数未取得")
    for x in indices:
        if fact_ok(x, rdate):
            lines.append(f"{safe(x.get('name'))} {safe(x.get('change_pct'))}")
        else:
            lines.append(f"{safe(x.get('name') or '指数')} 未取得")
    parts = []
    for k, label in (
        ("advancers", "上涨"),
        ("decliners", "下跌"),
        ("limit_up", "涨停"),
        ("limit_down", "跌停"),
        ("turnover", "成交额"),
    ):
        if k not in m:
            continue
        x = m.get(k) or {}
        parts.append(f"{label} {safe(x.get('value'))}" if fact_ok(x, rdate) else f"{label} 未取得")
    if parts:
        lines.append("，".join(parts))
    return lines


def _calendar(data):
    out = []
    for x in data.get("calendar") or []:
        if not fact_ok(x, None):
            continue
        out.append(
            {
                "date": safe(x.get("date")),
                "name": safe(x.get("name")),
                "description": safe(x.get("description")),
                "url": x.get("source_url") or "",
            }
        )
    return out[:5]


def build_brief(data, diff=None, db_path=None):
    typ = data.get("report_type")
    if typ not in TITLES:
        raise ValueError("report_type须为pre_market/midday/closing")
    rdate = data.get("report_date")
    try:
        date.fromisoformat(rdate)
    except Exception as exc:
        raise ValueError("report_date须为YYYY-MM-DD") from exc
    if data.get("market_open_day") is not True:
        state = "休市日" if data.get("market_open_day") is False else "市场状态未核实"
        return {
            "version": "3.0.0",
            "closed": True,
            "state": state,
            "title": f"我的名单 · {TITLES[typ]}",
            "report_type": typ,
            "report_date": rdate,
            "slot_label": SLOTS[typ],
            "disclaimer": DISCLAIMER,
            "banner": data.get("banner") or "",
        }
    stocks = data.get("stocks") or []
    if len(stocks) > FREE_CAP:
        raise ValueError(f"免费版只支持1份名单、最多{FREE_CAP}只，当前{len(stocks)}只")
    checks = check_consistency(data.get("consistency_records") or [])
    rels = analyze_relations(data.get("relation_records") or [], [s.get("code") for s in stocks])
    rel_by = {}
    for r in rels:
        for c in r["matched_watchlist_codes"]:
            rel_by.setdefault(str(c), []).append(r)
    gone_by = {}
    for x in (diff or {}).get("not_in_current") or []:
        gone_by.setdefault(str(x.get("code")), []).append(x)
    rows = []
    for s in _ordered(stocks):
        code = str(s.get("code") or "")
        row = classify_stock(s, data, diff, rel_by.get(code, []), gone_by.get(code, []))
        recent = recent_three(s, db_path)
        conflict_rows = []
        for c in checks:
            if c.get("status") != "来源冲突待核实":
                continue
            codes = {v.get("code") for v in c.get("values") or []}
            if code in codes or code in str(c.get("fact_key") or ""):
                conflict_rows.append(c)
        row["recent"] = recent
        row["asks"] = _asks(row, diff, recent, conflict_rows)
        row.pop("_gone", None)
        row.pop("_fresh_ann", None)
        row.pop("score", None)
        rows.append(row)
    # score again for ordering without keeping it on the public row
    ranked = []
    for s, row in zip(_ordered(stocks), rows):
        base = BASE_SCORE.get(row["status"], 0)
        score = base + (12 if row["holding"] and row["status"] in MUST_STATUSES else 0)
        if row["status"] in MUST_STATUSES:
            ranked.append((score, 0 if row["holding"] else 1, row["code"], row))
    ranked.sort(key=lambda x: (-x[0], x[1], x[2]))
    must = [
        {"code": r["code"], "name": r["name"], "holding": r["holding"], "status": r["status"], "sentence": r["sentence"], "tone": r["tone"]}
        for _, _, _, r in ranked[:3]
    ]
    delta = delta_from(diff)
    session_note = ""
    if typ == "midday":
        session_note = "只整理上午已经发生的数据，不判断下午走势。"
    elif typ == "pre_market":
        session_note = "盘前不放A股行情。港股、美股只在名单里有已核验隔夜数据时出现。"
    cred = credibility(data, checks)
    brief = {
        "version": "3.0.0",
        "closed": False,
        "title": f"我的名单 · {TITLES[typ]}",
        "report_type": typ,
        "report_date": rdate,
        "slot_label": SLOTS[typ],
        "banner": data.get("banner") or "",
        "session_note": session_note,
        "comparable": bool(diff and diff.get("comparable")),
        "delta": delta,
        "must_see": must,
        "empty_must": EMPTY_MUST,
        "rows": rows,
        "calendar": _calendar(data),
        "market_lines": _market_lines(data),
        "relations": [
            {
                "text": f"{r['source_name']}｜{r['relation_type']}｜{','.join(r['matched_watchlist_codes'])}：{safe(r.get('description') or r.get('subject'))}（依据：{r['relationship_basis']}）",
                "url": r.get("url") or "",
            }
            for r in rels
        ],
        "checks": [
            {
                "fact_key": c["fact_key"],
                "status": c["status"],
                "detail": "；".join(f"{v['source']} {v['value']}{v['unit']}" for v in c["values"]),
            }
            for c in checks
        ],
        "credibility": cred,
        "collection_status": data.get("collection_status") or "",
        "voice": "",
        "disclaimer": DISCLAIMER,
        "fallback_answer": FALLBACK,
    }
    names = "、".join(m["name"] for m in must)
    tail = f"今天只需看{len(must)}只：{names}。" if must else EMPTY_MUST
    brief["voice"] = "".join(f"{d['label']}：{d['text']}" for d in delta) + tail
    return brief


def resolve_row(brief, question, code=None):
    rows = brief.get("rows") or []
    if code:
        for r in rows:
            if str(r.get("code")) == str(code):
                return r
    q = question or ""
    for r in rows:
        if r.get("name") and r["name"] in q:
            return r
        if r.get("code") and str(r["code"]) in q:
            return r
    return None


def answer_followup(question, brief, code=None):
    if brief.get("closed"):
        return "这次没有交易时段报告，档案里没有可比较的新事实。"
    if not str(question or "").strip():
        return brief.get("fallback_answer") or FALLBACK
    row = resolve_row(brief, question, code)
    if row is None:
        return "要带上证券名称或代码。免费版只回答这一份名单里的档案。"
    rid = route_question(question)
    if rid is None:
        return brief.get("fallback_answer") or FALLBACK
    for a in row.get("asks") or []:
        if a.get("id") == rid:
            return a.get("a") or FALLBACK
    if rid == "conflict":
        return "这只在档案里没有对不上的数字。"
    if rid == "big":
        return f"不能判断算不算大事。档案里的状态只是「{row.get('status')}」。"
    return brief.get("fallback_answer") or FALLBACK


def _md_link(label, url):
    if not valid_url(url):
        return "来源未取得"
    return f"[{label}]({url})"


def render_markdown(brief):
    if brief.get("closed"):
        return (
            f"# {brief.get('title') or '我的名单'}\n\n"
            f"**{brief.get('report_date')}｜{brief.get('state')}**\n\n"
            "本次不生成交易时段报告。\n\n"
            f"> {DISCLAIMER}\n"
        )
    cred = brief["credibility"]
    lines = [
        f"# {brief['title']}",
        f"**{brief['report_date']}｜{brief['slot_label']}**",
        "",
        f"> {DISCLAIMER}",
        "",
    ]
    if brief.get("banner"):
        lines += [f"> {brief['banner']}", ""]
    if brief.get("session_note"):
        lines += [f"> {brief['session_note']}", ""]
    lines += ["## 三行变化"]
    for d in brief["delta"]:
        lines.append(f"- {d['label']}：{d['text']}")
    lines += [
        "",
        "## 可信度",
        f"- 采集 {cred['collected']}｜核实 {cred['verified']}｜缺失 {cred['missing']}｜冲突 {cred['conflicts']}",
    ]
    if cred.get("missing_labels"):
        lines.append("- 未取得：" + "；".join(cred["missing_labels"][:8]))
    if brief.get("collection_status"):
        lines.append(f"- 采集说明：{brief['collection_status']}")
    lines += ["", "## 今日只需看"]
    if not brief["must_see"]:
        lines.append(brief["empty_must"])
    for i, m in enumerate(brief["must_see"], 1):
        side = "持仓" if m["holding"] else "自选"
        lines.append(f"{i}. **{m['name']}（{m['code']}）·{side}·{m['status']}**：{m['sentence']}")
    if brief.get("calendar"):
        lines += ["", "## 未来5个交易日"]
        for c in brief["calendar"]:
            lines.append(f"- **{c['date']}｜{c['name']}**：{c['description']} {_md_link('来源', c.get('url'))}")
    lines += ["", "## 你的名单"]
    if not brief["rows"]:
        lines.append("名单是空的。")
    for r in brief["rows"]:
        side = "持仓" if r["holding"] else "自选"
        lines += [f"### {r['name']}（{r['code']}）·{side}·{r['status']}", r["sentence"]]
        if r.get("meta"):
            lines.append(f"- {r['meta']}")
        for f in r.get("facts") or []:
            lines.append(f"- {f['kind']}：{f['text']} {_md_link('来源', f.get('url'))}")
        if r.get("recent"):
            bits = "；".join(f"{x['when']} {x['title']}" for x in r["recent"])
            lines.append(f"- 最近三次：{bits}")
        else:
            lines.append("- 最近三次：档案里还没有更早记录")
        qs = " / ".join(a["q"] for a in r.get("asks") or [])
        if qs:
            lines.append(f"- 可追问：{qs}")
        lines.append("")
    lines += ["## 市场背景"]
    if brief.get("market_lines"):
        for x in brief["market_lines"]:
            lines.append(f"- {x}")
    else:
        lines.append("- 这一屏不放市场背景。")
    lines += ["", "## 持仓关联情报（仅限来源明确披露）"]
    if not brief.get("relations"):
        lines.append("本次未取得与名单证券明确匹配、且有来源支持的关联记录；不代表不存在关联。")
    for rel in brief.get("relations") or []:
        lines.append(f"- {rel['text']} {_md_link('来源', rel.get('url'))}")
    lines += ["", "## 多来源交叉核查"]
    if not brief.get("checks"):
        lines.append("本次未取得可比较的多来源同字段数据。")
    for c in brief.get("checks") or []:
        lines.append(f"- **{c['fact_key']}｜{c['status']}**：{c['detail']}")
    lines += [
        "",
        "## 怎么追问",
        "只能用这份档案和本地事件库回答。取不到就说取不到。不要改写成买卖判断。",
        f"用户追问时运行：`python scripts/stock_assistant.py answer 报告.brief.json \"问题\" --code 证券代码`，原样转述返回句。",
        "",
        "---",
        "A股情报雷达 V3.0 免费版｜只看你的名单今天变了什么",
    ]
    text = "\n".join(lines).rstrip() + "\n"
    assert_clean(text)
    return text


def render(data, diff=None, db_path=None):
    brief = build_brief(data, diff, db_path)
    return render_markdown(brief)


def _inline_md(text):
    esc = html.escape(text or "")
    esc = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", esc)
    esc = re.sub(r"\[([^\]]+)\]\((https?://[^\s)]+)\)", r'<a href="\2" target="_blank" rel="noopener">\1</a>', esc)
    return esc


def render_html(md, title="A股情报雷达"):
    """Legacy markdown converter. Product HTML is render_brief_html."""
    body = []
    in_list = False
    section_open = False

    def close_list():
        nonlocal in_list
        if in_list:
            body.append("</ul>")
            in_list = False

    for line in md.splitlines():
        if line.startswith("# "):
            close_list()
            body.append('<header class="hero"><div class="eyebrow">我的名单</div><h1>' + _inline_md(line[2:]) + "</h1>")
        elif line.startswith("**") and "｜" in line and body and "hero" in body[-1]:
            body.append('<div class="date">' + _inline_md(line.strip("*")) + "</div></header>")
        elif line.startswith("## "):
            close_list()
            if section_open:
                body.append("</section>")
            body.append("<section><h2>" + _inline_md(line[3:]) + "</h2>")
            section_open = True
        elif line.startswith("### "):
            close_list()
            body.append("<h3>" + _inline_md(line[4:]) + "</h3>")
        elif line.startswith("- "):
            if not in_list:
                body.append("<ul>")
                in_list = True
            body.append("<li>" + _inline_md(line[2:]) + "</li>")
        elif line.startswith("> "):
            close_list()
            body.append('<div class="notice">' + _inline_md(line[2:]) + "</div>")
        elif line.strip() == "---":
            close_list()
            if section_open:
                body.append("</section>")
                section_open = False
            body.append("<footer>A股情报雷达 V3.0 免费版</footer>")
        elif line.strip():
            close_list()
            body.append("<p>" + _inline_md(line) + "</p>")
        else:
            close_list()
    close_list()
    if section_open:
        body.append("</section>")
    return (
        """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="light"><title>"""
        + html.escape(title)
        + """</title><style>
:root{--ink:#1e1a16;--muted:#6f675c;--line:#e4dccb;--mark:#9d2c22;--paper:#f3efe6;--surface:#fffdf8}*{box-sizing:border-box}body{margin:0;background:var(--paper);color:var(--ink);font-family:"PingFang SC","Hiragino Sans GB","WenQuanYi Zen Hei","Microsoft YaHei",sans-serif;font-size:16px;line-height:1.65}.wrap{max-width:640px;margin:0 auto}.hero{padding:28px 22px 18px}.eyebrow{font-size:12px;letter-spacing:.12em;color:var(--muted)}.hero h1{font-size:28px;line-height:1.25;margin:6px 0}.date{color:var(--muted)}section{background:var(--surface);margin:0 12px 12px;padding:16px 16px 6px;border:1px solid var(--line);border-radius:16px}h2{font-size:15px;margin:0 0 10px}h3{font-size:16px;margin:14px 0 4px}ul{margin:0 0 12px;padding-left:18px}a{color:var(--mark)}.notice{margin:0 12px 12px;padding:10px 12px;background:#f8ebe7;border-radius:12px;color:#6d2a24}footer{text-align:center;color:var(--muted);font-size:12px;padding:18px}
</style></head><body><main class="wrap">"""
        + "".join(body)
        + """</main></body></html>"""
    )


def render_brief_html(brief, title=None):
    title = title or (brief.get("title") or "A股情报雷达")
    if brief.get("closed"):
        md = render_markdown(brief)
        return render_html(md, title)
    assert_clean(render_markdown(brief))
    payload = json.dumps(brief, ensure_ascii=False).replace("<", "\\u003c")

    def chip(status, tone):
        return f'<span class="chip {html.escape(tone)}">{html.escape(status)}</span>'

    def side(holding):
        return "持仓" if holding else "自选"

    parts = [
        '<p class="eyebrow">免费版 · 只看你的名单</p>',
        f"<h1>{html.escape(brief['title'])}</h1>",
        f"<p class=\"slot\">{html.escape(brief['report_date'])} · {html.escape(brief['slot_label'])}</p>",
    ]
    if brief.get("banner"):
        parts.append(f"<p class=\"banner\">{html.escape(brief['banner'])}</p>")
    if brief.get("session_note"):
        parts.append(f"<p class=\"note\">{html.escape(brief['session_note'])}</p>")
    parts.append("<section><h2>三行变化</h2><ol class=\"delta\">")
    for d in brief["delta"]:
        parts.append(f"<li><span>{html.escape(d['label'])}</span><p>{html.escape(d['text'])}</p></li>")
    cred = brief["credibility"]
    parts.append("</ol>")
    parts.append(
        f"<p class=\"cred\">采集 {cred['collected']} · 核实 {cred['verified']} · 缺失 {cred['missing']} · 冲突 {cred['conflicts']}</p>"
    )
    parts.append("</section>")
    parts.append("<section><h2>今日只需看</h2>")
    if not brief["must_see"]:
        parts.append(f"<p class=\"quiet\">{html.escape(brief['empty_must'])}</p>")
    else:
        parts.append("<ol class=\"must\">")
        for m in brief["must_see"]:
            parts.append(
                f"<li><a href=\"#s-{html.escape(m['code'])}\"><b>{html.escape(m['name'])}</b> {chip(m['status'], m['tone'])}<small>{html.escape(m['sentence'])}</small></a></li>"
            )
        parts.append("</ol>")
    parts.append("</section>")
    if brief.get("calendar"):
        parts.append("<section><h2>未来5个交易日</h2><ul>")
        for c in brief["calendar"]:
            href = f" <a href=\"{html.escape(c['url'])}\">来源</a>" if valid_url(c.get("url")) else ""
            parts.append(f"<li><b>{html.escape(c['date'])} {html.escape(c['name'])}</b> {html.escape(c['description'])}{href}</li>")
        parts.append("</ul></section>")
    parts.append("<section><h2>你的名单</h2>")
    for r in brief["rows"]:
        parts.append(f"<article class=\"row\" id=\"s-{html.escape(r['code'])}\">")
        parts.append(
            f"<div class=\"top\"><h3>{html.escape(r['name'])} <em>{html.escape(r['code'])}</em></h3><span class=\"side\">{side(r['holding'])}</span></div>"
        )
        parts.append(chip(r["status"], r["tone"]))
        parts.append(f"<p class=\"sentence\">{html.escape(r['sentence'])}</p>")
        if r.get("meta"):
            parts.append(f"<p class=\"meta\">{html.escape(r['meta'])}</p>")
        parts.append("<details><summary>最近三次，和这一句</summary>")
        if r.get("facts"):
            parts.append("<ul class=\"facts\">")
            for f in r["facts"]:
                link = f" <a href=\"{html.escape(f['url'])}\">来源</a>" if valid_url(f.get("url")) else ""
                parts.append(f"<li><b>{html.escape(f['kind'])}</b> {html.escape(f['text'])}{link}</li>")
            parts.append("</ul>")
        if r.get("recent"):
            parts.append("<ul class=\"recent\">")
            for x in r["recent"]:
                link = f" <a href=\"{html.escape(x['url'])}\">来源</a>" if valid_url(x.get("url")) else ""
                parts.append(f"<li>{html.escape(x['when'])} {html.escape(x['title'])}{link}</li>")
            parts.append("</ul>")
        else:
            parts.append("<p class=\"quiet\">档案里还没有更早记录。</p>")
        for a in r.get("asks") or []:
            parts.append(f"<details class=\"ask\"><summary>{html.escape(a['q'])}</summary><p>{html.escape(a['a'])}</p></details>")
        parts.append("</details></article>")
    parts.append("</section>")
    parts.append("<section><h2>市场背景</h2>")
    if brief.get("market_lines"):
        parts.append("<ul>" + "".join(f"<li>{html.escape(x)}</li>" for x in brief["market_lines"]) + "</ul>")
    else:
        parts.append("<p class=\"quiet\">这一屏不放市场背景。</p>")
    parts.append("</section>")
    parts.append("<section><h2>关联和数字核查</h2>")
    if brief.get("relations"):
        parts.append("<ul>" + "".join(f"<li>{html.escape(x['text'])}</li>" for x in brief["relations"]) + "</ul>")
    else:
        parts.append("<p class=\"quiet\">没有对上名单的明确关联。不代表没有。</p>")
    if brief.get("checks"):
        parts.append("<ul>" + "".join(f"<li><b>{html.escape(c['fact_key'])}</b> {html.escape(c['status'])}。{html.escape(c['detail'])}</li>" for c in brief["checks"]) + "</ul>")
    else:
        parts.append("<p class=\"quiet\">没有可比较的同字段数字。</p>")
    if cred.get("missing_labels"):
        parts.append("<p class=\"quiet\">未取得：" + html.escape("；".join(cred["missing_labels"][:8])) + "</p>")
    parts.append("</section>")
    parts.append(
        """<form id="askbox"><label for="q">就这一句</label><div class="askrow"><input id="q" name="q" maxlength="80" placeholder="带上名称，例如：浦发银行来源在哪" autocomplete="off"><button type="submit">问</button></div><p id="aska" class="answer" hidden></p></form>"""
    )
    parts.append(f"<footer><p>{html.escape(DISCLAIMER)}</p><p>A股情报雷达 V3.0 免费版</p></footer>")
    body = "".join(parts)
    style = """
:root{--paper:#f3efe6;--surface:#fffdf8;--ink:#1e1a16;--muted:#6f675c;--line:#e4dccb;--mark:#9d2c22;--mark-soft:#f8ebe7}
*{box-sizing:border-box}html{scroll-behavior:smooth}body{margin:0;background:var(--paper);color:var(--ink);font-family:"PingFang SC","Hiragino Sans GB","WenQuanYi Zen Hei","Noto Sans SC","Microsoft YaHei",sans-serif;font-size:16px;line-height:1.55}
main{max-width:440px;margin:0 auto;padding:22px 18px 48px}h1{font-family:"Songti SC","Liberation Serif","WenQuanYi Zen Hei",serif;font-size:32px;line-height:1.2;font-weight:650;margin:4px 0 6px;letter-spacing:-.02em}
.eyebrow{margin:0;color:var(--muted);font-size:12px;letter-spacing:.14em}.slot{margin:0;color:var(--muted)}.banner{display:inline-block;margin:10px 0 0;padding:4px 8px;border-radius:999px;background:var(--mark-soft);color:var(--mark);font-size:12px}.note{color:var(--muted);font-size:14px}
section{margin-top:22px}h2{font-size:13px;letter-spacing:.08em;color:var(--muted);font-weight:600;margin:0 0 8px}
.delta{list-style:none;margin:0;padding:0;display:grid;gap:8px}.delta li{display:grid;grid-template-columns:92px 1fr;gap:8px;align-items:start}.delta span{color:var(--mark);font-size:13px;padding-top:2px}.delta p{margin:0}
.cred{margin:12px 0 0;color:var(--muted);font-variant-numeric:tabular-nums;font-size:13px}
.must{list-style:none;margin:0;padding:0;display:grid;gap:8px}.must a{display:block;background:var(--surface);border:1px solid var(--line);border-radius:14px;padding:12px 12px 10px;text-decoration:none;color:inherit}.must small{display:block;color:var(--muted);margin-top:4px}
.row{padding:14px 0;border-top:1px solid var(--line);scroll-margin-top:12px}.top{display:flex;justify-content:space-between;gap:8px;align-items:baseline}.top h3{margin:0;font-size:18px}.top em{font-style:normal;color:var(--muted);font-size:12px;margin-left:4px}.side{color:var(--muted);font-size:12px}
.chip{display:inline-block;margin-top:6px;font-size:12px;padding:2px 8px;border-radius:999px;border:1px solid var(--line)}.chip.mark{background:var(--mark-soft);color:var(--mark);border-color:transparent}.chip.quiet{color:var(--muted)}.chip.plain{color:var(--ink)}
.sentence{margin:6px 0 0}.meta,.quiet{color:var(--muted);font-size:13px;margin:4px 0 0}ul{margin:8px 0;padding-left:18px}
details{margin-top:8px}summary{cursor:pointer;color:var(--muted);font-size:14px;min-height:44px;display:flex;align-items:center}.ask{margin:0;border-top:1px dashed var(--line)} .ask summary{color:var(--ink)} .ask p{margin:0 0 10px}
#askbox{margin-top:22px;padding-top:8px}#askbox label{display:block;font-size:13px;color:var(--muted);margin-bottom:6px}.askrow{display:flex;gap:8px}input{flex:1;min-width:0;border:1px solid var(--line);background:var(--surface);color:var(--ink);border-radius:12px;padding:12px;font:inherit}button{border:0;background:var(--ink);color:var(--surface);border-radius:12px;padding:0 16px;font:inherit;min-height:44px;cursor:pointer}.answer{background:var(--surface);border:1px solid var(--line);border-radius:14px;padding:12px;margin:10px 0 0}footer{margin-top:28px;color:var(--muted);font-size:12px}a{color:var(--mark)}
@media (prefers-reduced-motion: reduce){html{scroll-behavior:auto}}
"""
    script = """
const BRIEF=JSON.parse(document.getElementById('brief').textContent);
function route(q){
  const rules=[['大事','big'],['重要吗','big'],['重不重要','big'],['要不要','big'],['买入','big'],['卖出','big'],['冲突','conflict'],['对不上','conflict'],['哪个数','conflict'],['来源','src'],['链接','src'],['出处','src'],['原文','src'],['最近','recent'],['三次','recent'],['以前','recent'],['历史','recent'],['比','diff'],['多了','diff'],['变化','diff'],['新增','diff'],['没再出现','diff']];
  for (const [n,id] of rules){ if(q.includes(n)) return id; }
  return null;
}
function findRow(q){
  return (BRIEF.rows||[]).find(r => (r.name && q.includes(r.name)) || (r.code && q.includes(r.code)));
}
document.getElementById('askbox').addEventListener('submit', function(ev){
  ev.preventDefault();
  const q=(document.getElementById('q').value||'').trim();
  const box=document.getElementById('aska');
  box.hidden=false;
  if(!q){ box.textContent=BRIEF.fallback_answer; return; }
  const row=findRow(q);
  if(!row){ box.textContent='要带上证券名称或代码。免费版只回答这一份名单里的档案。'; return; }
  const id=route(q);
  const hit=id && (row.asks||[]).find(a => a.id===id);
  box.textContent = hit ? hit.a : (id==='conflict' ? '这只在档案里没有对不上的数字。' : BRIEF.fallback_answer);
});
"""
    return (
        f"""<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><meta name="color-scheme" content="light"><title>{html.escape(title)}</title><style>{style}</style></head><body><main>{body}</main><script type="application/json" id="brief">{payload}</script><script>{script}</script></body></html>"""
    )


def dedupe_events(events, seen=None, limit=5):
    seen = set(seen or [])
    fresh = []
    keys = []
    for e in events:
        if not isinstance(e, dict) or e.get("verified") is not True or not valid_url(e.get("url")):
            continue
        key = e["url"]
        if key in seen:
            continue
        seen.add(key)
        keys.append(key)
        fresh.append(e)
    overflow = fresh[limit:]
    fresh = fresh[:limit]
    if overflow:
        fresh.append({"type": "digest", "title": f"其余{len(overflow)}条已核实公告汇总", "items": overflow, "verified": True})
    return fresh, keys


def _load(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def main():
    p = argparse.ArgumentParser(description="A股情报雷达 V3.0 免费版")
    sub = p.add_subparsers(dest="cmd", required=True)
    w = sub.add_parser("validate-watchlist")
    w.add_argument("csv_path")
    r = sub.add_parser("render")
    r.add_argument("input_json")
    r.add_argument("output_md")
    r.add_argument("--html", dest="html_path")
    r.add_argument("--db", default="data/intelligence.db")
    ans = sub.add_parser("answer")
    ans.add_argument("brief_json")
    ans.add_argument("question")
    ans.add_argument("--code", default="")
    d = sub.add_parser("dedupe-events")
    d.add_argument("input_json")
    d.add_argument("seen_file")
    d.add_argument("output_json")
    d.add_argument("--limit", type=int, default=5)
    t = sub.add_parser("track-events")
    t.add_argument("input_json")
    t.add_argument("--db", default="data/intelligence.db")
    v = sub.add_parser("event-timeline")
    v.add_argument("--db", default="data/intelligence.db")
    v.add_argument("--code")
    v.add_argument("--limit", type=int, default=100)
    rel = sub.add_parser("analyze-relations")
    rel.add_argument("input_json")
    rel.add_argument("watchlist_csv")
    chk = sub.add_parser("check-consistency")
    chk.add_argument("input_json")
    a = p.parse_args()
    if a.cmd == "validate-watchlist":
        errs = validate_watchlist(a.csv_path)
        print("\n".join(errs) if errs else "OK：股票名单格式通过")
        return 1 if errs else 0
    if a.cmd == "render":
        data = _load(a.input_json)
        db = Path(a.db)
        db.parent.mkdir(parents=True, exist_ok=True)
        diff = report_diff(data, str(db), save=False)
        md = render(data, diff, str(db))
        out = Path(a.output_md)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(md, encoding="utf-8")
        brief = build_brief(data, diff, str(db))
        brief_path = out.with_suffix(".brief.json")
        brief_path.write_text(json.dumps(brief, ensure_ascii=False, indent=2), encoding="utf-8")
        if a.html_path:
            Path(a.html_path).parent.mkdir(parents=True, exist_ok=True)
            Path(a.html_path).write_text(render_brief_html(brief), encoding="utf-8")
        save_report_snapshot(data, str(db))
        print(f"OK：报告已生成 {out} 与 {brief_path.name}" + (" 及 HTML" if a.html_path else ""))
        return 0
    if a.cmd == "answer":
        brief = _load(a.brief_json)
        print(answer_followup(a.question, brief, a.code or None))
        return 0
    if a.cmd == "dedupe-events":
        ev = _load(a.input_json)
        sf = Path(a.seen_file)
        seen = sf.read_text(encoding="utf-8").splitlines() if sf.exists() else []
        fresh, keys = dedupe_events(ev, seen, max(1, a.limit))
        sf.parent.mkdir(parents=True, exist_ok=True)
        sf.write_text("\n".join(seen + keys) + ("\n" if seen or keys else ""), encoding="utf-8")
        Path(a.output_json).write_text(json.dumps(fresh, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"OK：新增{len(fresh)}条（含可能的汇总），已去重")
        return 0
    if a.cmd == "track-events":
        ev = _load(a.input_json)
        print(json.dumps(track_events(ev, a.db), ensure_ascii=False, indent=2))
        return 0
    if a.cmd == "event-timeline":
        print(json.dumps(event_timeline(a.db, a.code, a.limit), ensure_ascii=False, indent=2))
        return 0
    if a.cmd == "analyze-relations":
        rows = _load(a.input_json)
        with open(a.watchlist_csv, encoding="utf-8-sig", newline="") as f:
            codes = [r.get("code", "") for r in csv.DictReader(f)]
        print(json.dumps(analyze_relations(rows, codes), ensure_ascii=False, indent=2))
        return 0
    if a.cmd == "check-consistency":
        print(json.dumps(check_consistency(_load(a.input_json)), ensure_ascii=False, indent=2))
        return 0
    return 2


if __name__ == "__main__":
    sys.exit(main())
