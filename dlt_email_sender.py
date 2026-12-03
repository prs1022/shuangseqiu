"""大乐透邮件推送 — 本期开奖对比与下期预测。"""
import smtplib
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText

from config import SMTP_SERVER, SMTP_PORT, SENDER_EMAIL, SENDER_AUTH_CODE, RECEIVER_EMAIL
from dlt_prize_checker import has_winning, get_winning_results
from logger import log


def _ball_html(num: int, color: str, hit: bool = False) -> str:
    background = "#27ae60" if hit else color
    return (
        f'<span style="display:inline-block;width:28px;height:28px;line-height:28px;'
        f'text-align:center;border-radius:50%;background:{background};color:#fff;'
        f'font-size:13px;margin:2px 4px 2px 0;">{num:02d}</span>'
    )


def _numbers_html(numbers: list[int], color: str, hits: list[int] = None) -> str:
    hits = hits or []
    return "".join(_ball_html(num, color, num in hits) for num in numbers)


def _build_consensus_html(consensus: dict, next_issue: str) -> str:
    if not consensus or not consensus.get("top5_front"):
        return ""
    front = _numbers_html(consensus["top5_front"], "#e74c3c")
    back = _numbers_html(consensus.get("top2_back", []), "#3498db")
    pool = _numbers_html(consensus.get("top10_front", []), "#c0392b")
    rows = ""
    frequencies = consensus.get("front_freq", [])[:10]
    max_count = frequencies[0][1] if frequencies else 1
    for num, count in frequencies:
        width = int(count / max_count * 100)
        rows += (
            '<tr style="background:#fff;">'
            f'<td style="padding:3px 6px;text-align:center;">{_ball_html(num, "#e74c3c")}</td>'
            f'<td style="padding:3px 6px;"><div style="background:#e74c3c;height:14px;'
            f'width:{width}%;border-radius:3px;"></div></td>'
            f'<td style="padding:3px 6px;text-align:center;color:#666;">{count}次</td></tr>'
        )
    return f"""
    <hr style="border:none;border-top:1px solid #eee;margin:20px 0;">
    <h3 style="color:#333;">引擎共识号码（第 {next_issue} 期）</h3>
    <p style="font-size:12px;color:#888;line-height:1.6;">仅统计上述20组预测的出现频次，用于浓缩展示，不代表命中概率提升。</p>
    <div style="background:#fff9e6;padding:15px;border-radius:8px;margin:10px 0;border-left:4px solid #f39c12;">
        <p style="margin:4px 0;font-size:14px;"><strong>单注共识（Top5前区 + Top2后区）</strong></p>
        <div style="line-height:32px;white-space:nowrap;">{front}</div>
        <div style="line-height:32px;white-space:nowrap;">{back}</div>
        <p style="margin:12px 0 4px 0;font-size:14px;"><strong>前区频次池（Top10）</strong></p>
        <div style="line-height:32px;">{pool}</div>
    </div>
    <table style="width:100%;border-collapse:collapse;margin:10px 0;font-size:13px;">
        <tr style="background:#2c3e50;color:#fff;"><th style="padding:6px;width:60px;">前区号码</th><th style="padding:6px;">出现频次（共20组）</th><th style="padding:6px;width:60px;">次数</th></tr>
        {rows}
    </table>
    """


def _build_html(results: list[dict], draw_info: dict,
                next_predictions: list[dict] = None, next_consensus: dict = None,
                next_issue: str = "", balance: float = None, cost: int = None,
                winnings: int = None, initial_balance: float = 10000) -> str:
    issue = draw_info["issue"]
    winning = has_winning(results)
    title = "大乐透中奖对比报告" if winning else "大乐透对比报告"
    draw_front = _numbers_html(draw_info["front"], "#e74c3c")
    draw_back = _numbers_html(draw_info["back"], "#3498db")
    html = f"""
    <html><body style="font-family:'PingFang SC','Microsoft YaHei',sans-serif;max-width:800px;margin:0 auto;padding:20px;">
    <h2 style="color:#333;">{title} · 第 {issue} 期</h2>
    """
    if balance is not None:
        profit = balance - initial_balance
        profit_text = f"+{profit:,.0f}" if profit >= 0 else f"{profit:,.0f}"
        draw_profit = winnings - cost if winnings is not None and cost is not None else None
        draw_profit_text = ""
        if draw_profit is not None:
            draw_profit_text = f" | 本期: {draw_profit:+,}元"
        html += f"""
        <div style="background:linear-gradient(135deg,#16a085,#2980b9);padding:20px;border-radius:10px;margin:15px 0;color:#fff;">
            <p style="margin:0 0 5px 0;font-size:14px;">大乐透虚拟余额（独立账户）</p>
            <p style="margin:0;font-size:32px;font-weight:bold;">¥{balance:,.0f}</p>
            <p style="margin:5px 0 0 0;font-size:13px;">累计盈亏: {profit_text}元{draw_profit_text}</p>
        </div>
        """
    html += f"""
    <div style="background:#f0f7ff;padding:15px;border-radius:8px;margin:15px 0;">
        <p style="margin:5px 0;font-size:16px;"><strong>开奖日期:</strong> {draw_info['date']}</p>
        <p style="margin:8px 0 4px 0;font-size:13px;color:#666;">前区</p>
        <div style="line-height:32px;white-space:nowrap;">{draw_front}</div>
        <p style="margin:8px 0 4px 0;font-size:13px;color:#666;">后区</p>
        <div style="line-height:32px;white-space:nowrap;">{draw_back}</div>
    </div>
    """
    winners = get_winning_results(results)
    if winners:
        summary = "、".join(f"第{r['index']}组({r['prize_name']})" for r in winners)
        html += f"""
        <div style="background:#fff3cd;padding:15px;border-radius:8px;margin:15px 0;border-left:4px solid #ffc107;">
            <p style="margin:0;color:#856404;font-size:16px;font-weight:bold;">本期命中：{summary}</p>
        </div>
        """

    html += """
    <h3 style="color:#333;">本期预测对比</h3>
    <p style="font-size:12px;color:#888;">绿色号码为命中号，浅黄色卡片为中奖组。</p>
    """
    for result in results:
        won = bool(result["prize_level"])
        html += f"""
        <div style="background:{'#fff9e6' if won else '#fff'};padding:12px;margin:10px 0;border:1px solid {'#f1c40f' if won else '#e8e8e8'};border-radius:8px;">
            <p style="margin:0 0 8px 0;font-size:15px;color:#2c3e50;"><strong>第{result['index']}组 · {result.get('strategy_name', '')}</strong></p>
            <div style="line-height:32px;white-space:nowrap;">{_numbers_html(result['front'], '#e74c3c', result['hit_fronts'])}</div>
            <div style="line-height:32px;white-space:nowrap;">{_numbers_html(result['back'], '#3498db', result['hit_backs'])}</div>
            <p style="margin:8px 0 0 0;font-size:13px;color:#666;">前区命中 {result['front_hits']} 个 · 后区命中 {result['back_hits']} 个 · <strong>{result['prize_name']}</strong></p>
            <p style="margin:8px 0 0 0;font-size:12px;color:#666;line-height:1.6;word-break:break-all;">原因：{result.get('reason', '')}</p>
        </div>
        """
    total = len(results)
    average = sum(r["front_hits"] for r in results) / total if total else 0
    back_hits = sum(r["back_hits"] for r in results)
    html += f"""
    <div style="background:#f8f9fa;padding:15px;border-radius:8px;margin:15px 0;font-size:14px;color:#666;">
        平均前区命中 {average:.1f} 个 | 后区合计命中 {back_hits} 个 | 中奖 {len(winners)}/{total} 组
    </div>
    """

    if next_predictions:
        html += f"""
        <hr style="border:none;border-top:1px solid #eee;margin:20px 0;">
        <h3 style="color:#333;">下期预测号码<br><span style="font-size:14px;color:#666;">第 {next_issue} 期</span></h3>
        """
        for index, prediction in enumerate(next_predictions, 1):
            html += f"""
            <div style="background:#fff;padding:12px;margin:10px 0;border:1px solid #e8e8e8;border-radius:8px;">
                <p style="margin:0 0 8px 0;font-size:15px;color:#2c3e50;"><strong>第{index}组 · {prediction.get('strategy_name', '')}</strong></p>
                <div style="line-height:32px;white-space:nowrap;">{_numbers_html(prediction['front'], '#e74c3c')}</div>
                <div style="line-height:32px;white-space:nowrap;">{_numbers_html(prediction['back'], '#3498db')}</div>
                <p style="margin:8px 0 0 0;font-size:12px;color:#666;line-height:1.6;word-break:break-all;">原因：{prediction.get('reason', '')}</p>
            </div>
            """
    html += _build_consensus_html(next_consensus, next_issue)
    html += f"""
    <hr style="border:none;border-top:1px solid #eee;margin:20px 0;">
    <p style="font-size:12px;color:#999;line-height:1.6;">本邮件由彩票预测系统自动发送。大乐透按现行七奖级规则核对，奖金优先采用当期官方实际单注奖金；结果仅供学习娱乐，不构成投注建议。</p>
    <p style="font-size:12px;color:#999;">发送时间: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}</p>
    </body></html>
    """
    return html


def send_comparison_report(results: list[dict], draw_info: dict,
                           next_predictions: list[dict] = None, next_consensus: dict = None,
                           next_issue: str = "", balance: float = None, cost: int = None,
                           winnings: int = None, initial_balance: float = 10000) -> bool:
    winning = has_winning(results)
    subject = f"大乐透第{draw_info['issue']}期{'中奖' if winning else '对比'}报告"
    if winning:
        prizes = "、".join(r["prize_name"] for r in get_winning_results(results))
        subject += f" — {prizes}"
    html = _build_html(
        results, draw_info, next_predictions=next_predictions,
        next_consensus=next_consensus, next_issue=next_issue, balance=balance,
        cost=cost, winnings=winnings, initial_balance=initial_balance,
    )
    try:
        message = MIMEMultipart("alternative")
        message["Subject"] = subject
        message["From"] = SENDER_EMAIL
        message["To"] = RECEIVER_EMAIL
        message.attach(MIMEText(html, "html", "utf-8"))
        with smtplib.SMTP_SSL(SMTP_SERVER, SMTP_PORT, timeout=30) as server:
            server.login(SENDER_EMAIL, SENDER_AUTH_CODE)
            server.sendmail(SENDER_EMAIL, RECEIVER_EMAIL, message.as_string())
        log.info(f"大乐透邮件已发送: {subject}")
        return True
    except Exception as e:
        log.error(f"大乐透邮件发送失败: {e}")
        return False
