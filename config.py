"""项目配置 — 从 .env 加载环境变量"""
import os
from pathlib import Path
from dotenv import load_dotenv

# 加载 .env
BASE_DIR = Path(__file__).parent
load_dotenv(BASE_DIR / ".env")

# ── 邮件配置 ──
SMTP_SERVER = os.getenv("SMTP_SERVER", "smtp.qq.com")
SMTP_PORT = int(os.getenv("SMTP_PORT", "465"))
SENDER_EMAIL = os.getenv("SENDER_EMAIL", "")
SENDER_AUTH_CODE = os.getenv("SENDER_AUTH_CODE", "")
RECEIVER_EMAIL = os.getenv("RECEIVER_EMAIL", "")

# ── 路径配置 ──
DATA_DIR = BASE_DIR / "data"
CSV_PATH = DATA_DIR / "ssq_history.csv"
JSON_PATH = DATA_DIR / "ssq_history.json"
STATE_PATH = BASE_DIR / "state.json"
LOG_DIR = BASE_DIR / "logs"
LOG_PATH = LOG_DIR / "ssq.log"
# 共识号命中跟踪表（长期验证频次共识规律的真实胜率）
CONSENSUS_TRACK_PATH = DATA_DIR / "consensus_tracking.csv"
# 大乐透使用独立的历史数据和状态文件，避免与双色球互相影响
DLT_CSV_PATH = DATA_DIR / "dlt_history.csv"
DLT_JSON_PATH = DATA_DIR / "dlt_history.json"
DLT_STATE_PATH = BASE_DIR / "dlt_state.json"

# ── API 配置 ──
API_URL = "https://jc.zhcw.com/port/client_json.php"
API_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Referer": "https://www.zhcw.com/kjxx/ssq/",
}
DLT_API_URL = "https://webapi.sporttery.cn/gateway/lottery/getHistoryPageListV1.qry"
DLT_API_HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36",
    "Referer": "https://static.sporttery.cn/",
}

# ── 调度配置 ──
# 双色球开奖日: 周二(1)/周四(3)/周日(6)
DRAW_WEEKDAYS = [1, 3, 6]
# 大乐透开奖日: 周一(0)/周三(2)/周六(5)
DLT_DRAW_WEEKDAYS = [0, 2, 5]
# 开奖日高峰检查时段
DRAW_CHECK_START = 21  # 21:00
DRAW_CHECK_END = 23    # 23:00
# 检查间隔（秒）
DRAW_DAY_INTERVAL = 600     # 开奖日21-23点: 10分钟
NORMAL_INTERVAL = 1800      # 平时: 30分钟
