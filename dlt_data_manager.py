"""大乐透数据管理 — 官方接口全量初始化、增量更新与加载。"""
import csv
import json
import re
import time

import requests

from config import (
    DLT_API_URL, DLT_API_HEADERS, DLT_CSV_PATH, DLT_JSON_PATH, DATA_DIR,
)
from logger import log


CSV_HEADER = [
    "期号", "开奖日期",
    "前区1", "前区2", "前区3", "前区4", "前区5", "后区1", "后区2",
    "销售金额", "奖池金额",
    "一等奖单注奖金", "二等奖单注奖金", "三等奖单注奖金", "四等奖单注奖金",
    "五等奖单注奖金", "六等奖单注奖金", "七等奖单注奖金",
]
PRIZE_LEVEL_NAMES = ["一等奖", "二等奖", "三等奖", "四等奖", "五等奖", "六等奖", "七等奖"]


def _request_page(page_no: int, page_size: int = 100) -> dict:
    params = {
        "gameNo": "85",
        "provinceId": "0",
        "pageSize": str(page_size),
        "is498": "1",
        "pageNo": str(page_no),
    }
    response = requests.get(
        DLT_API_URL, params=params, headers=DLT_API_HEADERS, timeout=30,
    )
    response.raise_for_status()
    payload = response.json()
    if not payload.get("success") or payload.get("errorCode") != "0":
        raise ValueError(payload.get("errorMessage") or "官方接口返回失败")
    return payload.get("value") or {}


def _parse_money(value) -> int:
    try:
        return int(float(str(value or "0").replace(",", "")))
    except (TypeError, ValueError):
        return 0


def _parse_draw(draw: dict) -> dict:
    numbers = [int(x) for x in re.findall(r"\d+", draw.get("lotteryDrawResult", ""))]
    if len(numbers) != 7:
        raise ValueError(f"开奖号码格式异常: {draw.get('lotteryDrawResult')}")
    front = sorted(numbers[:5])
    back = sorted(numbers[5:])
    if (len(set(front)) != 5 or not all(1 <= x <= 35 for x in front)
            or len(set(back)) != 2 or not all(1 <= x <= 12 for x in back)):
        raise ValueError(f"开奖号码超出大乐透规则范围: {numbers}")

    prize_amounts = {}
    for item in draw.get("prizeLevelList") or []:
        name = item.get("prizeLevel")
        if name not in PRIZE_LEVEL_NAMES:
            continue
        level = PRIZE_LEVEL_NAMES.index(name) + 1
        amount = _parse_money(item.get("stakeAmountFormat") or item.get("stakeAmount"))
        if amount:
            prize_amounts[str(level)] = amount

    return {
        "issue": str(draw.get("lotteryDrawNum", "")),
        "date": draw.get("lotteryDrawTime", ""),
        "front": front,
        "back": back,
        "sale": draw.get("totalSaleAmount", ""),
        "pool": draw.get("poolBalanceAfterdraw", ""),
        "prize_amounts": prize_amounts,
    }


def get_latest_issue() -> str:
    if not DLT_CSV_PATH.exists():
        return ""
    with open(DLT_CSV_PATH, "r", encoding="utf-8") as f:
        last_row = None
        for row in csv.DictReader(f):
            last_row = row
    return last_row["期号"] if last_row else ""


def load_data() -> list[dict]:
    records = []
    if not DLT_CSV_PATH.exists():
        return records
    with open(DLT_CSV_PATH, "r", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            try:
                records.append({
                    "issue": row["期号"],
                    "date": row["开奖日期"],
                    "front": [int(row[f"前区{i}"]) for i in range(1, 6)],
                    "back": [int(row[f"后区{i}"]) for i in range(1, 3)],
                    "sale": row.get("销售金额", ""),
                    "pool": row.get("奖池金额", ""),
                    "prize_amounts": {
                        str(level): _parse_money(row.get(f"{name}单注奖金"))
                        for level, name in enumerate(PRIZE_LEVEL_NAMES, 1)
                        if _parse_money(row.get(f"{name}单注奖金"))
                    },
                })
            except (KeyError, TypeError, ValueError) as e:
                log.warning(f"跳过异常大乐透历史行 {row.get('期号', '')}: {e}")
    records.sort(key=lambda x: x["issue"])
    return records


def _write_csv(records: list[dict], append: bool = False) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    need_header = not append or not DLT_CSV_PATH.exists() or DLT_CSV_PATH.stat().st_size == 0
    with open(DLT_CSV_PATH, "a" if append else "w", encoding="utf-8", newline="") as f:
        writer = csv.writer(f)
        if need_header:
            writer.writerow(CSV_HEADER)
        for record in records:
            writer.writerow([
                record["issue"], record["date"], *record["front"], *record["back"],
                record.get("sale", ""), record.get("pool", ""),
                *[
                    record.get("prize_amounts", {}).get(str(level), "")
                    for level in range(1, 8)
                ],
            ])


def _write_json(records: list[dict]) -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with open(DLT_JSON_PATH, "w", encoding="utf-8") as f:
        json.dump(records, f, ensure_ascii=False, indent=2)


def ensure_history() -> bool:
    """首次运行时从官方接口下载全量历史数据。"""
    if get_latest_issue():
        return True

    log.info("大乐透本地历史数据为空，开始从官方接口下载全量数据...")
    try:
        first = _request_page(1)
        raw_draws = list(first.get("list") or [])
        pages = int(first.get("pages") or 1)
        for page in range(2, pages + 1):
            time.sleep(0.1)
            value = _request_page(page)
            raw_draws.extend(value.get("list") or [])
            log.info(f"大乐透历史数据下载进度: {page}/{pages} 页")

        records_by_issue = {}
        for raw in raw_draws:
            record = _parse_draw(raw)
            if record["issue"]:
                records_by_issue[record["issue"]] = record
        records = sorted(records_by_issue.values(), key=lambda x: x["issue"])
        if not records:
            log.error("大乐透官方接口未返回可用历史数据")
            return False
        _write_csv(records)
        _write_json(records)
        log.info(
            f"大乐透历史数据初始化完成: 共 {len(records)} 期，"
            f"{records[0]['issue']} ~ {records[-1]['issue']}"
        )
        return True
    except Exception as e:
        log.error(f"大乐透历史数据初始化失败: {e}")
        return False


def fetch_new_draws() -> list[dict]:
    latest = get_latest_issue()
    if not latest:
        return []
    try:
        value = _request_page(1, page_size=10)
        records = [_parse_draw(draw) for draw in value.get("list") or []]
    except Exception as e:
        log.error(f"大乐透开奖数据请求失败: {e}")
        return []
    new_draws = sorted(
        (record for record in records if record["issue"] > latest),
        key=lambda x: x["issue"],
    )
    if new_draws:
        log.info(f"发现 {len(new_draws)} 期大乐透新数据: {new_draws[0]['issue']} ~ {new_draws[-1]['issue']}")
    return new_draws


def append_draws(new_draws: list[dict]) -> None:
    if not new_draws:
        return
    _write_csv(new_draws, append=True)
    existing = load_data()
    _write_json(existing)
    log.info(f"大乐透数据已追加 {len(new_draws)} 期，当前共 {len(existing)} 期")
