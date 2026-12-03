"""双色球复式缩水池拟合分析 — 诊断共识池衰减原因，挖掘特征规律，滚动拟合最优权重

分析流程：
1. 诊断：70期样本拆成 前期/近期，对比共识Top10覆盖衰减 + 中奖号码冷热结构变化
2. 特征：在全量历史(3400+期)上计算各特征(热度/遗漏/重号/邻号)与真实中奖的关系
3. 拟合：滚动窗口(walk-forward)拟合约数组合，只用当期之前的数据选权重，下一期验证
   — 对比 基线(纯共识频次) / 随机 / 拟合算法 的Top10覆盖率
"""
import csv
from collections import Counter
from itertools import product
from pathlib import Path

from analyze_winnings import parse_log

ROOT = Path(__file__).parent
HIST_CSV = ROOT / "data" / "ssq_history.csv"
LOG_PATH = ROOT / "logs" / "ssq.log"
POOL_K = 10  # 复式缩水池大小


# ── 数据加载 ──

def load_history():
    rows = []
    with open(HIST_CSV, "r", encoding="utf-8") as f:
        reader = csv.reader(f)
        next(reader)  # header
        for row in reader:
            if len(row) < 8 or not row[0].strip():
                continue
            reds = [int(x) for x in row[2:8]]
            rows.append({"issue": row[0], "reds": reds, "blue": int(row[7])})
    rows.sort(key=lambda x: x["issue"])
    return rows


def build_features(hist):
    """为每期计算33个红球的特征（只使用该期之前的数据）

    特征含义：
    - hot10 / hot30: 近10/30期内出现次数（热度）
    - om: 遗漏期数（距上次出现隔了多少期，未出现记50）
    - rep: 是否上一期重号
    - nbr: 与上一期开奖号相邻(±1)的号码个数（斜连强度）
    """
    feats = []
    last_seen = {n: -1 for n in range(1, 34)}
    for i, d in enumerate(hist):
        prev = hist[i - 1]["reds"] if i > 0 else []
        prev_set = set(prev)
        hot10, hot30 = Counter(), Counter()
        for j in range(max(0, i - 10), i):
            hot10.update(hist[j]["reds"])
        for j in range(max(0, i - 30), i):
            hot30.update(hist[j]["reds"])
        f = {}
        for n in range(1, 34):
            om = (i - last_seen[n]) if last_seen[n] >= 0 else 50
            f[n] = {
                "hot10": hot10[n],
                "hot30": hot30[n],
                "om": min(om, 50),
                "rep": 1 if n in prev_set else 0,
                "nbr": sum(1 for p in prev if abs(p - n) == 1),
            }
        feats.append(f)
        for n in d["reds"]:
            last_seen[n] = i
    return feats


# ── 打分与选池 ──
# 分数 = a*共识频次 + b*近10热 + c*遗漏 + d*重号 + e*邻号
# 特征均归一化到大致同量级
WEIGHT_KEYS = ("cons", "hot10", "om", "rep", "nbr")


def norm_feats(f, cons=None):
    """把一期特征归一化成 (num -> 各特征归一值)"""
    out = {}
    for n in range(1, 34):
        x = f[n]
        out[n] = {
            "cons": (cons[n] / 20.0) if cons else 0.0,
            "hot10": x["hot10"] / 6.0,
            "om": x["om"] / 50.0,
            "rep": float(x["rep"]),
            "nbr": x["nbr"] / 2.0,
        }
    return out


def pick_pool(scored, k=POOL_K):
    """按分数取前k个号码（同分取小号，保证可复现）"""
    rank = sorted(scored.items(), key=lambda kv: (-kv[1], kv[0]))
    return set(n for n, _ in rank[:k])


def coverage(pool, win_reds):
    return len(pool & set(win_reds))


# ── 分析1：诊断共识池衰减 ──

def diagnose(log_draws, hist, hist_feats, issue_idx):
    print("=" * 62)
    print("【诊断】共识Top10池：前期 vs 近期，衰减在哪？")
    print("=" * 62)
    n = len(log_draws)
    split = n - 21  # 近21期（对应 consensus_tracking.csv 覆盖范围）
    for label, seg in (("前期", log_draws[:split]), ("近期", log_draws[split:])):
        covers, win_cons, win_hot, win_om, cold_hit = [], [], [], [], 0
        for d in seg:
            red_count = Counter()
            for g in d["groups"]:
                red_count.update(g["reds"])
            top10 = pick_pool(
                {num: red_count[num] for num in red_count}, POOL_K)
            covers.append(coverage(top10, d["reds"]))
            i = issue_idx[d["issue"]]
            f = hist_feats[i]
            for w in d["reds"]:
                win_cons.append(red_count.get(w, 0))
                win_hot.append(f[w]["hot10"])
                win_om.append(f[w]["om"])
                if f[w]["hot10"] <= 1:
                    cold_hit += 1
        m = len(seg)
        print(f"\n[{label}] {m}期 ({seg[0]['issue']}~{seg[-1]['issue']})")
        print(f"  共识Top10 平均覆盖中奖红球: {sum(covers)/m:.2f}/6 "
              f"(密度 {sum(covers)/m/POOL_K*100:.1f}%)")
        print(f"  中奖红球的 平均共识频次: {sum(win_cons)/len(win_cons):.2f}"
              f" | 近10期热度: {sum(win_hot)/len(win_hot):.2f}"
              f" | 遗漏: {sum(win_om)/len(win_om):.1f}")
        print(f"  中奖红球中『近10期出现≤1次』的冷号占比: "
              f"{cold_hit/len(win_hot)*100:.1f}%")
    print("\n→ 判断：若近期中奖号的热度/共识频次明显下降，说明开奖结构转冷，"
          "纯热号共识池必然失效。")


# ── 分析2：全历史特征规律 ──

def feature_curves(hist, hist_feats, start=60):
    print("\n" + "=" * 62)
    print(f"【特征规律】全历史 {len(hist)-start} 期：各特征取值 → 实际中奖率")
    print("=" * 62 + f"\n（基准：随机一个号的中奖率 = 6/33 = 18.2%）")

    buckets = {
        "hot10(近10期出现次数)": [(0,), (1,), (2,), (3,), (4, 99)],
        "om(遗漏期数)": [(0, 2), (3, 5), (6, 9), (10, 14), (15, 24), (25, 99)],
        "nbr(与上期相邻数)": [(0,), (1,), (2, 99)],
        "rep(上期重号)": [(0,), (1,)],
    }
    for feat_name, rules in buckets.items():
        key = feat_name.split("(")[0]
        stats = {r: [0, 0] for r in rules}  # [出现次数, 中奖次数]
        for i in range(start, len(hist)):
            win = set(hist[i]["reds"])
            for n in range(1, 34):
                v = hist_feats[i][n][key]
                for r in rules:
                    if len(r) == 1:
                        lo = hi = r[0]
                    else:
                        lo, hi = r
                    if lo <= v <= hi:
                        stats[r][0] += 1
                        if n in win:
                            stats[r][1] += 1
                        break
        print(f"\n  {feat_name}:")
        for r in rules:
            tot, win = stats[r]
            rng = f"{r[0]}~{r[1]}" if len(r) == 2 else f"={r[0]}"
            print(f"    取值{rng:>6}: 出现{tot:>6}次, 中奖率 {win/tot*100:5.1f}%")


# ── 分析3：滚动拟合 ──

def walk_forward(log_draws, issue_idx, train_w=30, grid=(-1, 0, 1, 2)):
    print("\n" + "=" * 62)
    print(f"【拟合】滚动验证：每期只用前{train_w}期数据选最优权重组合")
    print(f"        权重网格 {grid}^5 = {len(grid)**5} 组，目标=Top10平均覆盖")
    print("=" * 62)

    # 预计算每期归一化特征 + 中奖集合
    data = []
    for d in log_draws:
        i = issue_idx[d["issue"]]
        red_count = Counter()
        for g in d["groups"]:
            red_count.update(g["reds"])
        scored = norm_feats(hist_feats[i], cons=red_count)
        data.append((d["issue"], scored, set(d["reds"])))

    def pool_cover(entry, w):
        _, scored, win = entry
        s = {n: sum(w[k] * v[k] for k in WEIGHT_KEYS) for n, v in scored.items()}
        return coverage(pick_pool(s), win)

    wvectors = [dict(zip(WEIGHT_KEYS, w)) for w in product(grid, repeat=5)
                if any(w)]

    results = {"fit": [], "cons": []}
    for t in range(train_w, len(data)):
        train = data[t - train_w:t]
        best_w, best_c = None, -1
        for w in wvectors:
            c = sum(pool_cover(e, w) for e in train) / len(train)
            if c > best_c:
                best_c, best_w = c, w
        test = data[t]
        results["fit"].append(pool_cover(test, best_w))
        results["cons"].append(pool_cover(
            test, dict(zip(WEIGHT_KEYS, (1, 0, 0, 0, 0)))))
        if t == len(data) - 1:
            print(f"\n  最后一期({test[0]})拟合出的权重: "
                  + ", ".join(f"{k}={v:+d}" for k, v in best_w.items()))

    n = len(results["fit"])
    fit_avg = sum(results["fit"]) / n
    cons_avg = sum(results["cons"]) / n
    rand = POOL_K * 6 / 33
    print(f"\n  样本: {n}期 (剔除了前{train_w}期训练期)")
    print(f"  纯共识频次池   平均覆盖: {cons_avg:.2f}/6  (密度 {cons_avg/POOL_K*100:.1f}%)")
    print(f"  拟合算法池     平均覆盖: {fit_avg:.2f}/6  (密度 {fit_avg/POOL_K*100:.1f}%)")
    print(f"  随机10号基线   平均覆盖: {rand:.2f}/6  (密度 {rand/POOL_K*100:.1f}%)")
    fit_ge4 = sum(1 for c in results["fit"] if c >= 4)
    cons_ge4 = sum(1 for c in results["cons"] if c >= 4)
    print(f"  覆盖≥4个中奖红球: 拟合 {fit_ge4}/{n} ({fit_ge4/n*100:.0f}%)"
          f" | 纯共识 {cons_ge4}/{n} ({cons_ge4/n*100:.0f}%)")

    # 近21期细分表现
    last = n - 21
    if last > 0:
        fit_l = results["fit"][last:]
        cons_l = results["cons"][last:]
        print(f"\n  近21期细分: 拟合池 {sum(fit_l)/len(fit_l):.2f}/6"
              f" vs 纯共识池 {sum(cons_l)/len(cons_l):.2f}/6")
    return fit_avg, cons_avg


# ── 主流程 ──

if __name__ == "__main__":
    hist = load_history()
    hist_feats = build_features(hist)
    issue_idx = {d["issue"]: i for i, d in enumerate(hist)}

    log_draws = parse_log(LOG_PATH)
    print(f"历史 {len(hist)} 期 | 日志对比 {len(log_draws)} 期 "
          f"({log_draws[0]['issue']}~{log_draws[-1]['issue']})\n")

    diagnose(log_draws, hist, hist_feats, issue_idx)
    feature_curves(hist, hist_feats)
    walk_forward(log_draws, issue_idx)
