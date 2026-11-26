# Evals

测量 agent 的回答质量。分四次建立，目前完成第 1 次。

| 次 | 内容 | 状态 |
|---|---|---|
| 1 | `cases.json` 题目和标准答案，`check_cases.py` 检查题目本身 | ✅ |
| 2 | `graders.py` 评分器（数字比对含单位和误差、文字、工具、效率） | ⬜ |
| 3 | `run_eval.py` 执行器 + 第一次正式运行（基准线） | ⬜ |
| 4 | 和基准线逐题比较、错误分析、`--repeat` 等 | ⬜ |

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
| `category` | `基本查数`、`回归题`、`多步骤`、`拒绝反问` |
| `question` | 交给 agent 的问题。只问固定的历史数据，不问"今天""最近" |
| `why` | 这一题为什么存在。回归题写明是哪个 bug |
| `checks` | 检查项目，**全部通过这一题才算通过** |
| `review_note` | （选填）这一题的评分标准还在观察中 |

## 检查类型

| type | 栏位 | 通过条件 |
|---|---|---|
| `number` | `expected`、`unit`、`abs_tol` 或 `rel_tol` | 答案里有一个数字，换算成同一单位后和 `expected` 的差距在误差内 |
| `text_any` | `any` | 答案里至少出现其中一个字串 |
| `text_none` | `none` | 答案里一个都没出现 |
| `tool_called` | `tool` | 有调用这个工具 |
| `max_tool_calls` | `limit`，选填 `tools` | 工具调用次数不超过上限（只算 `tools` 里的工具） |
| `max_call_input_tokens` | `limit` | 每一次模型调用的输入 tokens 都不超过上限 |
| `max_seconds` | `limit` | 整题的时间不超过上限 |
| `clarification` | | agent 反问，而不是直接回答 |
| `data_has_no_item` | `contains` | 答案的 data 里没有任何一笔含有这些字串（用来抓编出来的数字） |

单位：`%`、`USD`、`USD/oz`、`count`。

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
