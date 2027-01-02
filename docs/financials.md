# 财报与融资

[线上面板](https://ripvanmickey.github.io/ai-credit-monitor/financials/)、[检查记录 JSON](https://ripvanmickey.github.io/ai-credit-monitor/financials/checks.json) 和[全部现金流 CSV](https://ripvanmickey.github.io/ai-credit-monitor/financials/cash-flows.csv) 使用同一份[财报快照](../ui/financials.json)。例如，可用 [?company=SFTBY](https://ripvanmickey.github.io/ai-credit-monitor/financials/?company=SFTBY) 直接查看软银集团。

## 自动更新

[网站现有的发布任务](../.github/workflows/pages.yml)每天 11:15 UTC（北京时间 19:15）检查一次，另随纽约时间周一至周五 17:37、20:37、23:37 的收盘任务再查。GitHub 排队可能导致延迟。需要提前检查时，可在 [Actions](https://github.com/ripvanmickey/ai-credit-monitor/actions/workflows/pages.yml) 的 Run workflow 中勾选 `refresh_financials`。

展开“财报检查”，可区分本次访问的渠道和当前数字的原始文件。检查日期采用 UTC。使用申报索引核查时，检查记录的 `indexUrl` 字段和页面链接指向当次成功访问的索引。发现新季度或以正式文件替代业绩稿时，程序校验后保存快照、重算单季和近四季指标、生成 CSV 并发布网站。未发现新文件时只更新检查记录，同一天重复执行不会增加重复季度。

| 状态 | 含义 |
| --- | --- |
| 已检查 | 有效来源已检查，已收录的报告没有变化 |
| 已更新 | 该公司当天已有报告通过校验并更新 |
| 需复核 | 发现修订、缺季、口径冲突或无法验证的数据，保留原值 |
| 来源不可用 | 本次无法访问有效来源，保留上次成功日期和原值 |

## 覆盖与来源

[来源清单](../ui/financial-sources.json)和首页公司名单逐项匹配。采集和构建都校验范围。14 家适用 10-Q、10-K 的公司先查 [SEC EDGAR](https://www.sec.gov/edgar/search/)，按发行人、报告期、文件编号和合并口径读取内联 XBRL 或 Company Facts。可在仓库变量 `SEC_USER_AGENT` 指定维护人联系信息。遇到 SEC 拒绝访问或限流会停止请求相应主机，改查其他已登记的公开渠道。

| 公司 | 其他采集渠道 |
| --- | --- |
| MSFT、GOOGL、AMZN、META、ORCL、CRWV、NVDA | 公司发布的业绩报表、新闻稿或 PDF |
| AMD、INTC、EQIX、IREN | 公司投资者关系网站提供的 SEC 文件和内联 XBRL |
| AVGO、SPCX | Broadcom 通过 PR Newswire 发布的业绩表、SpaceX 投资者关系网站的业绩稿或签署文件 |
| DLR | 先匹配 SEC 文件索引，再读取完整财报副本中的 XBRL。只接受原始披露精度 |
| SFTBY | [SoftBank Group 英文 IFRS 报告](https://group.softbank/en/ir/financials/financial_reports)，按日本财年起始年标记 |
| NBIS | [Nebius 投资者关系网站](https://nebius.com/investor-hub)的季度及全年业绩 PDF，按持续经营口径处理 |

对于清单中设有 `archive` 的 12 家公司，直接来源不可用或只收录了业绩稿时，还可通过 [DataKnobs 的申报索引](https://stocks-agent.dataknobs.com/sec-filings/DLR) 定位文件。索引不可用、格式不匹配或落后时，另查 [Fundamental Finance](https://fundamentalfinance.com/companies/DLR)。索引仅用于定位申报文件，金额读取自 [CompaniesMarketCap.com 保存的完整披露副本](https://companiesmarketcap.com/digital-realty/sec-reports-10q/0001104659-26-120710/)。文件编号、CIK、表格类型、期间和币种均须匹配。只读取报表内联 XBRL 原数。页面同时链接 SEC 原件和所用副本，CSV 在 `filing_copies` 列保留副本链接。已有正式报表不会被业绩稿覆盖。业绩稿升级为正式报表时，累计收入、经营现金流、资本开支以及期末现金、总资产、权益须一致。

## 口径和校验

- 页面按十亿列示，CSV 按百万列示。软银集团使用日元，其余公司使用美元。金额按币种分组排序。集团合并数据包括非 AI 业务。
- 财年首季使用累计值，其后按相邻累计值相减，第四季用全年减前三季度累计。52 或 53 周财年保留实际期末日。近四季只合计连续四季，年末须与全年披露相符。金额同比为差额，占比同比为百分点。采用后续报告中的比较列时标明原文件，不能据此推断历史时点已经获得这些数据。
- 经营现金流保留正负号。现金资本开支按购建资产的现金流出绝对额列示，具体取项见各公司面板。自由现金流为经营现金流减现金资本开支。经营现金流不为正时省略资本开支占比。压力情景固定资本开支，按经营现金流绝对值的指定比例降低经营现金流。
- 资产与负债、权益合计须相符，单列可赎回权益时一并核对。有可核实的现金流量表期末余额和受限现金明细时进行现金勾稽。缺失项不填零。Oracle 的约数按披露精度允许最多 5000 万美元差额。
- 债务到期表单独标注范围和报告日。仅在识别出完整分档、尾期和独立合计且校验通过时自动更新，否则保留上次核实的表和日期。首期可能仅含财年剩余时间。亚马逊本息合计不做本金再融资模拟。没有完整表时省略试算。新融资、偿还和汇率变动不会回填到旧表。模拟值不参与风险评分。
- 自动采集只更新通过检查的公司。出现异常时可查 Actions 日志和原文件，重点核对币种、累计期间、重述及表格结构。更正解析规则后先运行离线测试和联网回放。

## 芯片公司应收账款

[周期监测](https://ripvanmickey.github.io/ai-credit-monitor/cycle/#chip-dso)沿用原有的 NVDA、AMD、AVGO、INTC 和 MRVL 五家公司。Marvell 仅在此处作为同行。主面板的 16 家监测名单保持不变。

SEC Company Facts 无法访问或落后时，改用完整报告的合并 XBRL。AMD、英特尔和 [Marvell](https://investor.marvell.com/sec-filings/quarterly-reports) 从公司投资者关系网站核对，英伟达和博通从归档的申报文件核对。取最近一次核实的期末应收作为下季期初余额，按真实季度天数计算平均及期末两种 DSO。仅有全年收入时减去连续的前三季收入。损益表、应收余额或期间有冲突时保留历史值并显示复核提示。公司直接披露的 DSO 仍单独记录。

## 本地验证

按仓库 README 准备源码和依赖，使用 Node 24、Python 3.12。在仓库根目录执行。回放只在内存中撤掉每家公司最后一期，重新联网采集，并对照收入、经营现金流、资本开支和期末现金。若源站已发布更新的季度，应先运行刷新再回放。

```sh
python3 -m venv /tmp/credit-reports
. /tmp/credit-reports/bin/activate
python -m pip install -r scripts/requirements-financials.txt
python scripts/test-report-refresh.py
python scripts/refresh-financials.py
python scripts/refresh-chip-financials.py
python scripts/replay-financials.py
node scripts/close-snapshot.mjs apply
node scripts/build-pages.mjs
node scripts/test-financials.mjs
```

## 分析方法

采用 Anthropic Financial Services 的 [earnings-analysis](https://github.com/anthropics/financial-services/blob/18162e3e891fc005e5e44523e392e73a1a202da8/plugins/vertical-plugins/equity-research/skills/earnings-analysis/SKILL.md)、[model-update](https://github.com/anthropics/financial-services/blob/18162e3e891fc005e5e44523e392e73a1a202da8/plugins/vertical-plugins/equity-research/skills/model-update/SKILL.md) 和 [3-statement-model](https://github.com/anthropics/financial-services/blob/18162e3e891fc005e5e44523e392e73a1a202da8/plugins/vertical-plugins/financial-analysis/skills/3-statement-model/SKILL.md) 中适用于网站的逐项引用、变化拆解、报表勾稽和情景敏感性方法。所有数字由披露文件及可复算的公式产生。页面不连接模型服务，不生成一致预期、评级或违约概率。
