"""双色球预测复盘分析 — 从历史日志挖掘"20组预测 → 当期中奖号"的规律

分析目标：
1. 覆盖度：20组号码去重后能否覆盖当期 6红1蓝
2. 频次共识：号码在20组中出现的频次，与它是否真中奖之间的关系
3. 回测"共识选号法"：从20组浓缩出的1组精华号，命中数 vs 单组平均/最佳
"""
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path

LOG_PATH = Path(__file__).parent / "logs" / "ssq.log"

# ── 日志解析正则 ──
RE_ISSUE = re.compile(r"第\s*(\d+)\s*期开奖")
RE_DRAW = re.compile(r"开奖号码:\s*([\d ]+?)\s*\+\s*(\d+)")
RE_GROUP = re.compile(
    r"第(\d+)组\[(.*?)\]:\s*预测红\[([\d ]*)\]\s*蓝\[(\d+)\]\s*\|\s*"
    r"红球命中(\d+)个\[([\d ]*|无)\]\s*蓝球(✅|❌)\s*\|\s*(.+?)\s*$"
)


def _ints(s: str) -> list:
    return [int(x) for x in s.split() if x and x != "无"]


def parse_log(path: Path) -> list:
    """解析日志，返回每期结构化数据"""
    draws = []
    cur = None
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            m = RE_ISSUE.search(line)
            if m:
                if cur and cur["groups"] and cur["reds"]:
                    draws.append(cur)
                cur = {"issue": m.group(1), "reds": [], "blue": None, "groups": []}
                continue
            if cur is None:
                continue
            m = RE_DRAW.search(line)
            if m and not cur["reds"]:
                cur["reds"] = _ints(m.group(1))
                cur["blue"] = int(m.group(2))
                continue
            m = RE_GROUP.search(line)
            if m:
                idx, strategy, pred_reds, pred_blue, hits, hit_reds, blue_flag, prize = m.groups()
                cur["groups"].append({
                    "index": int(idx),
                    "strategy": strategy,
                    "reds": _ints(pred_reds),
                    "blue": int(pred_blue),
                    "red_hits": int(hits),
                    "hit_reds": _ints(hit_reds),
                    "blue_hit": blue_flag == "✅",
                    "prize": prize,
                })
    if cur and cur["groups"] and cur["reds"]:
        draws.append(cur)
    # 去重（同一期可能因重启被记录多次，保留最后一次）
    dedup = {}
    for d in draws:
        dedup[d["issue"]] = d
    return sorted(dedup.values(), key=lambda x: x["issue"])


def analyze_coverage(draws):
    """分析1：覆盖度"""
    print("\n" + "=" * 60)
    print("【分析1】20组号码去重后的覆盖度")
    print("=" * 60)
    red_full, blue_full = 0, 0
    red_cover_ratio, blue_cover_ratio = [], []
    red_union_size = []
    for d in draws:
        union_red = set()
        union_blue = set()
        for g in d["groups"]:
            union_red.update(g["reds"])
            union_blue.add(g["blue"])
        win_red = set(d["reds"])
        covered_red = win_red & union_red
        red_cover_ratio.append(len(covered_red) / 6)
        blue_cover_ratio.append(1 if d["blue"] in union_blue else 0)
        red_union_size.append(len(union_red))
        if covered_red == win_red:
            red_full += 1
        if d["blue"] in union_blue:
            blue_full += 1
    n = len(draws)
    print(f"样本期数: {n}")
    print(f"红球【完全覆盖6个】的期数: {red_full}/{n} ({red_full/n*100:.1f}%)")
    print(f"红球平均覆盖率: {sum(red_cover_ratio)/n*100:.1f}% (平均命中 "
          f"{sum(r*n_ for r, n_ in zip(red_cover_ratio, [6]*n))/n:.2f}/6 个)")
    print(f"蓝球【被覆盖】的期数: {blue_full}/{n} ({blue_full/n*100:.1f}%)")
    print(f"20组红球去重后平均含 {sum(red_union_size)/n:.1f} 个不同号码 (总共33个)")


def analyze_frequency(draws):
    """分析2：频次共识 — 号码在20组中出现频次 与 是否中奖 的关系"""
    print("\n" + "=" * 60)
    print("【分析2】频次共识：号码在20组里出现越频繁，越容易中奖吗？")
    print("=" * 60)
    win_freq, lose_freq = [], []
    # 按频次分桶统计中奖率
    bucket_win = Counter()
    bucket_total = Counter()
    blue_win_freq, blue_lose_freq = [], []
    for d in draws:
        red_count = Counter()
        blue_count = Counter()
        for g in d["groups"]:
            red_count.update(g["reds"])
            blue_count[g["blue"]] += 1
        win_red = set(d["reds"])
        for num, freq in red_count.items():
            bucket_total[freq] += 1
            if num in win_red:
                win_freq.append(freq)
                bucket_win[freq] += 1
            else:
                lose_freq.append(freq)
        # 蓝球
        for num, freq in blue_count.items():
            if num == d["blue"]:
                blue_win_freq.append(freq)
            else:
                blue_lose_freq.append(freq)

    avg_win = sum(win_freq) / len(win_freq) if win_freq else 0
    avg_lose = sum(lose_freq) / len(lose_freq) if lose_freq else 0
    print(f"中奖红球 在20组中的平均出现频次: {avg_win:.2f} 次")
    print(f"未中奖红球 在20组中的平均出现频次: {avg_lose:.2f} 次")
    print(f"→ 差异: {avg_win - avg_lose:+.2f} 次 "
          f"({'高频号更易中奖 ✅' if avg_win > avg_lose else '无明显正相关 ❌'})")

    print("\n红球按【出现频次】分桶的实际中奖命中率：")
    print(f"  {'频次':>4} | {'出现该频次的号码数':>16} | {'其中真中奖':>10} | {'中奖率':>7}")
    for freq in sorted(bucket_total):
        tot = bucket_total[freq]
        win = bucket_win[freq]
        print(f"  {freq:>4} | {tot:>16} | {win:>10} | {win/tot*100:>6.1f}%")

    bw = sum(blue_win_freq) / len(blue_win_freq) if blue_win_freq else 0
    bl = sum(blue_lose_freq) / len(blue_lose_freq) if blue_lose_freq else 0
    print(f"\n中奖蓝球 平均出现频次: {bw:.2f} | 未中奖蓝球: {bl:.2f} | 差异: {bw-bl:+.2f}")


def backtest_consensus(draws):
    """分析3：回测共识选号法"""
    print("\n" + "=" * 60)
    print("【分析3】回测：从20组浓缩出1组'共识精华号'，命中如何？")
    print("=" * 60)
    consensus_red_hits, consensus_blue_hit = [], 0
    best_single, avg_single = [], []
    consensus_ge_best = 0
    for d in draws:
        red_count = Counter()
        blue_count = Counter()
        for g in d["groups"]:
            red_count.update(g["reds"])
            blue_count[g["blue"]] += 1
        # 共识红球：频次最高的6个（频次相同按号码小者优先，保证可复现）
        top_reds = sorted(red_count.items(), key=lambda x: (-x[1], x[0]))[:6]
        consensus_reds = set(n for n, _ in top_reds)
        # 共识蓝球：频次最高（同频取小号）
        consensus_blue = sorted(blue_count.items(), key=lambda x: (-x[1], x[0]))[0][0]

        hit = len(consensus_reds & set(d["reds"]))
        consensus_red_hits.append(hit)
        if consensus_blue == d["blue"]:
            consensus_blue_hit += 1

        single_hits = [g["red_hits"] for g in d["groups"]]
        best_single.append(max(single_hits))
        avg_single.append(sum(single_hits) / len(single_hits))
        if hit >= max(single_hits):
            consensus_ge_best += 1

    n = len(draws)
    print(f"样本期数: {n}")
    print(f"\n红球命中数对比（每期6个红球，满分6）：")
    print(f"  · 共识精华号 平均命中: {sum(consensus_red_hits)/n:.2f} 个")
    print(f"  · 20组单组   平均命中: {sum(avg_single)/n:.2f} 个")
    print(f"  · 20组最佳组 平均命中: {sum(best_single)/n:.2f} 个")
    print(f"\n共识号命中分布: {dict(sorted(Counter(consensus_red_hits).items()))}")
    print(f"共识号 ≥ 当期最佳单组 的期数: {consensus_ge_best}/{n} ({consensus_ge_best/n*100:.1f}%)")
    print(f"\n蓝球：共识蓝球命中 {consensus_blue_hit}/{n} 期 ({consensus_blue_hit/n*100:.1f}%)")
    # 单组蓝球命中基准
    single_blue = sum(1 for d in draws for g in d["groups"] if g["blue_hit"]) / (n * 20)
    print(f"      单组随机蓝球命中率基准约: {single_blue*100:.1f}% (每期20组平均)")


def analyze_strategy(draws):
    """分析4：各策略的平均命中表现"""
    print("\n" + "=" * 60)
    print("【分析4】20个策略位/策略类型的平均红球命中排行")
    print("=" * 60)
    strat_hits = defaultdict(list)
    pos_hits = defaultdict(list)
    for d in draws:
        for g in d["groups"]:
            strat_hits[g["strategy"]].append(g["red_hits"])
            pos_hits[g["index"]].append(g["red_hits"])
    print("\n按策略类型（平均红球命中数）：")
    rank = sorted(strat_hits.items(), key=lambda x: -sum(x[1]) / len(x[1]))
    for s, hits in rank:
        print(f"  {s:<14} 平均 {sum(hits)/len(hits):.2f} 个  (样本{len(hits)})")


def analyze_topk(draws):
    """分析5：频次Top-K候选池 — 用K个高频号能覆盖几个中奖红球"""
    print("\n" + "=" * 60)
    print("【分析5】频次Top-K高频号池的命中密度（K个号覆盖几个中奖红球）")
    print("=" * 60)
    print(f"  {'取前K个高频号':>12} | {'平均覆盖中奖红球':>14} | {'命中密度':>8} | {'≥4个中奖号的期数':>16}")
    for k in [6, 8, 10, 12, 15]:
        cover, ge4 = [], 0
        for d in draws:
            red_count = Counter()
            for g in d["groups"]:
                red_count.update(g["reds"])
            topk = set(n for n, _ in sorted(red_count.items(), key=lambda x: (-x[1], x[0]))[:k])
            c = len(topk & set(d["reds"]))
            cover.append(c)
            if c >= 4:
                ge4 += 1
        n = len(draws)
        avg = sum(cover) / n
        print(f"  Top-{k:<8} | {avg:>10.2f}/6    | {avg/k*100:>6.1f}% | {ge4:>8}/{n} ({ge4/n*100:.0f}%)")
    # 基准：随机取10个号的命中密度
    import random as _r
    base = []
    for d in draws:
        pick = set(_r.sample(range(1, 34), 10))
        base.append(len(pick & set(d["reds"])))
    print(f"\n  对照·随机选10个号 平均覆盖中奖红球: {sum(base)/len(base):.2f}/6 (密度 {sum(base)/len(base)/10*100:.1f}%)")


def main():
    if not LOG_PATH.exists():
        print(f"日志文件不存在: {LOG_PATH}")
        sys.exit(1)
    draws = parse_log(LOG_PATH)
    print(f"成功解析 {len(draws)} 期完整对比数据")
    if not draws:
        print("未解析到数据，请检查日志格式")
        sys.exit(1)
    print(f"期号范围: {draws[0]['issue']} ~ {draws[-1]['issue']}")
    analyze_coverage(draws)
    analyze_frequency(draws)
    backtest_consensus(draws)
    analyze_strategy(draws)
    analyze_topk(draws)


if __name__ == "__main__":
    main()
