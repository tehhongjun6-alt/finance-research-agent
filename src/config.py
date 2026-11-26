"""集中读取配置。其他文件只从这里 import，不直接碰 os.environ。"""
import os
from dotenv import load_dotenv

load_dotenv()

BASE_URL = os.environ["RELAY_BASE_URL"]
API_KEY = os.environ["RELAY_API_KEY"]
MODEL = os.environ["MODEL"]

FRED_API_KEY = os.getenv("FRED_API_KEY", "")  # 可选：没设置就用不了 FRED 工具
SEC_USER_AGENT = os.getenv("SEC_USER_AGENT", "")  # SEC 要求：名称 + 邮箱，没设置就用不了 SEC 工具
ALPHA_VANTAGE_API_KEY = os.getenv("ALPHA_VANTAGE_API_KEY", "")  # 可选：没设置就查不了个股股价

MAX_STEPS = int(os.getenv("MAX_STEPS", "10"))