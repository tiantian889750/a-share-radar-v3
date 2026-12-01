import importlib.util, json, tempfile, unittest
from pathlib import Path

p = Path(__file__).parents[1] / "scripts" / "stock_assistant.py"
spec = importlib.util.spec_from_file_location("sa", p)
sa = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sa)


def _q(close, pct, day="2026-11-25", url="https://example.com/q"):
    return {
        "open": close,
        "high": close,
        "low": close,
        "close": close,
        "change_pct": pct,
        "as_of": f"{day} 15:00",
        "source_url": url,
        "verified": True,
    }


class TestV2(unittest.TestCase):
    def test_watchlist_ok_and_duplicate(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "w.csv"
            f.write_text(
                "code,name,market,type,quantity,note\n600000,浦发银行,SSE,holding,,\n000001,平安银行,SZSE,watchlist,,\n",
                encoding="utf-8",
            )
            self.assertEqual(sa.validate_watchlist(f), [])
            f.write_text(
                "code,name,market,type,quantity,note\n600000,A,SSE,holding,,\n600000,A,SSE,watchlist,,\n",
                encoding="utf-8",
            )
            self.assertTrue(sa.validate_watchlist(f))

    def test_unverified_and_stale_quote_hidden(self):
        d = {
            "report_type": "closing",
            "report_date": "2026-11-25",
            "market_open_day": True,
            "stocks": [
                {
                    "code": "600000",
                    "name": "浦发银行",
                    "type": "holding",
                    "quote": {"close": 10, "as_of": "2026-11-24 15:00", "verified": True, "source_url": "https://example.com"},
                }
            ],
        }
        out = sa.render(d)
        self.assertNotIn("10", out)
        self.assertIn("未取得", out)

    def test_all_reports(self):
        for mode in ("pre_market", "midday", "closing"):
            out = sa.render({"report_type": mode, "report_date": "2026-11-25", "market_open_day": True, "stocks": []})
            self.assertIn("不构成证券投资建议", out)

    def test_holdings_before_watchlist(self):
        d = {
            "report_type": "closing",
            "report_date": "2026-11-25",
            "market_open_day": True,
            "stocks": [{"name": "自选甲", "code": "1", "type": "watchlist"}, {"name": "持仓乙", "code": "2", "type": "holding"}],
        }
        out = sa.render(d)
        self.assertLess(out.index("持仓乙"), out.index("自选甲"))

    def test_event_dedupe_and_cap(self):
        ev = [{"url": f"https://example.com/{i}", "verified": True, "title": str(i)} for i in range(7)]
        fresh, keys = sa.dedupe_events(ev, limit=5)
        self.assertEqual(len(keys), 7)
        self.assertEqual(len(fresh), 6)
        self.assertEqual(fresh[-1]["type"], "digest")

    def test_invalid_event_ignored(self):
        fresh, _ = sa.dedupe_events([{"url": "https://example.com/a", "verified": False}])
        self.assertEqual(fresh, [])

    def test_html_mobile_output(self):
        h = sa.render_html("# 标题\n\n## 小节")
        self.assertIn("viewport", h)
        self.assertIn("<h1>", h)

    def test_advice_blocked(self):
        d = {
            "report_type": "pre_market",
            "report_date": "2026-11-25",
            "market_open_day": True,
            "stocks": [
                {
                    "name": "A",
                    "code": "1",
                    "announcements": [
                        {
                            "title": "公告",
                            "published_at": "2026-11-25 08:00",
                            "summary": "建议买入",
                            "url": "https://example.com/a",
                            "verified": True,
                        }
                    ],
                }
            ],
        }
        with self.assertRaises(ValueError):
            sa.render(d)

    def test_closed_day(self):
        out = sa.render({"report_type": "pre_market", "report_date": "2026-11-25", "market_open_day": False})
        self.assertIn("休市日", out)


class TestV21(unittest.TestCase):
    def test_event_timeline_links_multiple_disclosures(self):
        with tempfile.TemporaryDirectory() as d:
            db = str(Path(d) / "events.db")
            first = {
                "code": "600000",
                "name": "浦发银行",
                "event_type": "重大资产重组",
                "subject": "重大资产重组事项",
                "title": "首次披露",
                "url": "https://example.com/1",
                "verified": True,
                "published_at": "2026-11-20",
            }
            second = {
                "code": "600000",
                "name": "浦发银行",
                "event_type": "重大资产重组",
                "subject": "重大资产重组事项",
                "title": "进展公告",
                "url": "https://example.com/2",
                "verified": True,
                "published_at": "2026-11-25",
                "status": "进行中",
            }
            self.assertEqual(sa.track_events([first], db)[0]["change"], "首次发现")
            self.assertEqual(sa.track_events([second], db)[0]["change"], "进展更新")
            timeline = sa.event_timeline(db, "600000")
            self.assertEqual(len(timeline), 1)
            self.assertEqual(len(timeline[0]["history"]), 2)

    def test_report_diff_baseline_then_new_announcement(self):
        with tempfile.TemporaryDirectory() as d:
            db = str(Path(d) / "reports.db")
            base = {"report_type": "closing", "report_date": "2026-11-25", "stocks": [{"code": "600000", "name": "浦发银行", "announcements": []}]}
            first = sa.report_diff(base, db)
            self.assertFalse(first["comparable"])
            base["stocks"][0]["announcements"] = [
                {"title": "公告A", "published_at": "2026-11-25", "url": "https://example.com/a", "verified": True}
            ]
            second = sa.report_diff(base, db)
            self.assertTrue(second["comparable"])
            self.assertEqual(len(second["new"]), 1)

    def test_pretty_html_preserves_source_links(self):
        h = sa.render_html("# 标题\n\n## 小节\n- **重点** [原文](https://example.com/a)")
        self.assertIn('href="https://example.com/a"', h)
        self.assertIn("viewport", h)
        self.assertIn("hero", h)


class TestV22(unittest.TestCase):
    def test_relation_intelligence_requires_verified_source_and_watchlist_match(self):
        rows = [
            {
                "source_name": "甲公司",
                "relation_type": "供应商",
                "related_codes": ["600000"],
                "subject": "公开披露的供应关系",
                "description": "公告明确列示",
                "url": "https://example.com/r",
                "verified": True,
            },
            {"source_name": "乙公司", "related_codes": ["000001"], "url": "https://example.com/x", "verified": False},
        ]
        got = sa.analyze_relations(rows, ["600000"])
        self.assertEqual(len(got), 1)
        self.assertEqual(got[0]["matched_watchlist_codes"], ["600000"])

    def test_consistency_flags_conflict_and_ignores_unverified(self):
        rows = [
            {"fact_key": "revenue", "source": "官方A", "value": "100", "unit": "亿元", "url": "https://example.com/a", "verified": True},
            {"fact_key": "revenue", "source": "官方B", "value": "105", "unit": "亿元", "url": "https://example.com/b", "verified": True},
            {"fact_key": "revenue", "source": "无效", "value": "999", "url": "https://example.com/c", "verified": False},
        ]
        got = sa.check_consistency(rows)
        self.assertEqual(got[0]["status"], "来源冲突待核实")
        self.assertEqual(got[0]["source_count"], 2)

    def test_report_contains_new_sections(self):
        data = {
            "report_type": "closing",
            "report_date": "2026-11-25",
            "market_open_day": True,
            "stocks": [{"code": "600000", "name": "浦发银行", "type": "holding"}],
            "relation_records": [
                {
                    "source_name": "关联方",
                    "relation_type": "供应商",
                    "related_codes": ["600000"],
                    "description": "披露关系",
                    "url": "https://example.com/r",
                    "verified": True,
                }
            ],
            "consistency_records": [
                {"fact_key": "营业收入", "source": "A", "value": "10", "unit": "亿元", "url": "https://example.com/a", "verified": True},
                {"fact_key": "营业收入", "source": "B", "value": "11", "unit": "亿元", "url": "https://example.com/b", "verified": True},
            ],
        }
        out = sa.render(data)
        self.assertIn("持仓关联情报", out)
        self.assertIn("多来源交叉核查", out)
        self.assertIn("来源冲突待核实", out)


class TestV3(unittest.TestCase):
    def _close(self, stocks, **kw):
        data = {"report_type": "closing", "report_date": "2026-11-25", "market_open_day": True, "stocks": stocks}
        data.update(kw)
        return data

    def test_watchlist_cap_and_single_list(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "w.csv"
            rows = ["code,name,market,type,quantity,note"] + [f"{i:06d},名{i},SSE,watchlist,," for i in range(31)]
            f.write_text("\n".join(rows) + "\n", encoding="utf-8")
            errs = sa.validate_watchlist(f)
            self.assertTrue(any("30" in e for e in errs))
            f.write_text(
                "code,name,market,type,quantity,note,list_id\n600000,甲,SSE,holding,,,A\n000001,乙,SZSE,watchlist,,,B\n",
                encoding="utf-8",
            )
            self.assertTrue(any("1份名单" in e for e in sa.validate_watchlist(f)))

    def test_three_lines_must_see_and_threshold(self):
        with tempfile.TemporaryDirectory() as d:
            db = str(Path(d) / "r.db")
            prev = self._close(
                [
                    {
                        "code": "600519",
                        "name": "贵州茅台",
                        "type": "holding",
                        "announcements": [
                            {"title": "旧公告", "published_at": "2026-11-20", "url": "https://example.com/old", "verified": True}
                        ],
                    },
                    {
                        "code": "600036",
                        "name": "招商银行",
                        "type": "holding",
                        "risk_facts": [
                            {"fact": "诉讼仍有效", "active": True, "as_of": "2026-11-20", "source_url": "https://example.com/risk", "verified": True}
                        ],
                    },
                ]
            )
            sa.report_diff(prev, db, save=True)
            cur = self._close(
                [
                    {
                        "code": "600000",
                        "name": "浦发银行",
                        "type": "holding",
                        "announcements": [
                            {
                                "title": "回购进展",
                                "published_at": "2026-11-25 08:10",
                                "summary": "累计回购金额",
                                "url": "https://example.com/new",
                                "verified": True,
                            }
                        ],
                        "quote": _q(10.2, 1.2, url="https://example.com/q1"),
                    },
                    {
                        "code": "300308",
                        "name": "中际旭创",
                        "type": "watchlist",
                        "quote": _q(100, 7.8, url="https://example.com/q2"),
                    },
                    {
                        "code": "000001",
                        "name": "自选甲",
                        "type": "watchlist",
                        "quote": _q(9, 4.9, url="https://example.com/q3"),
                    },
                    {
                        "code": "600519",
                        "name": "贵州茅台",
                        "type": "holding",
                        "quote": _q(1400, 0.4, url="https://example.com/q4"),
                    },
                    {
                        "code": "600036",
                        "name": "招商银行",
                        "type": "holding",
                        "risk_facts": [
                            {"fact": "诉讼仍有效", "active": True, "as_of": "2026-11-25", "source_url": "https://example.com/risk", "verified": True}
                        ],
                        "quote": _q(40, 0.2, url="https://example.com/q5"),
                    },
                    {
                        "code": "601398",
                        "name": "工商银行",
                        "type": "holding",
                        "quote": _q(5, 5, url="https://example.com/q6"),
                    },
                ]
            )
            diff = sa.report_diff(cur, db, save=False)
            brief = sa.build_brief(cur, diff, db)
            self.assertTrue(brief["comparable"])
            self.assertTrue(brief["delta"][0]["text"].startswith("1。"))
            self.assertIn("浦发银行", brief["delta"][0]["text"])
            self.assertIn("不等于", brief["delta"][2]["text"])
            codes = [m["code"] for m in brief["must_see"]]
            self.assertEqual(codes[0], "600000")
            self.assertIn("300308", codes)
            self.assertIn("601398", codes)
            self.assertNotIn("600519", codes)
            self.assertNotIn("000001", codes)
            self.assertLessEqual(len(brief["must_see"]), 3)
            by = {r["code"]: r for r in brief["rows"]}
            self.assertEqual(by["300308"]["status"], "今日异动")
            self.assertEqual(by["000001"]["status"], "无变化")
            self.assertEqual(by["601398"]["status"], "今日异动")
            self.assertEqual(by["600036"]["status"], "持续事项")
            self.assertIn("不等于结束", by["600519"]["sentence"])
            # holding move outranks a larger watchlist move when both would qualify; here 4.9% does not qualify
            self.assertLess(codes.index("601398"), codes.index("300308"))
            md = sa.render(cur, diff, db)
            self.assertIn("今日只需看", md)
            self.assertIn("可信度", md)
            self.assertIn("三行变化", md)
            self.assertLess(md.index("三行变化"), md.index("你的名单"))
            self.assertLess(md.index("你的名单"), md.index("市场背景"))

    def test_first_run_is_baseline_not_new(self):
        data = self._close(
            [
                {
                    "code": "600000",
                    "name": "浦发银行",
                    "type": "holding",
                    "announcements": [
                        {"title": "回购进展", "published_at": "2026-11-25", "summary": "事实", "url": "https://example.com/a", "verified": True}
                    ],
                }
            ]
        )
        brief = sa.build_brief(data, None, None)
        self.assertFalse(brief["comparable"])
        self.assertIn("基线", brief["delta"][0]["text"])
        self.assertNotIn("1。", brief["delta"][0]["text"])
        self.assertEqual(brief["rows"][0]["status"], "本次公告")
        self.assertEqual(brief["must_see"][0]["code"], "600000")

    def test_limit_word_and_negative_move_and_stale(self):
        data = self._close(
            [
                {"code": "1", "name": "甲", "type": "watchlist", "quote": {**_q(1, "涨停"), "change_pct": "涨停"}},
                {"code": "2", "name": "乙", "type": "holding", "quote": _q(2, -5)},
                {
                    "code": "3",
                    "name": "丙",
                    "type": "holding",
                    "quote": {"close": 8, "change_pct": 9, "as_of": "2026-11-24 15:00", "source_url": "https://example.com/stale", "verified": True},
                },
            ]
        )
        brief = sa.build_brief(data, {"comparable": True, "new": [], "unchanged": [], "not_in_current": []}, None)
        by = {r["code"]: r for r in brief["rows"]}
        self.assertEqual(by["1"]["status"], "今日异动")
        self.assertEqual(by["2"]["status"], "今日异动")
        self.assertNotEqual(by["3"]["status"], "今日异动")
        self.assertNotIn("9", by["3"]["sentence"])

    def test_followup_stays_inside_dossier(self):
        data = self._close(
            [
                {
                    "code": "600000",
                    "name": "浦发银行",
                    "type": "holding",
                    "announcements": [
                        {"title": "回购进展", "published_at": "2026-11-25", "summary": "累计回购", "url": "https://example.com/new", "verified": True}
                    ],
                }
            ]
        )
        brief = sa.build_brief(data, None, None)
        big = sa.answer_followup("这算大事吗，要不要买入", brief, code="600000")
        self.assertIn("不能判断", big)
        self.assertIsNone(sa.FORBIDDEN.search(big))
        src = sa.answer_followup("来源在哪", brief, code="600000")
        self.assertIn("https://example.com/new", src)
        miss = sa.answer_followup("明天怎么样", brief, code="600000")
        self.assertIn("对不上", miss)
        named = sa.answer_followup("浦发银行和上一份比多了什么", brief)
        self.assertIn("基线", named)
        self.assertIn("名称或代码", sa.answer_followup("来源在哪", brief))

    def test_recent_three_and_lhb_seats_hidden(self):
        with tempfile.TemporaryDirectory() as d:
            db = str(Path(d) / "e.db")
            events = []
            for i, day in enumerate(("2026-09-01", "2026-10-01", "2026-11-01", "2026-11-20")):
                events.append(
                    {
                        "code": "600000",
                        "name": "浦发银行",
                        "event_type": "回购",
                        "subject": "回购股份",
                        "title": f"第{i}次",
                        "url": f"https://example.com/h{i}",
                        "verified": True,
                        "published_at": day,
                    }
                )
            sa.track_events(events, db)
            data = self._close(
                [
                    {
                        "code": "600000",
                        "name": "浦发银行",
                        "type": "holding",
                        "announcements": [
                            {"title": "第3次", "published_at": "2026-11-20", "summary": "进展", "url": "https://example.com/h3", "verified": True}
                        ],
                        "dragon_tiger": [
                            {
                                "reason": "日收盘价涨幅达7%",
                                "seats_summary": "席位明细不应出现XYZ",
                                "net_amount": "1亿元",
                                "as_of": "2026-11-25",
                                "source_url": "https://example.com/lhb",
                                "verified": True,
                            }
                        ],
                    }
                ]
            )
            brief = sa.build_brief(data, {"comparable": True, "new": [], "unchanged": [], "not_in_current": []}, db)
            self.assertEqual(len(brief["rows"][0]["recent"]), 3)
            self.assertEqual(brief["rows"][0]["recent"][0]["title"], "第3次")
            blob = json.dumps(brief, ensure_ascii=False)
            self.assertNotIn("席位明细不应出现XYZ", blob)
            self.assertNotIn("1亿元", blob)
            md = sa.render(data, {"comparable": True, "new": [], "unchanged": [], "not_in_current": []}, db)
            self.assertNotIn("席位明细不应出现XYZ", md)
            html = sa.render_brief_html(brief)
            self.assertIn("viewport", html)
            self.assertIn("和上一份比", html)
            self.assertNotIn("script src=", html)
            self.assertNotIn("席位明细不应出现XYZ", html)

    def test_credibility_counts_conflict_and_missing(self):
        data = self._close(
            [{"code": "300750", "name": "宁德时代", "type": "holding", "quote": {"close": 1, "change_pct": 1, "as_of": "2026-11-24", "source_url": "https://example.com/q", "verified": True}}],
            consistency_records=[
                {"fact_key": "300750:营业收入", "code": "300750", "source": "A", "value": "100", "unit": "亿元", "url": "https://example.com/a", "verified": True},
                {"fact_key": "300750:营业收入", "code": "300750", "source": "B", "value": "90", "unit": "亿元", "url": "https://example.com/b", "verified": True},
            ],
            missing_items=["成交额未取得"],
        )
        brief = sa.build_brief(data, None, None)
        cred = brief["credibility"]
        self.assertGreaterEqual(cred["missing"], 1)
        self.assertEqual(cred["conflicts"], 1)
        self.assertIn("成交额未取得", cred["missing_labels"])
        conflict = sa.answer_followup("哪个数对不上", brief, code="300750")
        self.assertIn("来源冲突待核实", conflict)
        self.assertIn("不把任何一个当成唯一答案", conflict)

    def test_pre_market_skips_a_share_move(self):
        data = {
            "report_type": "pre_market",
            "report_date": "2026-11-25",
            "market_open_day": True,
            "stocks": [
                {"code": "600000", "name": "浦发银行", "type": "holding", "market": "SSE", "quote": _q(10, 8)},
                {"code": "00700", "name": "腾讯控股", "type": "holding", "market": "HKEX", "quote": {**_q(300, -6.2), "as_of": "2026-11-25 05:00"}},
            ],
        }
        brief = sa.build_brief(data, {"comparable": True, "new": [], "unchanged": [], "not_in_current": []}, None)
        by = {r["code"]: r for r in brief["rows"]}
        self.assertNotEqual(by["600000"]["status"], "今日异动")
        self.assertEqual(by["00700"]["status"], "隔夜变动")
        self.assertEqual(brief["market_lines"], [])

    def test_render_refuses_over_cap(self):
        stocks = [{"code": f"{i:06d}", "name": f"名{i}", "type": "watchlist"} for i in range(31)]
        with self.assertRaises(ValueError):
            sa.render(self._close(stocks))


if __name__ == "__main__":
    unittest.main()
