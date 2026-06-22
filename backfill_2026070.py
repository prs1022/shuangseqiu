"""一次性补发脚本：补做被 bug 跳过的 2026070 期对比 + 邮件

背景：2026-06-17 系统停机，6-22 重启后补拉 2 期（2026069+2026070），
由于 check_and_compare 多期补拉逻辑缺陷，2026070 期被当成"非预测目标期"跳过，
未对比、未发邮件、未扣购注成本。

本脚本诚实还原：用截至 2026069 的数据重新生成对 2026070 的预测，
与实际开奖对比，扣 40 元购注 + 加中奖金额，发送标注"补发"的邮件。
运行一次即可，用完即删。
"""
import sys

from data_manager import load_data
from analyzer import generate_predictions
from prize_checker import check_all_predictions, calc_total_winnings, has_winning
from email_sender import send_comparison_report
from logger import log

# ── 常量（与 main.py 保持一致）──
INITIAL_BALANCE = 10000
COST_PER_DRAW = 40

TARGET_ISSUE = "2026070"           # 要补做的期号
BASE_UP_TO = "2026069"             # 预测所基于数据的截止期号
# 2026070 实际开奖
DRAW_REDS = [3, 6, 8, 14, 26, 27]
DRAW_BLUE = 8
DRAW_DATE = "2026-06-21"

# 当前 state.json 余额（已含 2026069 的 +200 中奖，但未扣 2026070 的 40 元购注）
CURRENT_BALANCE = 10075


def main():
    log.info("=" * 50)
    log.info(f"补发任务开始：第 {TARGET_ISSUE} 期（基于截至 {BASE_UP_TO} 的数据）")
    log.info("=" * 50)

    # 1. 加载截至 2026069 的数据（剔除 2026070，诚实还原）
    records = load_data()
    records = [r for r in records if r["期号"] <= BASE_UP_TO]
    log.info(f"加载历史数据 {len(records)} 期（截至 {BASE_UP_TO}）")

    # 2. 生成对 2026070 的预测
    predictions = generate_predictions(records, count=20)
    if not predictions:
        log.error("补发：预测生成失败，终止")
        sys.exit(1)
    log.info(f"补发：已生成 {len(predictions)} 组预测（目标期 {TARGET_ISSUE}）")

    # 3. 对比实际开奖
    result = {"reds": DRAW_REDS, "blue": DRAW_BLUE}
    comparison = check_all_predictions(predictions, result)

    log.info(f"── 补发对比结果（第 {TARGET_ISSUE} 期）──")
    log.info(f"开奖号码: {' '.join(f'{x:02d}' for x in DRAW_REDS)} + {DRAW_BLUE:02d}")
    for c in comparison:
        hit_str = " ".join(f"{x:02d}" for x in c["hit_reds"]) if c["hit_reds"] else "无"
        log.info(
            f"  第{c['index']}组[{c.get('strategy_name', '')}]: "
            f"红球命中{c['red_hits']}个[{hit_str}] 蓝球{'✅' if c['blue_hit'] else '❌'} | "
            f"{c['prize_name']}"
        )

    winnings = calc_total_winnings(comparison)
    if has_winning(comparison):
        from prize_checker import get_winning_results
        win_summary = "、".join(f"第{r['index']}组({r['prize_name']})" for r in get_winning_results(comparison))
        log.info(f"🎉 补发：本期中奖！{win_summary}，奖金 {winnings} 元")
    else:
        log.info("补发：本期未中奖")

    # 4. 余额：扣 40 元购注（这期从未扣过）+ 加中奖
    new_balance = CURRENT_BALANCE - COST_PER_DRAW + winnings
    log.info(f"💰 补发余额变动: {CURRENT_BALANCE}元 - {COST_PER_DRAW}元(购注)"
             f" + {winnings}元(中奖) = {new_balance}元")

    # 5. 发送补发邮件（标题与正文标注"补发"）
    draw_info = {
        "issue": TARGET_ISSUE,
        "date": DRAW_DATE,
        "reds": DRAW_REDS,
        "blue": DRAW_BLUE,
    }
    # 注入补发标记到 comparison，供邮件识别（send_comparison_report 不可改签名，
    # 这里通过环境变量传递补发标记）
    import os
    os.environ["SSQ_BACKFILL"] = "1"

    email_ok = send_comparison_report(
        comparison, draw_info,
        next_predictions=[],      # 补发邮件不含下期预测（下期预测已由正常流程发出）
        next_issue="",
        balance=new_balance,
        cost=COST_PER_DRAW,
        winnings=winnings,
        initial_balance=INITIAL_BALANCE,
    )

    if email_ok:
        log.info(f"✅ 补发邮件已发送（第 {TARGET_ISSUE} 期）")
        # 更新 state.json 余额，使补发生效
        import json
        with open("state.json", "r", encoding="utf-8") as f:
            state = json.load(f)
        state["balance"] = new_balance
        with open("state.json", "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=2)
        log.info(f"✅ state.json 余额已更新为 {new_balance} 元")
    else:
        log.error("❌ 补发邮件发送失败")
        sys.exit(1)

    log.info("补发任务完成")


if __name__ == "__main__":
    main()
