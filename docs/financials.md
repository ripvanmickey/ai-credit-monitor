# 财报与融资

[线上面板](https://ripvanmickey.github.io/ai-credit-monitor/financials/)和[现金流 CSV](https://ripvanmickey.github.io/ai-credit-monitor/financials/cash-flows.csv)由同一个版本的 [财报快照](../ui/financials.json) 生成。可在面板地址后加 `?company=CRWV` 指定公司。

### 数据口径

所有原始金额统一用百万美元。现金资本开支记录购建物业及设备、固定资产新增或现金流量表资本开支行的流出绝对额。经营现金流保留原符号。亚马逊采用购置总额，Meta 不追加扣除融资租赁本金，CoreWeave 包含资本化自用软件。Alphabet、Microsoft、Amazon 为集团口径，不能将这些金额全部归因于 AI 或云业务。

按公司的财政年度计算单季值。首季使用累计值，第二、三季使用累计差值，第四季使用全年减前三季度累计数。不同文件可能采用不同显示精度，CoreWeave 的部分早期 10-Q 以千美元披露。近四季滚动合计只覆盖连续四个季度。金额同比用本期减上年同期，占比同比使用百分点。负数或零经营现金流不计算资本开支占比。现金流情景维持资本开支不变，经营现金流按其绝对值的指定比例减少。

债务表单独记录文件日期和范围。前五档按该公司财年列示，期中报告第一档为该财年剩余部分。最后一档包含其后全部年度。亚马逊的本息合计不参与本金再融资模拟。报表日之后的偿还、融资、赎回及汇率变化不回填到旧表。未把模拟值加入周期评分或交易策略。

### 新财报核验流程

1. 在 [SEC EDGAR](https://www.sec.gov/edgar/search/) 检查最新 10-Q、10-K 和修订文件。为发行人登记报告期末、表格类型、提交日期与 SEC 原文链接。原始文件列在 `reports`，以期末日为键。
2. 从合并损益表及现金流量表提取本财年累计收入、经营现金流和现金资本开支，追加到 `ytd`。记录 `end` 与来源文件期末 `ref`。用后来文件的比较列补历史时保留真实来源，禁止把补录日期当作当时已知信息。重新核对同比基期、上期累计和重述差异。
3. 更新 `balance`。核对资产合计与负债加权益、现金流量表期末余额与资产负债表的现金及等价物加受限现金。仅在现金流量表包含受限现金时填入对应调节项。Oracle 在截至 2026-11-30 的附注中仅披露约 26 亿美元，容差为半个披露单位即 5000 万美元。其他精确披露的容差为零。
4. 逐项检查债务附注的本金或本息范围。核对分档合计，切勿把采购承诺或租赁义务当作借款。缺少新表时保留原表和原日期。完成全体核验后才更新 `reviewed`，行情刷新不会改变财报核验日期。
5. 按仓库 README 解压和安装后，使用 Node 24 运行下列检查。若校验未通过，保留上份已验证快照，核对单位、财年和口径。新增公司时同步更新 CDS 详情中的公司代码和图标。

```sh
node scripts/close-snapshot.mjs apply
node scripts/build-pages.mjs
node scripts/test-financials.mjs
python3 scripts/test-dtcc-archive.py
```

### 分析方法

采用 Anthropic Financial Services 的 [earnings-analysis](https://github.com/anthropics/financial-services/blob/18162e3e891fc005e5e44523e392e73a1a202da8/plugins/vertical-plugins/equity-research/skills/earnings-analysis/SKILL.md)、[model-update](https://github.com/anthropics/financial-services/blob/18162e3e891fc005e5e44523e392e73a1a202da8/plugins/vertical-plugins/equity-research/skills/model-update/SKILL.md) 和 [3-statement-model](https://github.com/anthropics/financial-services/blob/18162e3e891fc005e5e44523e392e73a1a202da8/plugins/vertical-plugins/financial-analysis/skills/3-statement-model/SKILL.md) 中适用于网站的逐项引用、变化拆解、报表勾稽和情景敏感性方法。所有数字由披露文件及可复算的公式产生。页面不连接模型服务，不生成一致预期、评级或违约概率。
