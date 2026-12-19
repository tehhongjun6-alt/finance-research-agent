"""Central config loading. Other files import from here and never touch os.environ directly."""  # 集中读取配置。其他文件只从这里 import，不直接碰 os.environ。
import os
from dotenv import load_dotenv

load_dotenv()

# Required for model calls, but read with a default so importing never crashes: offline tests need no .env.
# Missing values are reported clearly when the model is actually called (see require_model_config).
# 调用模型时必填；但用默认值读取，import 时才不会当掉：离线测试不需要 .env。缺少的值等到真的调用模型时才清楚提示（见 require_model_config）。
BASE_URL = os.getenv("RELAY_BASE_URL", "").rstrip("/")
API_KEY = os.getenv("RELAY_API_KEY", "")
MODEL = os.getenv("MODEL", "")


def require_model_config():
    """Stop with a clear message if model settings are missing."""  # 模型设置不齐时，用清楚的信息停下
    missing = [name for name, value in (("RELAY_BASE_URL", BASE_URL), ("RELAY_API_KEY", API_KEY),
                                        ("MODEL", MODEL)) if not value]
    if missing:
        raise RuntimeError(f"没有设置 {', '.join(missing)}。请把 .env.example 复制成 .env，再填入这些值。"
                           f" / Missing {', '.join(missing)}: copy .env.example to .env and fill them in.")

FRED_API_KEY = os.getenv("FRED_API_KEY", "")  # Optional: without it the FRED tools don't work / 可选：没设置就用不了 FRED 工具
SEC_USER_AGENT = os.getenv("SEC_USER_AGENT", "")  # Required by SEC: name + email; without it the SEC tools don't work / SEC 要求：名称 + 邮箱，没设置就用不了 SEC 工具
TWELVE_DATA_API_KEY = os.getenv("TWELVE_DATA_API_KEY", "")  # Optional: without it stock prices are unavailable / 可选：没设置就查不了个股股价

MAX_STEPS = int(os.getenv("MAX_STEPS", "10"))

# Telegram bot (optional): token from @BotFather; only the listed user IDs may use it / Telegram 机器人（选填）：token 来自 @BotFather；只有名单里的用户 ID 能用
TELEGRAM_BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
TELEGRAM_ALLOWED_IDS = {int(x) for x in os.getenv("TELEGRAM_ALLOWED_IDS", "").replace(" ", "").split(",") if x.isdigit()}
