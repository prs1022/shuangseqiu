"""彩票预测自动化系统 — 双色球与大乐透共用主循环入口。"""
import csv
import json
import time
import signal
import sys
from datetime import datetime, timedelta
from pathlib import Path

from config import (
    STATE_PATH, CSV_PATH, JSON_PATH,
    DRAW_WEEKDAYS, DRAW_CHECK_START, DRAW_CHECK_END,
    DRAW_DAY_INTERVAL, NORMAL_INTERVAL, CONSENSUS_TRACK_PATH, DLT_DRAW_WEEKDAYS,
)
from logger import log
from data_manager import fetch_new_draws, append_to_csv, append_to_json, load_data, get_latest_issue
from analyzer import generate_predictions, build_consensus, build_pool_shift_recommendations
from prize_checker import check_all_predictions, has_winning, get_winning_results, calc_total_winnings, check_prize, PRIZE_AMOUNTS
from email_sender import send_comparison_report
from dlt_runner import DltRunner

# ── 虚拟余额配置 ──
INITIAL_BALANCE = 10000   # 初始虚拟额度（元）
COST_PER_ENTRY = 2        # 每注金额（元）
ENTRIES_PER_DRAW = 20     # 每期购买注数
COST_PER_DRAW = COST_PER_ENTRY * ENTRIES_PER_DRAW  # 每期花费40元

# ── 精华号与修正推荐独立记账配置 ──
CONSENSUS_INITIAL_BALANCE = 10000   # 独立账户初始虚拟额度（元）
CONSENSUS_COST = COST_PER_ENTRY     # 精华号每期1注成本（元）
POOL_SHIFT_COST = COST_PER_ENTRY * 5  # 修正推荐每期5注成本（元）
INDEPENDENT_COST = CONSENSUS_COST + POOL_SHIFT_COST  # 合计6注12元

# ── 优雅退出 ──
_running = True


def _signal_handler(sig, frame):
    global _running
    log.info("收到退出信号，正在停止...")
    _running = False


signal.signal(signal.SIGINT, _signal_handler)
signal.signal(signal.SIGTERM, _signal_handler)


# ── 状态管理 ──

def load_state() -> dict:
    """加载运行状态"""
    if STATE_PATH.exists():
        try:
            with open(STATE_PATH, "r", encoding="utf-8") as f:
                state = json.load(f)
            # 兼容旧状态：缺少 balance 字段则初始化
            if "balance" not in state:
                state["balance"] = INITIAL_BALANCE
                log.info(f"状态文件无余额字段，已初始化为 {INITIAL_BALANCE} 元")
            # 兼容旧状态：缺少共识号或蓝球走势选择时基于现有预测重算
            if state.get("current_predictions") and (
                    "current_consensus" not in state
                    or not state["current_consensus"].get("blue_choices")):
                state["current_consensus"] = build_consensus(
                    state["current_predictions"], load_data())
            # 兼容旧状态：缺少共识号独立余额则初始化
            if "consensus_balance" not in state:
                state["consensus_balance"] = CONSENSUS_INITIAL_BALANCE
            log.info(f"状态已加载: 预测目标={state.get('predict_for_issue')}, "
                     f"最后检查={state.get('last_checked_issue')}, "
                     f"余额={state['balance']}元, "
                     f"状态={state.get('status')}")
            return state
        except Exception as e:
            log.error(f"状态文件加载失败: {e}, 将重新初始化")
    return _init_state()


def save_state(state: dict) -> None:
    """保存运行状态"""
    try:
        with open(STATE_PATH, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
        log.debug(f"状态已保存: 预测目标={state.get('predict_for_issue')}")
    except Exception as e:
        log.error(f"状态保存失败: {e}")


def _init_state() -> dict:
    """初始化状态（首次运行或状态丢失时）"""
    latest_issue = get_latest_issue()
    state = {
        "current_predictions": [],
        "predict_for_issue": _next_issue(latest_issue) if latest_issue else "",
        "last_checked_issue": latest_issue,
        "last_check_time": datetime.now().isoformat(),
        "balance": INITIAL_BALANCE,
        "consensus_balance": CONSENSUS_INITIAL_BALANCE,
        "status": "predicted",  # 需要先生成预测
    }
    log.info(f"状态已初始化: 最后期号={latest_issue}, 下一期={state['predict_for_issue']}, 余额={INITIAL_BALANCE}元")
    return state


def _next_issue(current_issue: str) -> str:
    """推算下一期期号

    期号格式: YYYYNNN, 其中 NNN 在每年内从001递增
    简单做法: NNN+1 (跨年时可能不准, 但对比时会以实际数据为准)
    """
    if not current_issue or len(current_issue) < 7:
        return ""
    year = current_issue[:4]
    num = int(current_issue[4:])
    return f"{year}{num + 1:03d}"


# ── 智能调度 ──

def _get_check_interval() -> int:
    """根据当前时间决定检查间隔（秒）"""
    now = datetime.now()
    weekday = now.weekday()  # 0=周一
    hour = now.hour

    # 双色球或大乐透开奖日 21:00-23:00 高频检查
    draw_weekdays = set(DRAW_WEEKDAYS) | set(DLT_DRAW_WEEKDAYS)
    if weekday in draw_weekdays and DRAW_CHECK_START <= hour < DRAW_CHECK_END:
        log.debug(f"开奖日高峰时段, 间隔 {DRAW_DAY_INTERVAL}s")
        return DRAW_DAY_INTERVAL

    return NORMAL_INTERVAL


# ── 核心流程 ──

def _log_consensus(consensus: dict) -> None:
    """将共识精华号打印到日志"""
    if not consensus or not consensus.get("top6_reds"):
        return
    top6 = " ".join(f"{x:02d}" for x in consensus["top6_reds"])
    top10 = " ".join(f"{x:02d}" for x in consensus["top10_reds"])
    blue = consensus.get("top6_blue", 0)
    log.info(f"🎯 共识精华号 → 单注(Top6): 红[{top6}] 蓝[{blue:02d}] | "
             f"复式池(Top10): 红[{top10}]")
    for index, rec in enumerate(build_pool_shift_recommendations(consensus), 1):
        reds = " ".join(f"{x:02d}" for x in rec["reds"])
        log.info(
            f"🔧 修正推荐第{index}组[{rec['name']}]: "
            f"红[{reds}] 蓝[{rec['blue']:02d}·{rec['blue_label']}] | "
            f"{rec['note']} | 蓝球依据: {rec['blue_reason']}"
        )


LEGACY_CONSENSUS_TRACK_HEADER = [
    "期号", "开奖日期",
    "中奖红球", "中奖蓝球",
    "共识Top6红", "共识蓝",
    "Top6红命中数", "Top6蓝命中", "共识奖等", "共识中奖额", "共识余额",
    "共识Top10红", "Top10覆盖中奖红数",
    "20组平均命中", "20组最佳命中",
    "本期是否中奖", "20组余额",
]

CONSENSUS_TRACK_HEADER = LEGACY_CONSENSUS_TRACK_HEADER + [
    "修正5组号码", "修正各组红命中", "修正各组蓝命中", "修正各组奖等",
    "修正5组成本", "修正5组中奖额", "独立账户本期成本", "独立账户本期中奖额",
]


def _ensure_consensus_track_header() -> None:
    """首次写入时扩展旧CSV表头，历史行的新字段保留为空。"""
    if not CONSENSUS_TRACK_PATH.exists():
        return
    with open(CONSENSUS_TRACK_PATH, "r", newline="", encoding="utf-8-sig") as f:
        rows = list(csv.reader(f))
    if not rows or rows[0] == CONSENSUS_TRACK_HEADER:
        return
    if rows[0] != LEGACY_CONSENSUS_TRACK_HEADER:
        raise ValueError("共识追踪CSV表头格式未知，停止写入以避免列错位")
    rows[0] = CONSENSUS_TRACK_HEADER
    for row in rows[1:]:
        row.extend([""] * (len(CONSENSUS_TRACK_HEADER) - len(row)))
    with open(CONSENSUS_TRACK_PATH, "w", newline="", encoding="utf-8-sig") as f:
        csv.writer(f).writerows(rows)
    log.info("共识追踪CSV已扩展修正推荐与独立账户结算字段，历史记录保持不变")


def _settle_consensus(consensus: dict, result: dict, state: dict) -> dict:
    """结算精华号1注和修正推荐5注，共用独立余额且不影响20组账户。"""
    if not consensus or not consensus.get("top6_reds"):
        return None

    top6 = consensus["top6_reds"]
    cons_blue = consensus.get("top6_blue", 0)
    check = check_prize({"reds": top6, "blue": cons_blue}, result)
    winnings = PRIZE_AMOUNTS.get(check["prize_level"], 0)

    shift_results = []
    for index, rec in enumerate(build_pool_shift_recommendations(consensus), 1):
        shift_check = check_prize(rec, result)
        shift_results.append({
            **rec,
            **shift_check,
            "index": index,
            "cost": COST_PER_ENTRY,
            "winnings": PRIZE_AMOUNTS.get(shift_check["prize_level"], 0),
        })

    shift_cost = len(shift_results) * COST_PER_ENTRY
    shift_winnings = sum(r["winnings"] for r in shift_results)
    total_cost = CONSENSUS_COST + shift_cost
    total_winnings = winnings + shift_winnings
    old_bal = state.get("consensus_balance", CONSENSUS_INITIAL_BALANCE)
    new_bal = old_bal - total_cost + total_winnings
    state["consensus_balance"] = new_bal

    detail = {
        "top6_reds": top6,
        "cons_blue": cons_blue,
        "red_hits": check["red_hits"],
        "blue_hit": check["blue_hit"],
        "hit_reds": check["hit_reds"],
        "prize_level": check["prize_level"],
        "prize_name": check["prize_name"],
        "winnings": winnings,
        "cost": CONSENSUS_COST,
        "pool_shift_results": shift_results,
        "pool_shift_cost": shift_cost,
        "pool_shift_winnings": shift_winnings,
        "total_cost": total_cost,
        "total_winnings": total_winnings,
        "old_balance": old_bal,
        "new_balance": new_bal,
    }
    log.info(
        f"🎯 精华号结算: 红命中{check['red_hits']}个 "
        f"蓝{'✅' if check['blue_hit'] else '❌'} → {check['prize_name']}，奖金{winnings}元"
    )
    for r in shift_results:
        log.info(
            f"🔧 修正第{r['index']}组[{r['name']}]: 红命中{r['red_hits']}个 "
            f"蓝{'✅' if r['blue_hit'] else '❌'} → {r['prize_name']}，奖金{r['winnings']}元"
        )
    log.info(
        f"💰 精华号+修正推荐独立账户: {old_bal}元 - {total_cost}元(6注)"
        f" + {total_winnings}元(中奖) = {new_bal}元"
    )
    return detail


def _record_consensus_tracking(consensus: dict, comparison: list, settle: dict,
                               issue: str, date: str,
                               reds: list, blue: int, balance) -> None:
    """记录精华号与5组修正推荐的真实命中和独立账户结算。"""
    if not consensus or not consensus.get("top6_reds"):
        return
    try:
        win_reds = set(reds)
        top6 = consensus["top6_reds"]
        top10 = consensus.get("top10_reds", [])
        cons_blue = consensus.get("top6_blue", 0)
        top6_hits = len(set(top6) & win_reds)
        top6_blue_hit = 1 if cons_blue == blue else 0
        top10_cover = len(set(top10) & win_reds)

        single_hits = [c["red_hits"] for c in comparison]
        avg_hits = round(sum(single_hits) / len(single_hits), 2) if single_hits else 0
        best_hits = max(single_hits) if single_hits else 0
        won = "是" if any(c["prize_level"] for c in comparison) else "否"

        if settle:
            cons_prize = settle["prize_name"]
            cons_win = settle["winnings"]
            cons_bal = settle["new_balance"]
            total_cost = settle["total_cost"]
            total_winnings = settle["total_winnings"]
        else:
            cons_prize, cons_win, cons_bal = "", 0, ""
            total_cost, total_winnings = 0, 0

        shift_results = settle.get("pool_shift_results", []) if settle else []
        shift_numbers = " | ".join(
            f"{r['name']}:{' '.join(f'{x:02d}' for x in r['reds'])}+{r['blue']:02d}"
            for r in shift_results
        )
        shift_red_hits = "/".join(str(r["red_hits"]) for r in shift_results)
        shift_blue_hits = "/".join("1" if r["blue_hit"] else "0" for r in shift_results)
        shift_prizes = "/".join(r["prize_name"] for r in shift_results)
        shift_cost = sum(r["cost"] for r in shift_results)
        shift_winnings = sum(r["winnings"] for r in shift_results)

        row = [
            issue, date,
            " ".join(f"{x:02d}" for x in reds), f"{blue:02d}",
            " ".join(f"{x:02d}" for x in top6), f"{cons_blue:02d}",
            top6_hits, top6_blue_hit, cons_prize, cons_win, cons_bal,
            " ".join(f"{x:02d}" for x in top10), top10_cover,
            avg_hits, best_hits, won, balance,
            shift_numbers, shift_red_hits, shift_blue_hits, shift_prizes,
            shift_cost, shift_winnings, total_cost, total_winnings,
        ]

        _ensure_consensus_track_header()
        need_header = not CONSENSUS_TRACK_PATH.exists() or CONSENSUS_TRACK_PATH.stat().st_size == 0
        with open(CONSENSUS_TRACK_PATH, "a", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            if need_header:
                w.writerow(CONSENSUS_TRACK_HEADER)
            w.writerow(row)
        log.info(
            f"📊 独立推荐已记录: 精华号{cons_prize}，修正5组奖金{shift_winnings}元，"
            f"Top10覆盖{top10_cover}个 | 20组平均{avg_hits}/最佳{best_hits}"
        )
    except Exception as e:
        log.error(f"独立推荐命中记录失败: {e}")


def ensure_predictions(state: dict) -> dict:
    """确保当前有预测号码，如无则生成"""
    if state["current_predictions"]:
        return state

    log.info("当前无预测号码，开始生成...")
    records = load_data()
    if not records:
        log.warning("无历史数据，无法生成预测")
        return state

    predictions = generate_predictions(records, count=20)
    if predictions:
        state["current_predictions"] = predictions
        state["current_consensus"] = build_consensus(predictions, records)
        state["predict_for_issue"] = _next_issue(get_latest_issue())
        state["status"] = "waiting_draw"
        save_state(state)
        log.info(f"已生成 {len(predictions)} 组预测, 目标期号: {state['predict_for_issue']}")
        _log_consensus(state["current_consensus"])
    else:
        log.error("预测生成失败")

    return state


def check_and_compare(state: dict) -> dict:
    """检查新开奖数据并对比预测结果"""
    # 1. 获取新数据
    new_draws = fetch_new_draws()
    if not new_draws:
        return state

    # 2. 增量追加数据
    append_to_csv(new_draws)
    append_to_json(new_draws)

    # 3. 遍历每期新开奖（按期号从早到晚）
    new_draws.sort(key=lambda x: x["issue"])

    for draw in new_draws:
        issue = draw["issue"]
        reds = [int(x) for x in draw.get("frontWinningNum", "").split()]
        blue = int(draw.get("backWinningNum", "0"))
        date = draw.get("openTime", "")

        log.info(f"═══ 第 {issue} 期开奖 ═══")
        log.info(f"开奖号码: {' '.join(f'{x:02d}' for x in reds)} + {blue:02d}")

        # 如果这期正好是预测目标期号，进行对比
        if issue == state.get("predict_for_issue"):
            result = {
                "reds": reds,
                "blue": blue,
            }

            predictions = state["current_predictions"]
            if predictions:
                # 4. 对比预测与开奖
                comparison = check_all_predictions(predictions, result)

                # 记录对比结果
                log.info(f"── 预测对比结果 ──")
                for c in comparison:
                    red_str = " ".join(f"{x:02d}" for x in c["reds"])
                    hit_str = " ".join(f"{x:02d}" for x in c["hit_reds"]) if c["hit_reds"] else "无"
                    log.info(
                        f"  第{c['index']}组[{c.get('strategy_name', '')}]: "
                        f"预测红[{red_str}] 蓝[{c['blue']:02d}] | "
                        f"红球命中{c['red_hits']}个[{hit_str}] 蓝球{'✅' if c['blue_hit'] else '❌'} | "
                        f"{c['prize_name']}"
                    )

                if has_winning(comparison):
                    win_results = get_winning_results(comparison)
                    win_summary = "、".join(
                        f"第{r['index']}组({r['prize_name']})" for r in win_results
                    )
                    log.info(f"🎉 恭喜中奖！{win_summary}")
                else:
                    log.info("本期未中奖")

                # 4.5 更新虚拟余额：扣除本期花费 + 加入中奖金额
                old_balance = state.get("balance", INITIAL_BALANCE)
                winnings = calc_total_winnings(comparison)
                state["balance"] = old_balance - COST_PER_DRAW + winnings
                log.info(
                    f"💰 余额变动: {old_balance}元 - {COST_PER_DRAW}元(购注)"
                    f" + {winnings}元(中奖) = {state['balance']}元"
                )

                # 4.6 共识号独立结算 + 命中追踪（需在生成下期预测覆盖前）
                cons_settle = _settle_consensus(state.get("current_consensus"), result, state)
                _record_consensus_tracking(
                    state.get("current_consensus"), comparison, cons_settle,
                    issue, date, reds, blue, state["balance"]
                )

                # 5. 先生成下期预测（以便附在邮件中）
                #    仅用截至本期的数据预测下一期(issue+1)。
                #    补拉多期时避免误用未来期数据、避免 predict_for_issue
                #    一次性跳到 CSV 最新期而导致中间期被跳过。
                records = load_data()
                records = [r for r in records if r["期号"] <= issue]
                next_predictions = generate_predictions(records, count=20)
                if next_predictions:
                    state["current_predictions"] = next_predictions
                    next_consensus = build_consensus(next_predictions, records)
                    state["current_consensus"] = next_consensus
                    state["predict_for_issue"] = _next_issue(issue)
                    state["status"] = "waiting_draw"
                    log.info(f"下期预测已生成, 目标期号: {state['predict_for_issue']}")
                    _log_consensus(next_consensus)
                else:
                    log.error("下期预测生成失败")
                    next_predictions = []
                    next_consensus = None

                # 6. 发送邮件报告（含下期预测 + 余额信息）
                draw_info = {
                    "issue": issue,
                    "date": date,
                    "reds": reds,
                    "blue": blue,
                }
                email_ok = send_comparison_report(
                    comparison, draw_info,
                    next_predictions=next_predictions,
                    next_consensus=next_consensus,
                    consensus_settle=cons_settle,
                    next_issue=state.get("predict_for_issue", ""),
                    balance=state["balance"],
                    cost=COST_PER_DRAW,
                    winnings=winnings,
                    initial_balance=INITIAL_BALANCE,
                )
                if not email_ok:
                    log.warning("邮件发送失败，下次将继续尝试（但不重复发送本期报告）")
            else:
                log.warning(f"期号 {issue} 开奖但无对应预测（可能状态丢失）")

            state["status"] = "compared"
        else:
            log.info(f"期号 {issue} 非预测目标期（预测期: {state.get('predict_for_issue')}），仅记录数据")

        state["last_checked_issue"] = issue
        state["last_check_time"] = datetime.now().isoformat()

    # 如果有新开奖但不是预测目标期号，也需要更新状态
    if new_draws and state.get("status") != "compared":
        if state.get("predict_for_issue", "") <= new_draws[-1]["issue"]:
            log.info("开始生成下期预测...")
            records = load_data()
            predictions = generate_predictions(records, count=20)
            if predictions:
                latest = get_latest_issue()
                state["current_predictions"] = predictions
                state["current_consensus"] = build_consensus(predictions, records)
                state["predict_for_issue"] = _next_issue(latest)
                state["status"] = "waiting_draw"
                log.info(f"下期预测已生成, 目标期号: {state['predict_for_issue']}")
                _log_consensus(state["current_consensus"])
            else:
                log.error("下期预测生成失败")

    save_state(state)
    return state


# ── 主入口 ──

def main():
    log.info("=" * 50)
    log.info("彩票预测自动化系统启动（双色球 + 大乐透）")
    log.info("=" * 50)

    # 1. 加载状态
    state = load_state()

    # 2. 确保有预测
    state = ensure_predictions(state)

    # 3. 启动时做一次检查
    log.info("启动时执行首次检查...")
    state = check_and_compare(state)

    # 4. 启动大乐透模块；异常不影响双色球继续运行
    dlt_runner = DltRunner()
    try:
        dlt_runner.start()
    except Exception as e:
        log.error(f"大乐透模块启动异常: {e}", exc_info=True)

    # 5. 主循环
    log.info("进入主循环，定时检查双色球与大乐透新开奖数据...")
    while _running:
        interval = _get_check_interval()
        log.info(f"下次检查: {interval // 60} 分钟后")

        # 分段 sleep，便于响应退出信号
        slept = 0
        while slept < interval and _running:
            chunk = min(60, interval - slept)
            time.sleep(chunk)
            slept += chunk

        if not _running:
            break

        try:
            state = check_and_compare(state)
        except Exception as e:
            log.error(f"双色球检查过程异常: {e}", exc_info=True)
        try:
            dlt_runner.run_once()
        except Exception as e:
            log.error(f"大乐透检查过程异常: {e}", exc_info=True)

    log.info("彩票预测自动化系统已停止")
    save_state(state)
    dlt_runner.stop()


if __name__ == "__main__":
    main()
