# 美国金融数据清单：FRED + SEC EDGAR

目标：下面列出的每一项都要在 `src/tools/` 里接入。
状态：⬜ 未做　✅ 已完成

核对来源（2026-11-25）：
- FRED API 文档：https://fred.stlouisfed.org/docs/api/fred/
- SEC EDGAR API 文档：https://www.sec.gov/search-filings/edgar-application-programming-interfaces

---

## 一、FRED（美联储圣路易斯分行）

- 文件：`src/tools/fred.py`
- 认证：`.env` 的 `FRED_API_KEY`（免费）
- 基础网址：`https://api.stlouisfed.org/`
- 限制：每分钟约 120 次请求

### 能拿到什么美国数据

FRED 收录了超过 80 万条时间序列，来自 100 多个机构（美联储、劳工统计局 BLS、经济分析局 BEA、人口普查局、财政部等）：

| 领域 | 例子（series_id） |
|---|---|
| 利率 | FEDFUNDS 联邦基金利率、DGS2/DGS10/DGS30 国债收益率、MORTGAGE30US 30 年房贷利率、SOFR |
| 通胀 | CPIAUCSL CPI、CPILFESL 核心 CPI、PCEPI PCE、PCEPILFE 核心 PCE、T10YIE 通胀预期 |
| 就业 | UNRATE 失业率、PAYEMS 非农就业、ICSA 初领失业金、JTSJOL 职位空缺 |
| 经济产出 | GDP、GDPC1 实际 GDP、INDPRO 工业生产、RSAFS 零售销售 |
| 货币与银行 | M2SL 货币供应、WALCL 美联储资产负债表、TOTRESNS 银行准备金 |
| 风险与市场 | VIXCLS 波动率指数、BAMLH0A0HYM2 高收益债利差、T10Y2Y 利差（衰退指标）、SP500 |
| 房地产 | CSUSHPINSA 房价指数、HOUST 新屋开工 |
| 汇率 | DEXUSEU 美元兑欧元、DTWEXBGS 美元指数 |
| 地区数据 | 各州、各郡的失业率、收入、人口（GeoFRED） |

### 1. Series（时间序列）：10 个接口

| 状态 | 接口 | 用途 | 建议工具名 |
|---|---|---|---|
| ✅ | `fred/series/observations` | 拿序列的数据点（核心） | `get_fred_series` |
| ⬜ | `fred/series` | 序列的元数据：标题、单位、频率、季调 | `get_series_info` |
| ⬜ | `fred/series/search` | 用关键词搜索序列 | `search_series` |
| ⬜ | `fred/series/categories` | 序列属于哪些分类 | `get_series_categories` |
| ⬜ | `fred/series/release` | 序列属于哪个发布 | `get_series_release` |
| ⬜ | `fred/series/tags` | 序列的标签 | `get_series_tags` |
| ⬜ | `fred/series/updates` | 最近更新过的序列 | `get_series_updates` |
| ⬜ | `fred/series/vintagedates` | 序列历次修订的日期 | `get_series_vintage_dates` |
| ⬜ | `fred/series/search/tags` | 搜索结果相关的标签 | `get_series_search_tags` |
| ⬜ | `fred/series/search/related_tags` | 搜索结果的关联标签 | `get_series_search_related_tags` |

### 2. Categories（分类树）：6 个接口

| 状态 | 接口 | 用途 | 建议工具名 |
|---|---|---|---|
| ⬜ | `fred/category` | 某个分类的信息 | `get_category` |
| ⬜ | `fred/category/children` | 子分类（浏览分类树） | `get_category_children` |
| ⬜ | `fred/category/related` | 相关分类 | `get_category_related` |
| ⬜ | `fred/category/series` | 分类底下的所有序列 | `get_category_series` |
| ⬜ | `fred/category/tags` | 分类的标签 | `get_category_tags` |
| ⬜ | `fred/category/related_tags` | 分类的关联标签 | `get_category_related_tags` |

### 3. Releases（数据发布）：9 个接口

| 状态 | 接口 | 用途 | 建议工具名 |
|---|---|---|---|
| ⬜ | `fred/releases` | 所有数据发布（例如 CPI、就业报告） | `list_releases` |
| ⬜ | `fred/releases/dates` | 所有发布的日期（经济日历） | `get_releases_dates` |
| ⬜ | `fred/release` | 某个发布的信息 | `get_release` |
| ⬜ | `fred/release/dates` | 某个发布的历次和预定日期 | `get_release_dates` |
| ⬜ | `fred/release/series` | 某个发布包含的序列 | `get_release_series` |
| ⬜ | `fred/release/sources` | 某个发布的来源机构 | `get_release_sources` |
| ⬜ | `fred/release/tags` | 某个发布的标签 | `get_release_tags` |
| ⬜ | `fred/release/related_tags` | 某个发布的关联标签 | `get_release_related_tags` |
| ⬜ | `fred/release/tables` | 发布的表格结构（例如 GDP 的组成项） | `get_release_tables` |

### 4. Sources（来源机构）：3 个接口

| 状态 | 接口 | 用途 | 建议工具名 |
|---|---|---|---|
| ⬜ | `fred/sources` | 所有来源机构 | `list_sources` |
| ⬜ | `fred/source` | 某个来源机构的信息 | `get_source` |
| ⬜ | `fred/source/releases` | 某个机构的所有发布 | `get_source_releases` |

### 5. Tags（标签）：3 个接口

| 状态 | 接口 | 用途 | 建议工具名 |
|---|---|---|---|
| ⬜ | `fred/tags` | 所有标签 | `list_tags` |
| ⬜ | `fred/related_tags` | 关联标签 | `get_related_tags` |
| ⬜ | `fred/tags/series` | 符合标签组合的序列 | `get_tags_series` |

### 6. FRED API v2：1 个接口

| 状态 | 接口 | 用途 | 建议工具名 |
|---|---|---|---|
| ⬜ | `fred/v2/release/observations` | 一次拿整个发布所有序列的数据（批量） | `get_release_observations` |

### 7. GeoFRED（地区数据）：4 个接口

| 状态 | 接口 | 用途 | 建议工具名 |
|---|---|---|---|
| ⬜ | `geofred/series/group` | 序列的地区分组信息 | `get_geo_series_group` |
| ⬜ | `geofred/series/data` | 某序列在各地区的数据 | `get_geo_series_data` |
| ⬜ | `geofred/regional/data` | 按地区类型拿数据（州、郡、都会区） | `get_geo_regional_data` |
| ⬜ | `geofred/shapes/file` | 地图边界（GeoJSON） | `get_geo_shapes` |

**FRED 合计：36 个接口，已完成 1 个。**

> ALFRED（历史版本数据）不是另外的接口：在上面各接口加 `realtime_start` / `realtime_end` 参数就能查。

---

## 二、SEC EDGAR（美国证券交易委员会）

- 文件：`src/tools/sec.py`（待建）
- 认证：不需要 key，但每个请求都必须带 `User-Agent`（`.env` 的 `SEC_USER_AGENT`，例如 `名字 邮箱`）
- 限制：每秒最多 10 次请求，超过会被暂时封锁
- 公司识别：SEC 用 CIK（10 位数字，不足补 0），不用 ticker，所以需要先转换

### 能拿到什么美国数据

所有在美国公开上市公司、基金、内部人、机构投资者的申报资料：

| 领域 | 例子 |
|---|---|
| 财务报表 | 营收、净利、EPS、资产、负债、现金流（XBRL 结构化数据） |
| 定期报告 | 10-K 年报、10-Q 季报、20-F 外国公司年报 |
| 重大事件 | 8-K（财报公布、并购、高管变动、破产等） |
| 内部人交易 | Form 3、4、5（董事和高管买卖自家股票） |
| 机构持仓 | 13F（管理资产超过 1 亿美元的机构，每季持股） |
| 大股东 | 13D、13G（持股超过 5%） |
| 新股与融资 | S-1、424B、Form D（私募）、Reg A |
| 基金 | N-PORT 持仓、N-CEN、货币市场基金 N-MFP |
| 代理投票 | DEF 14A（高管薪酬、股东大会议案） |

### 1. 官方 JSON API（data.sec.gov）：4 个接口

| 状态 | 接口 | 用途 | 建议工具名 |
|---|---|---|---|
| ⬜ | `data.sec.gov/submissions/CIK##########.json` | 公司资料和全部申报历史（任何表格类型） | `list_filings` |
| ⬜ | `data.sec.gov/api/xbrl/companyfacts/CIK##########.json` | 公司所有财务数字（全部 XBRL 科目） | `get_company_facts` |
| ⬜ | `data.sec.gov/api/xbrl/companyconcept/CIK##########/{taxonomy}/{tag}.json` | 公司单一财务科目的历史（例如营收） | `get_company_concept` |
| ⬜ | `data.sec.gov/api/xbrl/frames/{taxonomy}/{tag}/{unit}/{period}.json` | 同一期间所有公司的同一科目（横向比较） | `get_frames` |

### 2. 公司代码对照：3 个文件

| 状态 | 来源 | 用途 | 建议工具名 |
|---|---|---|---|
| ⬜ | `www.sec.gov/files/company_tickers.json` | ticker ↔ CIK ↔ 公司名 | `lookup_company`（内部也用来转换 CIK） |
| ⬜ | `www.sec.gov/files/company_tickers_exchange.json` | 加上交易所（NYSE、Nasdaq） | 合并进 `lookup_company` |
| ⬜ | `www.sec.gov/files/company_tickers_mf.json` | 共同基金代码 | `lookup_fund` |

### 3. 全文搜索：1 个接口

| 状态 | 来源 | 用途 | 建议工具名 |
|---|---|---|---|
| ⬜ | `efts.sec.gov/LATEST/search-index` | 用关键词搜索 2001 年以来所有申报文件的内文 | `search_filings_text` |

### 4. 申报文件内容（Archives）：3 类

| 状态 | 来源 | 用途 | 建议工具名 |
|---|---|---|---|
| ⬜ | `www.sec.gov/Archives/edgar/data/{CIK}/{accession}/` 的 index | 某次申报包含哪些文件 | `get_filing_index` |
| ⬜ | 申报的主文件（HTML / TXT） | 读 10-K、8-K 的正文，例如风险因素、MD&A | `read_filing_document` |
| ⬜ | Form 4、13F 的 XML 附件 | 解析内部人交易、机构持仓明细 | `get_insider_transactions`、`get_institutional_holdings` |

### 5. 索引与即时更新：3 类

| 状态 | 来源 | 用途 | 建议工具名 |
|---|---|---|---|
| ⬜ | `Archives/edgar/full-index/{年}/QTR{n}/` | 每季所有申报的总目录 | `get_quarterly_index` |
| ⬜ | `Archives/edgar/daily-index/` | 每日所有申报的目录 | `get_daily_index` |
| ⬜ | `www.sec.gov/cgi-bin/browse-edgar?action=getcurrent`（RSS / Atom） | 最新申报的即时清单 | `get_latest_filings` |

### 6. 批量下载：2 个压缩包

| 状态 | 来源 | 用途 | 处理方式 |
|---|---|---|---|
| ⬜ | `Archives/edgar/daily-index/bulkdata/submissions.zip` | 所有公司的 submissions，每晚更新 | 离线下载到本地，再写工具查本地数据 |
| ⬜ | `Archives/edgar/daily-index/xbrl/companyfacts.zip` | 所有公司的 companyfacts，每晚更新 | 同上 |

### 7. SEC 整理好的数据集（sec.gov/dera/data）

| 状态 | 数据集 | 内容 | 处理方式 |
|---|---|---|---|
| ⬜ | Financial Statement Data Sets | 所有公司财报数字，每季一包 | 离线下载 |
| ⬜ | Financial Statement and Notes | 加上财报附注 | 离线下载 |
| ⬜ | Form 13F Data Sets | 机构持仓 | 离线下载 |
| ⬜ | Insider Transactions Data Sets | Form 3/4/5 汇总 | 离线下载 |
| ⬜ | Form D Data Sets | 私募发行 | 离线下载 |
| ⬜ | Regulation A Data Sets | 小型公开发行 | 离线下载 |
| ⬜ | Form N-PORT Data Sets | 基金持仓 | 离线下载 |
| ⬜ | Money Market Fund (N-MFP) Data Sets | 货币市场基金 | 离线下载 |
| ⬜ | Fails-to-Deliver Data | 未交收股票 | 离线下载 |

**SEC 合计：4 个官方 API + 15 类辅助来源 + 9 个数据集，全部未做。**

---

## 三、实作注意事项

1. **工具数量**：全部做完会有 60 个以上的函数。一次把几十个工具交给模型，它很容易选错，而且每次请求都要付 schema 的 token 钱。之后要决定是全部直接交给模型，还是把相近的接口合并成少数几个工具（例如一个 `fred_category` 工具，用参数选 children / series / tags）。
2. **批量数据**：第 6、7 类每个都是数百 MB 到数 GB，不适合在对话中即时下载，要先离线下载到本地，再写查询本地数据的工具。
3. **SEC 限速**：所有 SEC 请求都要经过同一个函数，统一加上 `User-Agent` 并控制每秒次数。
4. **长文本**：10-K 全文有几十万字，不能整份交给模型，要先截取需要的章节（第 6 步上下文管理会处理）。
