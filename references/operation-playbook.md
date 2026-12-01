# 操作手册（V3.0）

## 每次任务
1. 核对交易日。休市就停止，不写交易简报。
2. `python scripts/stock_assistant.py validate-watchlist config/watchlist.csv`。失败则停止。
3. 采集名单内事实。缺的写入 `missing_items`，不要补数。
4. 已核验公告先 `track-events`，再渲染。否则「最近三次」只有这一次。
5. `python scripts/stock_assistant.py render input.json reports/YYYY-MM-DD/closing.md --html reports/YYYY-MM-DD/closing.html --db data/intelligence.db`
6. 追问只用 `answer`，读它打印的那一句。
7. 通知只有平台返回成功才记「已发送」。

## 文件
`reports/YYYY-MM-DD/pre_market.md`、`midday.md`、`closing.md`，同名 `.html` 和 `.brief.json`。
旧报告留着，不覆盖。比较基线在 `data/intelligence.db`，按报告类型分开。

## 失败
- 公告源打不开：写「未取得」，不能写「无公告」。
- 行情日期不对：该行情作废，不能拿来标「今日异动」。
- 数字冲突：并列，不平均、不挑一个。
- 计划任务没跑：记失败，不补一份看起来像跑过的报告。
- 输出里出现买卖、目标价、涨跌预测：停止发布。

## 定义
「未取得」不是「没有发生」。「本次没再出现」不是「事项结束」。「脚本通过」只说明格式过了，不证明来源为真。
异动阈值是绝对值 5 个百分点，或来源写明涨停/跌停。它只决定芯片，不是建议。
