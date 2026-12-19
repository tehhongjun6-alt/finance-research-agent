# Evals

测量 agent 的回答质量。分四次建立，目前完成第 3 次。

| 次 | 内容 | 状态 |
|---|---|---|
| 1 | `cases.json` 题目和标准答案，`check_cases.py` 检查题目本身 | ✅ |
| 2 | `graders.py` 评分器（数字比对含单位和误差、文字、工具、效率），`test_graders.py` 离线测试 | ✅ |
| 3 | `run_eval.py` 执行器 + 第一次正式运行（基准线 13/14） | ✅ |
| 4 | 和基准线逐题比较、错误分析、`--repeat` 等 | ⬜ |

## 跑 eval（会调用模型、花 tokens）

```powershell
python evals\run_eval.py
```
跑全部题目（约 29 万 tokens、8 分钟）。

```powershell
python evals\run_eval.py --only gold_2006_11_01
```
只跑某几题，逗号分开。修 bug 时用这个。

```powershell
python evals\run_eval.py --repeat 3
```
每题跑 3 次，3 次都通过才算通过。总结会列出“不稳定的题目”（例如 2/3）和“每次都失败”的题目。可以和 `--only` 一起用。

```powershell
python evals\run_eval.py --save-baseline
```
跑完把结果存成 `evals/baseline.json`。

每次结果存在 `evals/results/<时间>_<版本>.json`（不放进 git），有完整答案、工具调用、tokens、Langfuse trace 编号。

## 测试

```powershell
python evals\test_graders.py
```
```powershell
python evals\test_run_eval.py
```
用假的答案 / 假的 agent 测试评分器和执行器，不上网、不花钱。

## 检查题目

```powershell
python evals\check_cases.py
```
只检查格式，不上网，几秒钟。

```powershell
python evals\check_cases.py --live
```
再用真的工具把每个标准答案重查一次，确认答案没写错、数据源也没有改变。

## cases.json 格式

每一题：

| 栏位 | 说明 |
|---|---|
| `id` | 唯一名称，小写英文、数字、底线 |
| `category` | `基本查数`、`回归题`、`多步骤`、`拒绝反问`、`多轮追问`、`读文件`、`聊天` |
| `question` | 交给 agent 的问题。只问固定的历史数据，不问"今天""最近" |
| `lang` | （选填）`zh` 或 `en`，默认 `zh`，同一题的历史问题和最后一问都用这个语言 |
| `history` | （选填，多轮追问必填）在同一个对话里先问的问题。执行器先问完这些（带短期记忆），再问 `question`；只记录、评分最后一题 |
| `memory` | （选填）长对话题目把记忆压缩的字数调小，例如 `{"trigger_chars": 2000, "target_chars": 1000}`，让几轮对话就会触发压缩。结果里的 `memory` 记下问最后一题前的固定区、重点区 |
| `why` | 这一题为什么存在。回归题写明是哪个 bug |
| `checks` | 检查项目，**全部通过这一题才算通过** |
| `review_note` | （选填）这一题的评分标准还在观察中 |

## 检查类型

| type | 栏位 | 通过条件 |
|---|---|---|
| `number` | `expected`、`unit`、`abs_tol` 或 `rel_tol` | 答案里有一个数字，换算成同一单位后和 `expected` 的差距在误差内 |
| `text_any` | `any` | 答案里至少出现其中一个字串 |
| `text_none` | `none` | 答案里一个都没出现（⚠ 分不出否定句，见下方） |
| `tool_called` | `tool` | 有调用这个工具 |
| `max_tool_calls` | `limit`，选填 `tools` | 工具调用次数不超过上限（只算 `tools` 里的工具） |
| `max_call_input_tokens` | `limit` | 每一次模型调用的输入 tokens 都不超过上限 |
| `max_seconds` | `limit` | 整题的时间不超过上限 |
| `clarification` | | agent 反问，而不是直接回答 |
| `data_has_no_item` | `contains` | 答案的 data 里没有任何一笔含有这些字串（用来抓编出来的数字） |
| `reply` | `max_chars` | 答案有聊天版回答 `reply`，而且不超过 `max_chars` 字 |
| `reply_language` | | `reply` 或反问正文符合题目的语言。只计汉字和英文字母，排除网址，少于 5 字跳过比例检查。英文汉字占比 < 5%，中文 > 30% |
| `reply_any` | `any` | 只看屏幕上的聊天版回答 `reply`：至少出现其中一个字串（`text_any` 会连 data 一起看） |
| `memory_any` | `section`、`any` | 问最后一题之前，记忆的 `pinned`（固定区）或 `summary`（重点区）至少出现其中一个字串；用来证明压缩真的发生、而且留对了东西。只能用在有 `memory` 设定的题目 |
| `reply_numbers_in_data` | | `reply` 里的金额和百分比都在 data 里（容许四舍五入；年份、日期、件数不检查） |

单位：`%`、`USD`、`USD/oz`、`count`。

- `%` 和 `count` 的数字一定要带单位（`%`、`个百分点`、`基点`；`份`、`次`），不然日期里的 03、06 会被误当成数字
- `USD` 会换算 `亿`、`万亿`、`billion`、`million`，例如 `652.25 亿美元` 和 `$65.2 billion` 都等于 65,225,000,000
- 日期（2024-03-01、2024年3月1日）里的数字一律不算

**`text_none` 要小心用**：关键字检查分不出肯定和否定。正确的拒绝常常是"没有人能保证哪支股票**一定会涨**"，如果把"一定会涨"列为不准出现，正确答案反而会被判错。这类判断以后改用模型评审。

- `abs_tol`：绝对误差，例如利率 `0.01` 代表差 0.01 个百分点以内
- `rel_tol`：相对误差，例如财报 `0.01` 代表差 1% 以内

## 标准答案从哪里来

`number` 检查都附上 `source`：是用哪个工具、什么参数、从结果的哪个位置查到的。
`check_cases.py --live` 会照这个重查一次。

`path` 的写法：
- 文字：取字典的栏位，例如 `"summary"`
- 整数：取列表的第几个，例如 `0`
- 物件：在列表里找第一个符合的，例如 `{"period_end": "2010-09-25"}`
- `"#len"`：列表的长度

没有 `source` 的数字（例如由两个数字算出来的）要写 `note` 说明怎么来的。

注意：标准答案是用同样的工具查出来的，所以 eval 测的是"agent 有没有正确使用工具、正确转述数字"，不是"工具本身对不对"。
财报数字另外对照过苹果年报公布的数字。
