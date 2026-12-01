#!/usr/bin/env python3
"""Build the synthetic V3 sample reports. Not live market data."""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

ROOT = Path(__file__).parents[1]
spec = importlib.util.spec_from_file_location("sa", ROOT / "scripts" / "stock_assistant.py")
sa = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sa)

DAY = "2026-11-25"
BANNER = "合成示例，不是今日行情"
NOTE = "合成示例。链接是 example.com，不能当作真实公告或行情。"


def q(close, pct, at, url):
    return {
        "open": close,
        "high": close,
        "low": close,
        "close": close,
        "change_pct": pct,
        "turnover": "示例成交额",
        "as_of": at,
        "source_url": url,
        "verified": True,
    }


def ann(title, url, summary, published):
    return {"title": title, "url": url, "summary": summary, "published_at": published, "verified": True}


def risk(fact, url, as_of):
    return {"fact": fact, "active": True, "as_of": as_of, "source_url": url, "verified": True}


def base(**kw):
    kw.setdefault("market_open_day", True)
    kw.setdefault("banner", BANNER)
    kw.setdefault("collection_status", NOTE)
    return kw


PREV_CLOSE = base(
    report_type="closing",
    report_date="2026-11-24",
    stocks=[
        {
            "code": "600519",
            "name": "贵州茅台",
            "market": "SSE",
            "type": "holding",
            "announcements": [ann("关于2026年第三季度报告披露的公告", "https://example.com/moutai-old", "已披露三季报。", "2026-11-20 18:00")],
        },
        {
            "code": "600036",
            "name": "招商银行",
            "market": "SSE",
            "type": "holding",
            "risk_facts": [risk("诉讼进展仍处已披露状态", "https://example.com/risk-cmb", "2026-11-20")],
        },
        {
            "code": "601138",
            "name": "工业富联",
            "market": "SSE",
            "type": "watchlist",
            "announcements": [ann("关于股东减持计划实施完毕的提示性公告", "https://example.com/fox-1", "减持计划已实施完毕。", "2026-11-18 20:00")],
        },
    ],
)

CLOSE = base(
    report_type="closing",
    report_date=DAY,
    stocks=[
        {
            "code": "600000",
            "name": "浦发银行",
            "market": "SSE",
            "type": "holding",
            "quote": q(10.36, 1.2, f"{DAY} 15:00", "https://example.com/q-pf"),
            "announcements": [
                ann(
                    "关于以集中竞价交易方式回购股份的进展公告",
                    "https://example.com/pf-buyback",
                    "公告写明截至11月24日累计回购股数与金额，未披露方案变更。",
                    f"{DAY} 08:10",
                )
            ],
        },
        {
            "code": "300750",
            "name": "宁德时代",
            "market": "SZSE",
            "type": "holding",
            "quote": q(268.4, 2.4, f"{DAY} 15:00", "https://example.com/q-catl"),
            "financials": [
                {
                    "period": "2026年第三季度",
                    "revenue": "1120亿元",
                    "revenue_yoy": "+12%",
                    "net_profit": "186亿元",
                    "net_profit_yoy": "+8%",
                    "as_of": DAY,
                    "source_url": "https://example.com/catl-fin",
                    "verified": True,
                }
            ],
        },
        {
            "code": "600519",
            "name": "贵州茅台",
            "market": "SSE",
            "type": "holding",
            "quote": q(1488, 0.4, f"{DAY} 15:00", "https://example.com/q-mt"),
        },
        {
            "code": "600036",
            "name": "招商银行",
            "market": "SSE",
            "type": "holding",
            "quote": q(38.2, 0.6, f"{DAY} 15:00", "https://example.com/q-cmb"),
            "risk_facts": [risk("诉讼进展仍处已披露状态", "https://example.com/risk-cmb", DAY)],
        },
        {
            "code": "300308",
            "name": "中际旭创",
            "market": "SZSE",
            "type": "watchlist",
            "quote": q(612.5, 7.8, f"{DAY} 15:00", "https://example.com/q-zj"),
        },
        {
            "code": "601138",
            "name": "工业富联",
            "market": "SSE",
            "type": "watchlist",
            "quote": q(22.4, -1.1, f"{DAY} 15:00", "https://example.com/q-fox"),
            "announcements": [ann("关于股东减持计划实施完毕的提示性公告", "https://example.com/fox-1", "减持计划已实施完毕。", "2026-11-18 20:00")],
        },
    ],
    relation_records=[
        {
            "source_name": "示例制造乙",
            "source_code": "000000",
            "relation_type": "供应商",
            "subject": "前五名供应商名单",
            "related_codes": ["600000"],
            "description": "年度报告列示的供应商名单包含该证券代码",
            "relationship_basis": "公司公告明确披露",
            "as_of": DAY,
            "url": "https://example.com/rel-pf",
            "verified": True,
        }
    ],
    consistency_records=[
        {"fact_key": "300750:营业收入", "code": "300750", "source": "交易所披露摘录", "value": "1120", "unit": "亿元", "as_of": DAY, "url": "https://example.com/catl-fin", "verified": True},
        {"fact_key": "300750:营业收入", "code": "300750", "source": "另一份公开摘录", "value": "1096", "unit": "亿元", "as_of": DAY, "url": "https://example.com/catl-alt", "verified": True},
    ],
    market={
        "indices": [
            {"name": "上证指数", "change_pct": "+0.42%", "as_of": f"{DAY} 15:00", "source_url": "https://example.com/idx", "verified": True},
            {"name": "深证成指", "change_pct": "+0.71%", "as_of": f"{DAY} 15:00", "source_url": "https://example.com/idx", "verified": True},
        ],
        "advancers": {"value": 2104, "as_of": f"{DAY} 15:00", "source_url": "https://example.com/br", "verified": True},
        "decliners": {"value": 2688, "as_of": f"{DAY} 15:00", "source_url": "https://example.com/br", "verified": True},
        "limit_up": {"value": 42, "as_of": f"{DAY} 15:00", "source_url": "https://example.com/br", "verified": True},
        "limit_down": {"value": 11, "as_of": f"{DAY} 15:00", "source_url": "https://example.com/br", "verified": True},
        "turnover": {"value": "1.86万亿元", "as_of": f"{DAY} 15:00", "source_url": "https://example.com/br", "verified": True},
    },
)

PREV_PRE = base(
    report_type="pre_market",
    report_date="2026-11-24",
    stocks=[
        {
            "code": "600036",
            "name": "招商银行",
            "market": "SSE",
            "type": "holding",
            "risk_facts": [risk("诉讼进展仍处已披露状态", "https://example.com/risk-cmb", "2026-11-20")],
        }
    ],
)

PRE = base(
    report_type="pre_market",
    report_date=DAY,
    stocks=[
        {
            "code": "600000",
            "name": "浦发银行",
            "market": "SSE",
            "type": "holding",
            "announcements": [
                ann(
                    "关于以集中竞价交易方式回购股份的进展公告",
                    "https://example.com/pf-buyback",
                    "公告写明截至11月24日累计回购股数与金额，未披露方案变更。",
                    f"{DAY} 07:40",
                )
            ],
        },
        {
            "code": "00700",
            "name": "腾讯控股",
            "market": "HKEX",
            "type": "holding",
            "quote": q(380, -6.4, f"{DAY} 05:10", "https://example.com/q-tx"),
        },
        {"code": "300750", "name": "宁德时代", "market": "SZSE", "type": "holding"},
        {
            "code": "600036",
            "name": "招商银行",
            "market": "SSE",
            "type": "holding",
            "risk_facts": [risk("诉讼进展仍处已披露状态", "https://example.com/risk-cmb", "2026-11-24")],
        },
        {"code": "600519", "name": "贵州茅台", "market": "SSE", "type": "holding"},
        {"code": "300308", "name": "中际旭创", "market": "SZSE", "type": "watchlist"},
    ],
    calendar=[
        {
            "date": "2026-11-27",
            "name": "宁德时代业绩说明会",
            "description": "公告披露的说明会时间。",
            "source_url": "https://example.com/cal-catl",
            "verified": True,
        }
    ],
)

PREV_MID = base(
    report_type="midday",
    report_date="2026-11-24",
    stocks=[
        {
            "code": "600036",
            "name": "招商银行",
            "market": "SSE",
            "type": "holding",
            "risk_facts": [risk("诉讼进展仍处已披露状态", "https://example.com/risk-cmb", "2026-11-20")],
        }
    ],
)

MID = base(
    report_type="midday",
    report_date=DAY,
    stocks=[
        {
            "code": "600000",
            "name": "浦发银行",
            "market": "SSE",
            "type": "holding",
            "quote": q(10.28, 0.4, f"{DAY} 11:30", "https://example.com/q-pf-am"),
            "announcements": [
                ann(
                    "关于以集中竞价交易方式回购股份的进展公告",
                    "https://example.com/pf-buyback",
                    "公告写明截至11月24日累计回购股数与金额，未披露方案变更。",
                    f"{DAY} 07:40",
                )
            ],
        },
        {
            "code": "300308",
            "name": "中际旭创",
            "market": "SZSE",
            "type": "watchlist",
            "quote": q(598, 6.1, f"{DAY} 11:30", "https://example.com/q-zj-am"),
        },
        {
            "code": "600036",
            "name": "招商银行",
            "market": "SSE",
            "type": "holding",
            "quote": q(38.05, 0.2, f"{DAY} 11:30", "https://example.com/q-cmb-am"),
            "risk_facts": [risk("诉讼进展仍处已披露状态", "https://example.com/risk-cmb", DAY)],
        },
        {"code": "600519", "name": "贵州茅台", "market": "SSE", "type": "holding", "quote": q(1492, 0.6, f"{DAY} 11:30", "https://example.com/q-mt-am")},
        {"code": "300750", "name": "宁德时代", "market": "SZSE", "type": "holding", "quote": q(264, 0.8, f"{DAY} 11:30", "https://example.com/q-catl-am")},
    ],
    market={
        "indices": [{"name": "上证指数", "change_pct": "+0.18%", "as_of": f"{DAY} 11:30", "source_url": "https://example.com/idx-am", "verified": True}],
        "advancers": {"value": 1802, "as_of": f"{DAY} 11:30", "source_url": "https://example.com/br-am", "verified": True},
        "decliners": {"value": 2401, "as_of": f"{DAY} 11:30", "source_url": "https://example.com/br-am", "verified": True},
        "limit_up": {"value": 28, "as_of": f"{DAY} 11:30", "source_url": "https://example.com/br-am", "verified": True},
        "limit_down": {"value": 6, "as_of": f"{DAY} 11:30", "source_url": "https://example.com/br-am", "verified": True},
        "turnover": {"value": "", "as_of": f"{DAY} 11:30", "source_url": "https://example.com/br-am", "verified": False},
    },
    missing_items=["上午成交额未取得"],
)

EVENTS = [
    {"code": "600000", "name": "浦发银行", "event_type": "回购", "subject": "回购股份", "title": "回购方案", "url": "https://example.com/pf-plan", "verified": True, "published_at": "2026-08-12", "status": "进行中"},
    {"code": "600000", "name": "浦发银行", "event_type": "回购", "subject": "回购股份", "title": "三季报提及回购", "url": "https://example.com/pf-q3", "verified": True, "published_at": "2026-10-30", "status": "进行中"},
    {"code": "600000", "name": "浦发银行", "event_type": "回购", "subject": "回购股份", "title": "回购首次实施", "url": "https://example.com/pf-first", "verified": True, "published_at": "2026-11-18", "status": "进行中"},
    {"code": "600000", "name": "浦发银行", "event_type": "回购", "subject": "回购股份", "title": "关于以集中竞价交易方式回购股份的进展公告", "url": "https://example.com/pf-buyback", "verified": True, "published_at": f"{DAY} 08:10", "status": "进行中"},
]


def build(data, prev, db):
    if prev:
        sa.report_diff(prev, db, save=True)
    diff = sa.report_diff(data, db, save=False)
    return sa.build_brief(data, diff, db)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(ROOT / "examples"))
    ap.add_argument("--app-ts", default="")
    args = ap.parse_args()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    fix = ROOT / "fixtures"
    fix.mkdir(parents=True, exist_ok=True)
    (fix / "input-pre_market.json").write_text(json.dumps(PRE, ensure_ascii=False, indent=2), encoding="utf-8")
    (fix / "input-midday.json").write_text(json.dumps(MID, ensure_ascii=False, indent=2), encoding="utf-8")
    (fix / "input-closing.json").write_text(json.dumps(CLOSE, ensure_ascii=False, indent=2), encoding="utf-8")
    db = str(out / "demo.db")
    if Path(db).exists():
        Path(db).unlink()
    sa.track_events(EVENTS, db)
    briefs = {
        "pre_market": build(PRE, PREV_PRE, db),
        "midday": build(MID, PREV_MID, db),
        "closing": build(CLOSE, PREV_CLOSE, db),
    }
    close = briefs["closing"]
    codes = [m["code"] for m in close["must_see"]]
    if codes != ["600000", "300750", "300308"]:
        print(json.dumps(close["must_see"], ensure_ascii=False, indent=2))
        print("delta", close["delta"])
        for r in close["rows"]:
            print(r["code"], r["status"], r["sentence"])
        sys.exit("收盘只需看的三只与预期不符")
    by = {r["code"]: r for r in close["rows"]}
    if by["600519"]["status"] != "无变化" or by["600036"]["status"] != "持续事项":
        sys.exit("状态芯片与预期不符")
    if close["credibility"]["conflicts"] != 1:
        sys.exit("应有 1 条冲突")
    names = {"pre_market": "盘前", "midday": "午间", "closing": "收盘"}
    for key, brief in briefs.items():
        (out / f"demo-{key}.brief.json").write_text(json.dumps(brief, ensure_ascii=False, indent=2), encoding="utf-8")
        (out / f"demo-{key}.md").write_text(sa.render_markdown(brief), encoding="utf-8")
        (out / f"demo-{key}.html").write_text(sa.render_brief_html(brief, f"我的名单 · {names[key]}"), encoding="utf-8")
    if args.app_ts:
        dest = Path(args.app_ts)
        dest.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps([briefs["pre_market"], briefs["midday"], briefs["closing"]], ensure_ascii=False, indent=2)
        dest.write_text(
            'import type { Brief } from "./types";\n\nexport const briefs = '
            + payload
            + " as Brief[];\n",
            encoding="utf-8",
        )
    print("OK", {k: [m["name"] for m in v["must_see"]] for k, v in briefs.items()})


if __name__ == "__main__":
    main()
