"""Time-series downsampling: with too many points, switch to weekly, monthly, quarterly or yearly automatically. / 时间序列降频：数据点太多时，自动改成每周、每月、每季、每年。

Why: tool results go to the model whole, and are resent every round after that. / 为什么需要：工具结果会整份交给模型，而且之后每一轮都要重送。
Ten years of daily prices is about 2,800 rows; it once pushed one model call past 300k input tokens and 100 seconds.
十年的每日价格约 2,800 笔，曾经让一次模型调用的输入超过 30 万 tokens、跑了 100 秒。
"""
from datetime import date

# Max points per series given to the model: ten years of monthly data is about 130, enough to see the trend
MAX_POINTS = 150  # 一个序列最多交给模型几个点：十年月线约 130 个，够看走势

# (name, function mapping a "YYYY-MM-DD" date to its period), finest to coarsest / (名称, 把日期 "YYYY-MM-DD" 变成"属于哪一期"的函数)，由细到粗
PERIODS = [
    ("每周", lambda d: date.fromisoformat(d).isocalendar()[:2]),
    ("每月", lambda d: d[:7]),
    ("每季", lambda d: (d[:4], (int(d[5:7]) - 1) // 3)),
    ("每年", lambda d: d[:4]),
]


def keep_last(rows):
    """Default merge: keep only the last row of each period (period-end value)."""  # 默认合并方式：一期里只保留最后一笔（期末值）。
    return rows[-1]


def downsample(rows, merge=keep_last, max_points=MAX_POINTS):
    """rows must be sorted oldest to newest, each with a "date". / rows 要由旧到新排好、每笔有 "date"。

    Returns (downsampled rows, frequency name); frequency name is None if not downsampled. / 返回 (降频后的 rows, 频率名称)；没降频时频率名称是 None。
    Picks the finest frequency whose point count is within max_points. / 会选"点数不超过 max_points 的最细频率"。
    """
    if len(rows) <= max_points:
        return rows, None

    for label, period_of in PERIODS:
        groups = {}  # dict keeps insertion order, so the result is still oldest to newest / dict 会保持插入顺序，所以结果还是由旧到新
        for row in rows:
            groups.setdefault(period_of(row["date"]), []).append(row)
        if len(groups) <= max_points:
            return [merge(g) for g in groups.values()], label

    # Even yearly is too many (over 150 years): keep only the most recent part / 连年线都太多（超过 150 年），只留最近的部分
    merged = [merge(g) for g in groups.values()]
    return merged[-max_points:], "每年（只保留最近部分）"
