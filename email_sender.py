"""邮件发送 — 每期开奖后发送对比报告（含下期预测）"""
import os
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from datetime import datetime

from config import SMTP_SERVER, SMTP_PORT, SENDER_EMAIL, SENDER_AUTH_CODE, RECEIVER_EMAIL
from logger import log
from analyzer import build_pool_shift_recommendations
from prize_checker import has_winning, get_winning_results, PRIZE_NAMES


def _is_backfill() -> bool:
    """是否为补发邮件（由 backfill 脚本通过环境变量标记）"""
    return os.environ.get("SSQ_BACKFILL") == "1"


def _ball_html(num: int, color: str, hit: bool = False) -> str:
    """生成适合手机卡片的固定尺寸号码球。"""
    bg = "#27ae60" if hit else color
    return (
        f'<span style="display:inline-block;width:28px;height:28px;line-height:28px;'
        f'text-align:center;border-radius:50%;background:{bg};color:#fff;'
        f'font-size:13px;margin:2px 4px 2px 0;">{num:02d}</span>'
    )


def _build_consensus_html(consensus: dict, next_issue: str = "") -> str:
    """构建'引擎共识精华号'区段 HTML（基于20组频次投票）"""
    if not consensus or not consensus.get("top6_reds"):
        return ""

    def _ball(num: int, color: str) -> str:
        return (f'<span style="background:{color};color:#fff;padding:2px 8px;'
                f'border-radius:50%;margin:0 2px;font-size:14px;">{num:02d}</span>')

    top6 = consensus["top6_reds"]
    blue = consensus.get("top6_blue", 0)
    top10 = consensus.get("top10_reds", [])
    red_freq = consensus.get("red_freq", [])[:10]

    top6_html = " ".join(_ball(x, "#e74c3c") for x in top6)
    blue_html = _ball(blue, "#3498db") if blue else ""
    top10_html = " ".join(_ball(x, "#c0392b") for x in top10)

    # 频次条形表
    freq_rows = ""
    max_c = red_freq[0][1] if red_freq else 1
    for num, c in red_freq:
        pct = int(c / max_c * 100) if max_c else 0
        freq_rows += (
            f'<tr style="background:#fff;">'
            f'<td style="padding:3px 6px;text-align:center;">{_ball(num, "#e74c3c")}</td>'
            f'<td style="padding:3px 6px;"><div style="background:#e74c3c;height:14px;'
            f'width:{pct}%;border-radius:3px;"></div></td>'
            f'<td style="padding:3px 6px;text-align:center;color:#666;">{c}次</td></tr>'
        )

    return f"""
    <hr style="border:none;border-top:1px solid #eee;margin:20px 0;">
    <h3 style="color:#333;">🎯 引擎共识精华号（第 {next_issue} 期）</h3>
    <p style="font-size:12px;color:#888;margin:4px 0 12px 0;">
        基于上述20组号码的频次投票提炼：号码被越多组选中，历史回测命中概率越高（出现≥7次时中奖率超60%）。此为独立参考层，不构成投注建议。
    </p>
    <div style="background:#fff9e6;padding:15px;border-radius:8px;margin:10px 0;border-left:4px solid #f39c12;">
        <p style="margin:4px 0;font-size:14px;"><strong>⭐ 单注推荐（Top6红 + 高频蓝）:</strong></p>
        <p style="margin:6px 0;font-size:18px;">{top6_html} {blue_html}</p>
        <p style="margin:12px 0 4px 0;font-size:14px;"><strong>🔟 复式缩水池（Top10红）:</strong></p>
        <p style="margin:6px 0;font-size:16px;">{top10_html}</p>
    </div>
    <table style="width:100%;border-collapse:collapse;margin:10px 0;font-size:13px;">
        <tr style="background:#2c3e50;color:#fff;">
            <th style="padding:6px;width:60px;">号码</th>
            <th style="padding:6px;">出现频次（共20组）</th>
            <th style="padding:6px;width:60px;">次数</th>
        </tr>
        {freq_rows}
    </table>
    """


def _build_pool_shift_html(consensus: dict, next_issue: str = "") -> str:
    """构建适合手机阅读的'缩水池修正推荐'卡片区段。"""
    recommendations = build_pool_shift_recommendations(consensus)
    if not recommendations:
        return ""

    original_reds = set(consensus["top6_reds"])
    cards = ""
    for index, rec in enumerate(recommendations, 1):
        reds_html = "".join(
            _ball_html(num, "#e67e22" if num not in original_reds else "#e74c3c")
            for num in rec["reds"]
        )
        blue_html = _ball_html(rec["blue"], "#3498db") if rec["blue"] else "—"
        cards += f"""
        <div style="background:#fff;padding:12px;margin:10px 0;border:1px solid #e8e8e8;border-radius:8px;">
            <p style="margin:0 0 8px 0;font-size:15px;color:#2c3e50;"><strong>第{index}组 · {rec['name']}</strong></p>
            <p style="margin:4px 0;font-size:13px;color:#666;">红球</p>
            <div style="line-height:32px;white-space:nowrap;">{reds_html}</div>
            <p style="margin:8px 0 4px 0;font-size:13px;color:#666;">蓝球&nbsp;&nbsp;{blue_html}&nbsp;&nbsp;<strong>{rec['blue_label']}</strong></p>
            <p style="margin:6px 0 0 0;font-size:12px;color:#888;line-height:1.5;">蓝球依据：{rec['blue_reason']}</p>
            <p style="margin:8px 0 0 0;font-size:12px;color:#777;line-height:1.5;">红球修正：{rec['note']}</p>
        </div>
        """

    return f"""
    <hr style="border:none;border-top:1px solid #eee;margin:20px 0;">
    <h3 style="color:#333;font-size:18px;line-height:1.4;">🔧 缩水池修正推荐<br><span style="font-size:14px;color:#666;">第 {next_issue} 期 · 5组折中覆盖</span></h3>
    <p style="font-size:12px;color:#888;margin:4px 0 12px 0;line-height:1.6;">
        红球按1、2、2、3、3个号码梯度修正，橙色为修正号；蓝球分别采用共识、近30期热号、近100期热号、长遗漏和上期邻号，并自动去重。走势仅用于分散选择，不代表命中提升。
    </p>
    {cards}
    """


def _get_independent_winnings(settle: dict) -> list[dict]:
    """提取精华号与修正推荐的中奖组，供正文和邮件主题使用。"""
    if not settle:
        return []
    winners = []
    if settle.get("prize_level"):
        winners.append({"label": "精华号", "prize_name": settle["prize_name"]})
    for r in settle.get("pool_shift_results", []):
        if r.get("prize_level"):
            winners.append({"label": f"修正第{r['index']}组", "prize_name": r["prize_name"]})
    return winners


def _build_consensus_settle_html(settle: dict) -> str:
    """构建精华号与5组修正推荐的独立账户战绩。"""
    if not settle:
        return ""

    reds_html = "".join(
        _ball_html(x, "#e74c3c", hit=(x in settle["hit_reds"]))
        for x in settle["top6_reds"]
    )
    blue_html = _ball_html(settle["cons_blue"], "#3498db", hit=settle["blue_hit"])
    total_cost = settle.get("total_cost", settle["cost"])
    total_winnings = settle.get("total_winnings", settle["winnings"])
    profit = total_winnings - total_cost
    profit_str = f"+{profit:,}" if profit >= 0 else f"{profit:,}"
    profit_color = "#27ae60" if profit >= 0 else "#e74c3c"
    prize_color = "#e74c3c" if settle["prize_level"] else "#999"

    shift_cards = ""
    for r in settle.get("pool_shift_results", []):
        shift_reds = "".join(
            _ball_html(x, "#e74c3c", hit=(x in r["hit_reds"])) for x in r["reds"]
        )
        shift_blue = _ball_html(r["blue"], "#3498db", hit=r["blue_hit"])
        won = bool(r["prize_level"])
        card_bg = "#fff9e6" if won else "#fff"
        border_color = "#f1c40f" if won else "#e8e8e8"
        shift_prize_color = "#e74c3c" if won else "#999"
        shift_cards += f"""
        <div style="background:{card_bg};padding:12px;margin:10px 0;border:1px solid {border_color};border-radius:8px;">
            <p style="margin:0 0 8px 0;font-size:15px;color:#2c3e50;"><strong>修正第{r['index']}组 · {r['name']}</strong></p>
            <div style="line-height:32px;white-space:nowrap;">{shift_reds}</div>
            <p style="margin:8px 0 4px 0;font-size:13px;color:#666;">蓝球&nbsp;&nbsp;{shift_blue}&nbsp;&nbsp;{r['blue_label']}</p>
            <p style="margin:8px 0 0 0;font-size:13px;color:#666;">
                红球命中 {r['red_hits']} 个&nbsp;·&nbsp;<span style="color:{shift_prize_color};font-weight:bold;">{r['prize_name']}</span>
                &nbsp;·&nbsp;奖金 {r['winnings']} 元
            </p>
        </div>
        """

    return f"""
    <div style="background:#eef7ff;padding:12px;border-radius:8px;margin:15px 0;border-left:4px solid #3498db;">
        <p style="margin:4px 0;font-size:16px;"><strong>🎯 本期精华号 + 修正推荐战绩</strong></p>
        <p style="margin:6px 0;font-size:13px;color:#666;line-height:1.6;">
            精华号1注2元 + 修正推荐5注10元，共6注12元；绿色为命中号码。
        </p>
        <div style="background:{'#fff9e6' if settle['prize_level'] else '#fff'};padding:12px;margin:10px 0;border:1px solid #e8e8e8;border-radius:8px;">
            <p style="margin:0 0 8px 0;font-size:15px;color:#2c3e50;"><strong>⭐ 引擎共识精华号</strong></p>
            <div style="line-height:32px;white-space:nowrap;">{reds_html}</div>
            <p style="margin:8px 0 4px 0;font-size:13px;color:#666;">蓝球&nbsp;&nbsp;{blue_html}</p>
            <p style="margin:8px 0 0 0;font-size:13px;color:#666;">
                红球命中 {settle['red_hits']} 个&nbsp;·&nbsp;<span style="color:{prize_color};font-weight:bold;">{settle['prize_name']}</span>
                &nbsp;·&nbsp;奖金 {settle['winnings']} 元
            </p>
        </div>
        {shift_cards}
        <p style="margin:12px 4px 4px 4px;font-size:14px;color:#555;line-height:1.7;">
            本期：成本 {total_cost} 元，奖金 {total_winnings} 元，盈亏 <span style="color:{profit_color};font-weight:bold;">{profit_str} 元</span><br>
            💰 独立账户余额：<strong>¥{settle['new_balance']:,.0f}</strong>
        </p>
    </div>
    """


def _build_html(results: list[dict], draw_info: dict,
                next_predictions: list[dict] = None,
                next_consensus: dict = None,
                consensus_settle: dict = None,
                next_issue: str = "",
                balance: float = None,
                cost: int = None,
                winnings: int = None,
                initial_balance: float = 10000) -> str:
    """构建对比报告 HTML 邮件内容"""
    issue = draw_info["issue"]
    date = draw_info["date"]
    blue_str = f"{draw_info['blue']:02d}"

    # 开奖号码
    red_balls_html = " ".join(
        f'<span style="background:#e74c3c;color:#fff;padding:2px 8px;'
        f'border-radius:50%;margin:0 2px;font-size:14px;">{x:02d}</span>'
        for x in draw_info["reds"]
    )
    blue_ball_html = (
        f'<span style="background:#3498db;color:#fff;padding:2px 8px;'
        f'border-radius:50%;margin:0 2px;font-size:14px;">{blue_str}</span>'
    )

    independent_winnings = _get_independent_winnings(consensus_settle)
    winning = has_winning(results) or bool(independent_winnings)
    status_icon = "🎉" if winning else "📋"
    backfill = _is_backfill()

    # 标题
    html = f"""
    <html><body style="font-family: 'PingFang SC', 'Microsoft YaHei', sans-serif; max-width: 800px; margin: 0 auto; padding: 20px;">
    <h2 style="color: #333;">{status_icon} 双色球第 {issue} 期对比报告</h2>
    """

    # 补发提示横幅
    if backfill:
        html += """
        <div style="background:#fff3cd; padding:12px 15px; border-radius:8px; margin:10px 0; border-left:4px solid #ffc107; color:#856404; font-size:13px;">
            ⚠️ <strong>补发邮件·系统停机漏报</strong>：本期开奖时系统处于停机状态，未及时对比与发送。此邮件为事后诚实补发（预测基于本期开奖前的历史数据重新生成）。
        </div>
        """

    # ── 余额区段（邮件顶部） ──
    if balance is not None:
        # 计算盈亏
        profit = balance - initial_balance  # 与初始额度对比
        if profit >= 0:
            profit_str = f"+{profit:,.0f}"
            profit_color = "#27ae60"
        else:
            profit_str = f"{profit:,.0f}"
            profit_color = "#e74c3c"

        # 本期盈亏
        if cost is not None and winnings is not None:
            draw_profit = winnings - cost
            if draw_profit >= 0:
                draw_profit_str = f"+{draw_profit:,}"
            else:
                draw_profit_str = f"{draw_profit:,}"
        else:
            draw_profit_str = ""

        html += f"""
        <div style="background: linear-gradient(135deg, #667eea 0%, #764ba2 100%); padding: 20px; border-radius: 10px; margin: 15px 0; color: #fff;">
            <p style="margin:0 0 5px 0; font-size:14px; opacity:0.9;">💰 虚拟余额</p>
            <p style="margin:0; font-size:32px; font-weight:bold;">¥{balance:,.0f}</p>
            <p style="margin:5px 0 0 0; font-size:13px; opacity:0.85;">
                累计盈亏: <span style="color:{profit_color}; font-weight:bold;">{profit_str}元</span>
                {"| 本期: " + draw_profit_str + "元" if draw_profit_str else ""}
            </p>
        </div>
        """

    # 开奖号码
    html += f"""
    <div style="background: #f0f7ff; padding: 15px; border-radius: 8px; margin: 15px 0;">
        <p style="margin:5px 0; font-size:16px;"><strong>开奖日期:</strong> {date}</p>
        <p style="margin:5px 0; font-size:20px;">
            <strong>开奖号码:</strong>
            <span style="color:#e74c3c; font-weight:bold;">{red_balls_html}</span>
            <span style="color:#3498db; font-weight:bold;">{blue_ball_html}</span>
        </p>
    </div>
    """

    if winning:
        win_summary_parts = [
            f"第{r['index']}组({r['prize_name']})" for r in get_winning_results(results)
        ]
        win_summary_parts += [
            f"{r['label']}({r['prize_name']})" for r in independent_winnings
        ]
        win_summary = "、".join(win_summary_parts)
        html += f"""
        <div style="background: #fff3cd; padding: 15px; border-radius: 8px; margin: 15px 0; border-left: 4px solid #ffc107;">
            <p style="margin:0; color: #856404; font-size: 16px; font-weight: bold;">🎉 恭喜中奖！{win_summary}</p>
        </div>
        """

    # ── 预测对比详情（手机卡片布局）──
    html += """
    <h3 style="color:#333;">📊 预测对比详情</h3>
    <p style="font-size:12px;color:#888;margin:4px 0 10px 0;">绿色号码为命中号，浅黄色卡片为中奖组。</p>
    """

    for r in results:
        pred_reds_html = "".join(
            _ball_html(x, "#e74c3c", hit=(x in r["hit_reds"]))
            for x in r["reds"]
        )
        pred_blue_html = _ball_html(r["blue"], "#3498db", hit=r["blue_hit"])
        won = bool(r["prize_level"])
        card_bg = "#fff9e6" if won else "#fff"
        border_color = "#f1c40f" if won else "#e8e8e8"
        prize_color = "#e74c3c" if won else "#999"
        reason = r.get("reason", "")
        reason_html = (
            f'<p style="margin:8px 0 0 0;font-size:12px;color:#666;line-height:1.6;word-break:break-all;">'
            f'原因：{reason}</p>' if reason else ""
        )

        html += f"""
        <div style="background:{card_bg};padding:12px;margin:10px 0;border:1px solid {border_color};border-radius:8px;">
            <p style="margin:0 0 8px 0;font-size:15px;color:#2c3e50;"><strong>第{r['index']}组 · {r.get('strategy_name', '')}</strong></p>
            <div style="line-height:32px;white-space:nowrap;">{pred_reds_html}</div>
            <p style="margin:8px 0 4px 0;font-size:13px;color:#666;">蓝球&nbsp;&nbsp;{pred_blue_html}</p>
            <p style="margin:8px 0 0 0;font-size:13px;color:#666;">
                红球命中 {r['red_hits']} 个&nbsp;·&nbsp;<span style="color:{prize_color};font-weight:bold;">{r['prize_name']}</span>
            </p>
            {reason_html}
        </div>
        """

    # 统计
    total_preds = len(results)
    avg_red_hits = sum(r["red_hits"] for r in results) / total_preds if total_preds else 0
    blue_hits = sum(1 for r in results if r["blue_hit"])

    html += f"""
    <div style="background:#f8f9fa; padding:15px; border-radius:8px; margin:15px 0; font-size:14px; color:#666;">
        <p style="margin:3px 0;">📈 统计: 平均红球命中 {avg_red_hits:.1f} 个 | 蓝球命中 {blue_hits}/{total_preds} 组 |
        中奖组数 {len(get_winning_results(results))}/{total_preds}</p>
    </div>
    """

    # ── 本期共识号战绩（独立记账）──
    html += _build_consensus_settle_html(consensus_settle)

    # ── 下期预测区段（手机卡片布局）──
    if next_predictions:
        html += f"""
        <hr style="border:none;border-top:1px solid #eee;margin:20px 0;">
        <h3 style="color:#333;font-size:18px;line-height:1.4;">🔮 下期预测号码<br><span style="font-size:14px;color:#666;">第 {next_issue} 期</span></h3>
        """

        for i, p in enumerate(next_predictions, 1):
            reds_html = "".join(_ball_html(x, "#e74c3c") for x in p["reds"])
            blue_html = _ball_html(p["blue"], "#3498db")
            reason = p.get("reason", "")
            reason_html = (
                f'<p style="margin:8px 0 0 0;font-size:12px;color:#666;line-height:1.6;word-break:break-all;">'
                f'原因：{reason}</p>' if reason else ""
            )

            html += f"""
            <div style="background:#fff;padding:12px;margin:10px 0;border:1px solid #e8e8e8;border-radius:8px;">
                <p style="margin:0 0 8px 0;font-size:15px;color:#2c3e50;"><strong>第{i}组 · {p.get('strategy_name', '')}</strong></p>
                <div style="line-height:32px;white-space:nowrap;">{reds_html}</div>
                <p style="margin:8px 0 4px 0;font-size:13px;color:#666;">蓝球&nbsp;&nbsp;{blue_html}</p>
                {reason_html}
            </div>
            """

    # ── 引擎共识精华号区段 ──
    html += _build_consensus_html(next_consensus, next_issue)

    # ── 缩水池修正推荐区段 ──
    html += _build_pool_shift_html(next_consensus, next_issue)

    html += f"""
    <hr style="border:none;border-top:1px solid #eee;margin:20px 0;">
    <p style="font-size:12px; color:#999;">⚠️ 本邮件由双色球预测系统自动发送，仅供参考，不构成投注建议。</p>
    <p style="font-size:12px; color:#999;">发送时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
    </body></html>
    """

    return html


def send_comparison_report(results: list[dict], draw_info: dict,
                           next_predictions: list[dict] = None,
                           next_consensus: dict = None,
                           consensus_settle: dict = None,
                           next_issue: str = "",
                           balance: float = None,
                           cost: int = None,
                           winnings: int = None,
                           initial_balance: float = 10000) -> bool:
    """
    发送每期对比报告邮件

    参数:
        results: check_all_predictions 的返回值
        draw_info: {"issue": str, "date": str, "reds": [int], "blue": int}
        next_predictions: 下期预测号码列表（含 reason/strategy_name）
        next_consensus: 下期共识精华号（build_consensus 返回值）
        consensus_settle: 本期精华号与修正推荐结算详情（独立记账）
        next_issue: 下期期号
        balance: 当前虚拟余额
        cost: 本期购注花费
        winnings: 本期中奖金额
        initial_balance: 初始虚拟额度（用于计算累计盈亏）

    返回:
        True=发送成功, False=发送失败
    """
    independent_winnings = _get_independent_winnings(consensus_settle)
    winning = has_winning(results) or bool(independent_winnings)
    issue = draw_info["issue"]
    backfill = _is_backfill()

    subject = f"{'🎉中奖!' if winning else '📋'}双色球第{issue}期对比报告"
    if backfill:
        subject = "【补发】" + subject
    if winning:
        prize_parts = [r["prize_name"] for r in get_winning_results(results)]
        prize_parts += [f"{r['label']}{r['prize_name']}" for r in independent_winnings]
        subject += f" — {'、'.join(prize_parts)}"

    html_content = _build_html(results, draw_info,
                               next_predictions=next_predictions,
                               next_consensus=next_consensus,
                               consensus_settle=consensus_settle,
                               next_issue=next_issue,
                               balance=balance,
                               cost=cost,
                               winnings=winnings,
                               initial_balance=initial_balance)

    try:
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = SENDER_EMAIL
        msg["To"] = RECEIVER_EMAIL
        msg.attach(MIMEText(html_content, "html", "utf-8"))

        with smtplib.SMTP_SSL(SMTP_SERVER, SMTP_PORT) as server:
            server.login(SENDER_EMAIL, SENDER_AUTH_CODE)
            server.sendmail(SENDER_EMAIL, RECEIVER_EMAIL, msg.as_string())

        log.info(f"邮件已发送: {subject}")
        return True

    except Exception as e:
        log.error(f"邮件发送失败: {e}")
        return False
