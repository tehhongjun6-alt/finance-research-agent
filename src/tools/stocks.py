"""Stock price tool: daily US stock prices from Twelve Data. / 个股股价工具：用 Twelve Data 查美股每日股价。

Get a free key at https://twelvedata.com/pricing (Basic free plan) and put it in .env as TWELVE_DATA_API_KEY.
免费 key 在 https://twelvedata.com/pricing 申请（Basic 免费方案），写进 .env 的 TWELVE_DATA_API_KEY。
The free plan has per-minute and per-day limits, so query each stock only once per question if possible. / 免费方案有每分钟和每天的次数限制，所以一个问题里同一只股票尽量只查一次。
"""
from datetime import date, timedelta

import requests

from config import TWELVE_DATA_API_KEY
from tools.downsample import downsample

TD_URL = "https://api.twelvedata.com/time_series"
# Twelve Data returns at most 5,000 rows at a time; beyond that it gives only the newest 5,000
TD_MAX_ROWS = 5000  # Twelve Data 一次最多给 5,000 笔，超过时只给最新的 5,000 笔
# Max number of chunks: 4 x 5,000 trading days is about 80 years, and it avoids using up the free quota
MAX_CHUNKS = 4      # 最多分几次拿：4 × 5,000 个交易日约 80 年，也避免用光免费额度


def td_get(params):
    if not TWELVE_DATA_API_KEY:
        raise RuntimeError("没有设置 TWELVE_DATA_API_KEY，查不了个股股价")
    params = {**params, "apikey": TWELVE_DATA_API_KEY}
    try:
        resp = requests.get(TD_URL, params=params, timeout=30)
    except requests.RequestException as e:
        # Network error messages include the full URL (with apikey); keep only the error type and cut the exception chain
        # 网络错误的信息会带完整网址（含 apikey），只留错误类型，并切断错误链
        raise RuntimeError(f"连不上 Twelve Data（{type(e).__name__}），请检查网络后再试") from None
    # No raise_for_status: its message includes the full URL, which would print the key / 不用 raise_for_status：它的错误信息会带出完整网址，等于把 key 印出来
    if resp.status_code == 401:
        raise RuntimeError("Twelve Data 的 key 无效，或这个股票不在你的方案范围内")
    if resp.status_code == 429:
        raise RuntimeError("超过 Twelve Data 免费额度，请稍后再试")
    if resp.status_code != 200:
        raise RuntimeError(f"Twelve Data 返回 {resp.status_code}")
    data = resp.json()

    # Twelve Data often returns 200 even on errors, with the error in the JSON / Twelve Data 出错时也常常是 200，错误写在 JSON 里
    if data.get("status") == "error":
        code = data.get("code")
        message = data.get("message", "")
        if code == 429:
            raise RuntimeError("超过 Twelve Data 免费额度，请稍后再试")
        if code == 400 and "symbol" in message.lower():
            raise RuntimeError("查不到这个股票代码，请确认 ticker 是否正确（例如 NVDA、AAPL）")
        raise RuntimeError(f"Twelve Data 拒绝了请求（{code}）：{message}")
    return data


def merge_candles(rows):
    """Merge one period's daily prices (e.g. a week or a month) into one candle: / 把一期（例如一周、一个月）的每日价格合并成一根：
    Open from the first day, close from the last, high and low from the period's extremes, volume summed. / 开盘取第一天，收盘取最后一天，最高最低取整期的极值，成交量加总。"""
    return {
        "date": rows[-1]["date"],
        "open": rows[0]["open"],
        "high": max(r["high"] for r in rows),
        "low": min(r["low"] for r in rows),
        "close": rows[-1]["close"],
        "volume": sum(r["volume"] for r in rows),
    }


def fetch_in_chunks(params, start_date):
    """Fetch in chunks when the range exceeds 5,000 trading days. / 期间超过 5,000 个交易日时分段拿。

    Past the cap Twelve Data returns only the newest 5,000 rows, so fetch newest to oldest: / Twelve Data 超过上限时只给最新的 5,000 笔，所以由新往旧拿：
    the next chunk's end_date is the previous chunk's earliest day (end_date is exclusive, so they join without overlap).
    下一段的 end_date 设成上一段最早的那天（end_date 不包含当天，刚好接上不重叠）。
    Returns (full reply of the first chunk, all rows oldest to newest, whether start_date was reached). / 返回 (第一段的完整回复, 由旧到新的全部数据, 有没有拿到 start_date)。
    """
    first_data = None
    values = []
    end_date = params.get("end_date")
    for _ in range(MAX_CHUNKS):
        chunk_params = {**params}
        if end_date:
            chunk_params["end_date"] = end_date
        try:
            data = td_get(chunk_params)
        except RuntimeError:
            if first_data is None:
                raise  # The first chunk failing is a real error / 第一段就失败，是真的出错
            break  # A later chunk failing usually means no older data; use what we have / 后面的段失败，通常是更早没有资料了，用已经拿到的
        first_data = first_data or data
        chunk = data.get("values") or []
        chunk.sort(key=lambda r: r["datetime"])
        values = chunk + values
        if len(chunk) < TD_MAX_ROWS or not chunk:
            return first_data, values, True  # This chunk isn't full, so we already have the earliest data / 这段没满，代表已经拿到最早的了
        earliest = chunk[0]["datetime"][:10]
        if earliest <= start_date:
            return first_data, values, True
        end_date = earliest
    return first_data, values, False


def get_stock_price(ticker, start_date=None, end_date=None, limit=20):
    """Get prices for one US stock (or gold). / 查一只美股（或黄金）的股价。

    No dates: return the latest limit trading days / 不给日期：回传最近 limit 个交易日
    With dates: return that period; over 150 trading days is downsampled to weekly or monthly / 给日期：回传这段期间；超过 150 个交易日就自动降频成每周或每月
    """
    ticker = ticker.strip().upper()
    params = {"symbol": ticker, "interval": "1day", "order": "ASC"}
    if start_date or end_date:
        if start_date:
            params["start_date"] = start_date
        if end_date:
            # Twelve Data's end_date is exclusive (asking up to 11-25 returns up to 11-24), / Twelve Data 的 end_date 不包含当天（查到 11-25 只会回传到 11-24），
            # so add one day to make "up to 11-25" really include 11-25 / 所以多加一天，让"到 11-25"真的包含 11-25
            next_day = date.fromisoformat(end_date) + timedelta(days=1)
            params["end_date"] = next_day.isoformat()
        params["outputsize"] = TD_MAX_ROWS
    else:
        params["outputsize"] = limit

    if start_date:
        data, values, complete = fetch_in_chunks(params, start_date)
    else:
        data = td_get(params)
        values = data.get("values") or []
        complete = True
    if not values:
        raise RuntimeError(f"{ticker} 在这段期间没有股价资料")

    prices = []
    for row in values:
        prices.append({
            "date": row["datetime"][:10],
            "open": round(float(row["open"]), 4),
            "high": round(float(row["high"]), 4),
            "low": round(float(row["low"]), 4),
            "close": round(float(row["close"]), 4),
            "volume": int(float(row.get("volume") or 0)),
        })
    prices.sort(key=lambda p: p["date"])  # Sort again to be safe, oldest to newest / 保险起见再排一次，由旧到新
    if end_date:
        prices = [p for p in prices if p["date"] <= end_date]  # Don't count the extra day / 多加的那一天不要算进去
    if not prices:
        raise RuntimeError(f"{ticker} 在这段期间没有股价资料")

    first, last = prices[0], prices[-1]
    highest = max(prices, key=lambda p: p["high"])
    lowest = min(prices, key=lambda p: p["low"])
    meta = data.get("meta", {})

    # summary was already computed from full daily data; downsampling only now keeps changes, highs and lows accurate
    # summary 已经用完整的每日数据算好了，这里才降频，所以涨跌幅、最高最低不会失真
    sampled, frequency = downsample(prices, merge=merge_candles)
    notes = ["期间如有拆股或分红，长期比较时价格可能需要调整"]
    if not complete:
        notes.insert(0, (
            f"期间太长，最早只拿到 {first['date']}（要求从 {start_date} 开始）；"
            "summary 的起点和涨跌幅是从这一天算的"
        ))
    if frequency:
        notes.insert(0, (
            f"期间共 {len(prices)} 个交易日，prices 已降频为{frequency}一根"
            "（日期是该期最后一个交易日，最高最低取整期极值）；"
            "summary 用完整每日数据计算，引用期间涨跌和最高最低时以 summary 为准"
        ))

    return {
        "ticker": ticker,
        "exchange": meta.get("exchange"),
        "currency": meta.get("currency"),
        "source": "Twelve Data",
        # Computed by code so the model doesn't have to, and is less likely to get it wrong / 程序先算好，模型不用自己算，比较不会算错
        "summary": {
            "start_date": first["date"],
            "start_close": first["close"],
            "end_date": last["date"],
            "end_close": last["close"],
            "change_pct": round((last["close"] / first["close"] - 1) * 100, 2),
            "period_high": highest["high"],
            "period_high_date": highest["date"],
            "period_low": lowest["low"],
            "period_low_date": lowest["date"],
            "trading_days": len(prices),
        },
        "prices_frequency": frequency or "每日",
        "prices": sampled,
        "notes": notes,
    }


TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_stock_price",
            "description": (
                "查一只美股的股价（开盘、最高、最低、收盘、成交量），来源 Twelve Data。"
                "也能查黄金 XAU/USD（美元/盎司）；FRED 没有金价，查金价直接用这个工具。"
                "查不到白银（免费方案不提供 XAG/USD），问银价时直接说明查不到。"
                "期间超过约 150 个交易日会自动降频成每周或每月，所以长期走势也只要查一次。"
                "会附上期间涨跌幅、最高价、最低价，直接引用 summary，不要自己重算。"
                "免费额度有限，一个问题里同一只股票只查一次，用 start_date / end_date 一次查完整段期间。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "ticker": {"type": "string", "description": "美股代码，例如 NVDA、AAPL；黄金 XAU/USD"},
                    "start_date": {"type": "string", "format": "date", "description": "开始日期 YYYY-MM-DD"},
                    "end_date": {"type": "string", "format": "date", "description": "结束日期 YYYY-MM-DD"},
                    "limit": {
                        "type": "integer",
                        "minimum": 1,
                        "maximum": 100,
                        "description": "不给日期时，回传最近几个交易日，默认 20",
                    },
                },
                "required": ["ticker"],
            },
        },
    }
]

TOOL_FUNCTIONS = {"get_stock_price": get_stock_price}
