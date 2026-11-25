"""集中读取配置。其他文件只从这里 import，不直接碰 os.environ。"""
import os
from dotenv import load_dotenv

load_dotenv()

BASE_URL = os.environ["RELAY_BASE_URL"]
API_KEY = os.environ["RELAY_API_KEY"]
MODEL = os.environ["MODEL"]

FRED_API_KEY = os.getenv("FRED_API_KEY", "")  # 可选：没设置就用不了 FRED 工具

MAX_STEPS = int(os.getenv("MAX_STEPS", "10"))