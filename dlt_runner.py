"""大乐透自动预测运行器 — 独立状态、结算与邮件推送。"""
import json
from datetime import datetime, timedelta

from config import DLT_STATE_PATH, DLT_DRAW_WEEKDAYS
from dlt_analyzer import generate_predictions, build_consensus
from dlt_data_manager import (
    ensure_history, fetch_new_draws, append_draws, load_data,
)
from dlt_email_sender import send_comparison_report
from dlt_prize_checker import (
    check_all_predictions, has_winning, get_winning_results, calc_total_winnings,
)
from logger import log


INITIAL_BALANCE = 10000
COST_PER_ENTRY = 2
ENTRIES_PER_DRAW = 20
COST_PER_DRAW = COST_PER_ENTRY * ENTRIES_PER_DRAW


def _next_issue(current_issue: str, current_date: str = "") -> str:
    if not current_issue or len(current_issue) < 4:
        return ""
    try:
        if current_date:
            draw_date = datetime.strptime(current_date, "%Y-%m-%d").date()
            next_date = draw_date + timedelta(days=1)
            while next_date.weekday() not in DLT_DRAW_WEEKDAYS:
                next_date += timedelta(days=1)
            if next_date.year > draw_date.year:
                return f"{next_date.year % 100:02d}001"
        return f"{current_issue[:-3]}{int(current_issue[-3:]) + 1:03d}"
    except (TypeError, ValueError):
        return ""


def _init_state() -> dict:
    records = load_data()
    latest = records[-1] if records else None
    return {
        "current_predictions": [],
        "current_consensus": {},
        "predict_for_issue": _next_issue(latest["issue"], latest["date"]) if latest else "",
        "last_checked_issue": latest["issue"] if latest else "",
        "last_check_time": datetime.now().isoformat(),
        "balance": INITIAL_BALANCE,
        "status": "predicted",
    }


def load_state() -> dict:
    if DLT_STATE_PATH.exists():
        try:
            with open(DLT_STATE_PATH, "r", encoding="utf-8") as f:
                state = json.load(f)
            state.setdefault("current_predictions", [])
            state.setdefault("current_consensus", {})
            state.setdefault("balance", INITIAL_BALANCE)
            log.info(
                f"大乐透状态已加载: 预测目标={state.get('predict_for_issue')}, "
                f"最后检查={state.get('last_checked_issue')}, 余额={state['balance']}元"
            )
            return state
        except Exception as e:
            log.error(f"大乐透状态加载失败，将重新初始化: {e}")
    return _init_state()


def save_state(state: dict) -> None:
    try:
        temp_path = DLT_STATE_PATH.with_suffix(".json.tmp")
        with open(temp_path, "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
        temp_path.replace(DLT_STATE_PATH)
    except Exception as e:
        log.error(f"大乐透状态保存失败: {e}")


class DltRunner:
    def __init__(self):
        self.state = None

    def start(self) -> None:
        """初始化历史与预测，并在启动时检查一次新开奖。"""
        log.info("大乐透预测模块启动")
        if not load_data():
            ensure_history()
        self.state = load_state()
        self._ensure_predictions()
        self.run_once()

    def stop(self) -> None:
        if self.state is not None:
            save_state(self.state)

    def _ensure_predictions(self) -> None:
        if self.state.get("current_predictions"):
            return
        records = load_data()
        if not records:
            log.warning("大乐透暂无历史数据，无法生成预测")
            return
        predictions = generate_predictions(records, count=ENTRIES_PER_DRAW)
        if not predictions:
            log.error("大乐透预测生成失败")
            return
        latest = records[-1]
        self.state["current_predictions"] = predictions
        self.state["current_consensus"] = build_consensus(predictions)
        self.state["predict_for_issue"] = _next_issue(latest["issue"], latest["date"])
        self.state["status"] = "waiting_draw"
        save_state(self.state)
        log.info(f"大乐透已生成 {len(predictions)} 组预测，目标期号: {self.state['predict_for_issue']}")
        self._log_consensus()

    def _log_consensus(self) -> None:
        consensus = self.state.get("current_consensus") or {}
        if not consensus.get("top5_front"):
            return
        front = " ".join(f"{x:02d}" for x in consensus["top5_front"])
        back = " ".join(f"{x:02d}" for x in consensus["top2_back"])
        pool = " ".join(f"{x:02d}" for x in consensus["top10_front"])
        log.info(f"大乐透共识单注: 前[{front}] 后[{back}] | 前区Top10[{pool}]")

    def _generate_next(self, issue: str, date: str) -> tuple[list[dict], dict]:
        records = [record for record in load_data() if record["issue"] <= issue]
        predictions = generate_predictions(records, count=ENTRIES_PER_DRAW)
        consensus = build_consensus(predictions)
        self.state["current_predictions"] = predictions
        self.state["current_consensus"] = consensus
        self.state["predict_for_issue"] = _next_issue(issue, date) if predictions else ""
        self.state["status"] = "waiting_draw" if predictions else "predicted"
        if predictions:
            log.info(f"大乐透下期预测已生成，目标期号: {self.state['predict_for_issue']}")
            self._log_consensus()
        return predictions, consensus

    def run_once(self) -> None:
        """获取新开奖；命中目标期时结算并推送，同时生成下期预测。"""
        if self.state is None:
            self.state = load_state()
        if not load_data() and not ensure_history():
            return
        self._ensure_predictions()
        new_draws = fetch_new_draws()
        if not new_draws:
            return
        append_draws(new_draws)
        compared = False

        for draw in sorted(new_draws, key=lambda x: x["issue"]):
            issue = draw["issue"]
            front_text = " ".join(f"{x:02d}" for x in draw["front"])
            back_text = " ".join(f"{x:02d}" for x in draw["back"])
            log.info(f"大乐透第 {issue} 期开奖: 前[{front_text}] 后[{back_text}]")

            if issue == self.state.get("predict_for_issue"):
                predictions = self.state.get("current_predictions") or []
                if predictions:
                    comparison = check_all_predictions(predictions, draw)
                    for result in comparison:
                        log.info(
                            f"  大乐透第{result['index']}组: 前区命中{result['front_hits']}个，"
                            f"后区命中{result['back_hits']}个，{result['prize_name']}"
                        )
                    winners = get_winning_results(comparison)
                    if has_winning(comparison):
                        log.info("大乐透本期中奖: " + "、".join(
                            f"第{r['index']}组({r['prize_name']})" for r in winners
                        ))
                    else:
                        log.info("大乐透本期未中奖")

                    old_balance = self.state.get("balance", INITIAL_BALANCE)
                    winnings = calc_total_winnings(comparison, draw.get("prize_amounts"))
                    self.state["balance"] = old_balance - COST_PER_DRAW + winnings
                    log.info(
                        f"大乐透余额: {old_balance}元 - {COST_PER_DRAW}元(20注)"
                        f" + {winnings}元(奖金) = {self.state['balance']}元"
                    )
                    next_predictions, next_consensus = self._generate_next(issue, draw["date"])
                    email_ok = send_comparison_report(
                        comparison, draw,
                        next_predictions=next_predictions,
                        next_consensus=next_consensus,
                        next_issue=self.state.get("predict_for_issue", ""),
                        balance=self.state["balance"],
                        cost=COST_PER_DRAW,
                        winnings=winnings,
                        initial_balance=INITIAL_BALANCE,
                    )
                    if not email_ok:
                        log.warning("大乐透本期邮件发送失败，预测与结算状态已保留")
                else:
                    log.warning(f"大乐透第 {issue} 期缺少对应预测，无法对比")
                compared = True
                self.state["status"] = "compared"
            else:
                log.info(f"大乐透第 {issue} 期非预测目标期，仅记录开奖数据")

            self.state["last_checked_issue"] = issue
            self.state["last_check_time"] = datetime.now().isoformat()

        latest = load_data()[-1]
        expected_next = _next_issue(latest["issue"], latest["date"])
        if not compared and self.state.get("predict_for_issue") != expected_next:
            log.info("大乐透预测目标与最新开奖不衔接，按最新历史重新生成下期预测")
            self._generate_next(latest["issue"], latest["date"])
        save_state(self.state)
