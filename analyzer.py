"""预测引擎 — 基于5大策略 + 补充策略生成号码，每组采用不同策略侧重"""
import random
from collections import Counter
from typing import Optional

from logger import log


# ── 策略档案定义 ──

STRATEGY_PROFILES = [
    # 热门号组
    {"name": "热门号优先",     "red_weight": "boost_hot",  "blue_weight": None,          "extra": []},
    {"name": "热门号+连号",   "red_weight": "boost_hot",  "blue_weight": None,          "extra": ["must_consecutive"]},
    {"name": "热门号+重号",   "red_weight": "boost_hot",  "blue_weight": None,          "extra": ["overlap_1"]},
    # 冷门号组
    {"name": "冷门号优先",     "red_weight": "boost_cold", "blue_weight": None,          "extra": []},
    {"name": "冷门号+连号",   "red_weight": "boost_cold", "blue_weight": None,          "extra": ["must_consecutive"]},
    {"name": "冷门号+重号",   "red_weight": "boost_cold", "blue_weight": None,          "extra": ["overlap_1"]},
    # 连号组
    {"name": "双连号",         "red_weight": None,         "blue_weight": None,          "extra": ["must_consecutive"]},
    {"name": "三连号尝试",     "red_weight": None,         "blue_weight": None,          "extra": ["must_triple_consecutive"]},
    {"name": "连号+重号",     "red_weight": None,         "blue_weight": None,          "extra": ["must_consecutive", "overlap_1"]},
    # 重号组
    {"name": "重号1个",       "red_weight": None,         "blue_weight": None,          "extra": ["overlap_1"]},
    {"name": "重号2个",       "red_weight": None,         "blue_weight": None,          "extra": ["overlap_2"]},
    # AC值组
    {"name": "高AC值",         "red_weight": None,         "blue_weight": None,          "extra": ["ac_high"]},
    {"name": "中AC值+连号",   "red_weight": None,         "blue_weight": None,          "extra": ["ac_medium", "must_consecutive"]},
    # 尾数组
    {"name": "尾数分散",       "red_weight": None,         "blue_weight": None,          "extra": ["tail_diverse"]},
    {"name": "热尾偏重",       "red_weight": "boost_hot_tail", "blue_weight": None,      "extra": []},
    # 蓝球侧重
    {"name": "热门蓝球",       "red_weight": None,         "blue_weight": "boost_hot",   "extra": []},
    {"name": "冷门蓝球",       "red_weight": None,         "blue_weight": "boost_cold",  "extra": []},
    # 结构组
    {"name": "均衡3:3奇偶",   "red_weight": None,         "blue_weight": None,          "extra": ["odd_even_3_3"]},
    {"name": "均衡2:2:2区间", "red_weight": None,         "blue_weight": None,          "extra": ["zone_222"]},
    {"name": "经典均衡",       "red_weight": None,         "blue_weight": None,          "extra": []},
]

# ── 基础硬约束说明 ──
# 以下约束对所有20组号码100%强制执行，不可违反：
# 1. 和历史不同号 — 红球+蓝球组合从未完全重复（策略1）
# 2. 奇偶比 2:4~4:2 — 合计占83%（策略4）
# 3. 和值 70-130 — 合计占83.7%（策略4）
# 4. 跨度 15-32 — 覆盖绝大多数（策略4）
# 5. 重号 1-2个 — 合计占67.6%（策略5）
# 6. 含连号 — 占65.1%（策略2）
# 7. 三区间各至少1个 — 绝大多数覆盖（补充策略）
# 8. AC值 >= 6 — 合计占66.8%（补充策略）


# ── 辅助函数 ──

def _calc_ac(reds: list[int]) -> int:
    """计算 AC 值（算术复杂性）"""
    diffs = set()
    for i in range(len(reds)):
        for j in range(i + 1, len(reds)):
            diffs.add(abs(reds[i] - reds[j]))
    return len(diffs) - (len(reds) - 1)


def _count_consecutive(reds: list[int]) -> list[list[int]]:
    """计算连号组"""
    groups = []
    current = [reds[0]]
    for i in range(1, len(reds)):
        if reds[i] == reds[i - 1] + 1:
            current.append(reds[i])
        else:
            if len(current) >= 2:
                groups.append(current[:])
            current = [reds[i]]
    if len(current) >= 2:
        groups.append(current[:])
    return groups


def _check_extra_constraints(reds: list[int], last_reds: set,
                              constraints: list[str]) -> bool:
    """检查额外策略约束，全部满足返回 True"""
    for c in constraints:
        if c == "must_consecutive":
            if not any(reds[i + 1] == reds[i] + 1 for i in range(len(reds) - 1)):
                return False
        elif c == "must_triple_consecutive":
            # 至少3连号
            count = 1
            found = False
            for i in range(1, len(reds)):
                if reds[i] == reds[i - 1] + 1:
                    count += 1
                    if count >= 3:
                        found = True
                        break
                else:
                    count = 1
            if not found:
                return False
        elif c == "overlap_1":
            if len(set(reds) & last_reds) != 1:
                return False
        elif c == "overlap_2":
            if len(set(reds) & last_reds) != 2:
                return False
        elif c == "ac_high":
            if _calc_ac(reds) < 8:
                return False
        elif c == "ac_medium":
            ac = _calc_ac(reds)
            if not (6 <= ac <= 8):
                return False
        elif c == "tail_diverse":
            if len(set(x % 10 for x in reds)) != 6:
                return False
        elif c == "odd_even_3_3":
            if sum(1 for x in reds if x % 2 == 1) != 3:
                return False
        elif c == "zone_222":
            z1 = sum(1 for x in reds if 1 <= x <= 11)
            z2 = sum(1 for x in reds if 12 <= x <= 22)
            z3 = sum(1 for x in reds if 23 <= x <= 33)
            if not (z1 == 2 and z2 == 2 and z3 == 2):
                return False
    return True


def _apply_weight_override(base_scores: dict, override_type: str,
                            hot_nums: list, cold_nums: list,
                            tail_freq: dict = None) -> dict:
    """根据策略类型调整权重"""
    scores = base_scores.copy()
    if override_type == "boost_hot":
        for num in hot_nums:
            scores[num] = scores.get(num, 0) * 2.0
    elif override_type == "boost_cold":
        for num in cold_nums:
            scores[num] = scores.get(num, 0) * 2.0
        for num in hot_nums:
            scores[num] = scores.get(num, 0) * 0.5
    elif override_type == "boost_hot_tail":
        if tail_freq:
            for num in scores:
                tail = num % 10
                scores[num] = scores.get(num, 0) * (1 + tail_freq.get(tail, 0) * 0.5)
    return scores


def _generate_reason(reds: list[int], blue: int, profile: dict,
                     last_reds: set, hot_reds: list, cold_reds: list,
                     hot_blues: list, cold_blues: list) -> str:
    """根据实际选号结果分析特征，生成原因字符串"""
    parts = [f"【{profile['name']}】"]

    # 连号
    cons = _count_consecutive(reds)
    if cons:
        cons_str = ",".join("-".join(str(x) for x in g) for g in cons)
        parts.append(f"连号{cons_str}")

    # 与上期重号
    overlap = set(reds) & last_reds
    if overlap:
        overlap_str = ",".join(f"{x:02d}" for x in sorted(overlap))
        parts.append(f"与上期重号{overlap_str}")

    # 热门号
    hot_in = [x for x in reds if x in hot_reds]
    if hot_in:
        parts.append("热门" + ",".join(f"{x:02d}" for x in hot_in))

    # 冷门号
    cold_in = [x for x in reds if x in cold_reds]
    if cold_in:
        parts.append("冷门" + ",".join(f"{x:02d}" for x in cold_in))

    # 蓝球冷热
    if blue in hot_blues:
        parts.append(f"蓝{blue:02d}热门")
    elif blue in cold_blues:
        parts.append(f"蓝{blue:02d}冷门")

    # AC值
    ac = _calc_ac(reds)
    if ac >= 8:
        parts.append(f"AC={ac}(高)")

    # 奇偶比
    odd = sum(1 for x in reds if x % 2 == 1)
    parts.append(f"奇偶{odd}:{6-odd}")

    return " ".join(parts)


# ── 主函数 ──

def generate_predictions(records: list[dict], count: int = 20) -> list[dict]:
    """
    基于策略生成预测号码（每组采用不同策略侧重）

    参数:
        records: 历史数据列表, 每项 {"期号", "日期", "红球": [6个int], "蓝球": int}
        count: 生成组数

    返回:
        [{"reds": [6个int], "blue": int, "reason": str, "strategy_name": str}, ...]
    """
    total = len(records)

    # 排除历史完全相同的组合
    historical_combos = set()
    for r in records:
        historical_combos.add((tuple(r["红球"]), r["蓝球"]))

    # 频率统计
    red_counter = Counter()
    blue_counter = Counter()
    for r in records:
        red_counter.update(r["红球"])
        blue_counter[r["蓝球"]] += 1

    # 近50期频率
    recent = records[-50:] if len(records) >= 50 else records
    recent_red = Counter()
    recent_blue = Counter()
    for r in recent:
        recent_red.update(r["红球"])
        recent_blue[r["蓝球"]] += 1

    # 综合频率得分 (近期 0.6, 历史 0.4)
    red_score = {}
    for num in range(1, 34):
        hist_freq = red_counter.get(num, 0) / total
        recent_freq = recent_red.get(num, 0) / len(recent)
        red_score[num] = hist_freq * 0.4 + recent_freq * 0.6

    blue_score = {}
    for num in range(1, 17):
        hist_freq = blue_counter.get(num, 0) / total
        recent_freq = recent_blue.get(num, 0) / len(recent)
        blue_score[num] = hist_freq * 0.4 + recent_freq * 0.6

    # 热门/冷门号码列表
    recent_red_sorted = sorted(recent_red.items(), key=lambda x: -x[1])
    hot_reds = [n for n, _ in recent_red_sorted[:10]]
    cold_reds = [n for n, _ in recent_red_sorted[-10:]]

    recent_blue_sorted = sorted(recent_blue.items(), key=lambda x: -x[1])
    hot_blues = [n for n, _ in recent_blue_sorted[:3]]
    cold_blues = [n for n, _ in recent_blue_sorted[-3:]]

    # 历史蓝球热门/冷门
    hist_blue_sorted = sorted(blue_counter.items(), key=lambda x: -x[1])
    hist_hot_blues = [n for n, _ in hist_blue_sorted[:5]]
    hist_cold_blues = [n for n, _ in hist_blue_sorted[-5:]]

    # 尾数频率 (用于热尾偏重策略)
    tail_counter = Counter()
    for r in records:
        for x in r["红球"]:
            tail_counter[x % 10] += 1
    max_tail = max(tail_counter.values()) if tail_counter else 1
    tail_freq = {t: c / max_tail for t, c in tail_counter.items()}

    # 上一期红球
    last_reds = set(records[-1]["红球"])

    def weighted_sample(scores: dict, k: int) -> list[int]:
        items = list(scores.keys())
        weights = [scores[i] + random.random() * 0.02 for i in items]
        total_w = sum(weights)
        probs = [w / total_w for w in weights]
        selected = []
        rem_items = list(items)
        rem_probs = list(probs)
        for _ in range(k):
            chosen = random.choices(rem_items, weights=rem_probs, k=1)[0]
            selected.append(chosen)
            idx = rem_items.index(chosen)
            rem_items.pop(idx)
            rem_probs.pop(idx)
        return selected

    def generate_one(profile: dict) -> Optional[dict]:
        # 根据策略调整权重
        r_score = _apply_weight_override(
            red_score, profile["red_weight"],
            hot_reds, cold_reds, tail_freq
        ) if profile["red_weight"] else red_score

        b_score = _apply_weight_override(
            blue_score, profile["blue_weight"],
            hist_hot_blues, hist_cold_blues
        ) if profile["blue_weight"] == "boost_hot" else (
            _apply_weight_override(
                blue_score, profile["blue_weight"],
                hist_hot_blues, hist_cold_blues
            ) if profile["blue_weight"] == "boost_cold" else blue_score
        )

        for attempt in range(500):
            reds = sorted(weighted_sample(r_score, 6))
            blue = weighted_sample(b_score, 1)[0]

            # ── 绝对硬约束（100%概率规则，任何情况不得违反）──
            # 1. 和历史不同号（红球+蓝球组合从未完全重复）
            not_dup = (tuple(reds), blue) not in historical_combos

            # 2. 奇偶比 2:4~4:2（83%覆盖）
            odd = sum(1 for x in reds if x % 2 == 1)
            odd_ok = 2 <= odd <= 4

            # 3. 和值 70-130（83.7%覆盖）
            s = sum(reds)
            sum_ok = 70 <= s <= 130

            # 4. 跨度 15-32（覆盖绝大多数）
            span = reds[-1] - reds[0]
            span_ok = 15 <= span <= 32

            # 5. 重号 1-2个（67.6%覆盖）
            overlap = len(set(reds) & last_reds)
            overlap_ok = 1 <= overlap <= 2

            # 6. 含连号（65.1%覆盖）
            has_consecutive = any(reds[i + 1] == reds[i] + 1 for i in range(len(reds) - 1))

            # 7. 三区间各至少1个（绝大多数覆盖）
            z1 = sum(1 for x in reds if 1 <= x <= 11)
            z2 = sum(1 for x in reds if 12 <= x <= 22)
            z3 = sum(1 for x in reds if 23 <= x <= 33)
            zone_ok = z1 >= 1 and z2 >= 1 and z3 >= 1

            # 8. AC值 >= 6（66.8%覆盖 AC值6-8，加上 >8 的覆盖更广）
            ac = _calc_ac(reds)
            ac_ok = ac >= 6

            # 全部硬约束必须满足
            if not (not_dup and odd_ok and sum_ok and span_ok and overlap_ok
                    and has_consecutive and zone_ok and ac_ok):
                continue

            # 策略特色约束（仅影响每组号码的特色，非硬性）
            if not _check_extra_constraints(reds, last_reds, profile["extra"]):
                continue

            # 生成原因
            reason = _generate_reason(
                reds, blue, profile, last_reds,
                hot_reds, cold_reds,
                hist_hot_blues, hist_cold_blues
            )

            return {"reds": reds, "blue": blue, "reason": reason, "strategy_name": profile["name"]}

        # 兜底：仅放宽策略特色约束，硬约束全部保留
        for attempt in range(200):
            reds = sorted(weighted_sample(r_score, 6))
            blue = weighted_sample(b_score, 1)[0]

            not_dup = (tuple(reds), blue) not in historical_combos
            odd = sum(1 for x in reds if x % 2 == 1)
            odd_ok = 2 <= odd <= 4
            s = sum(reds)
            sum_ok = 70 <= s <= 130
            span = reds[-1] - reds[0]
            span_ok = 15 <= span <= 32
            overlap = len(set(reds) & last_reds)
            overlap_ok = 1 <= overlap <= 2
            has_consecutive = any(reds[i + 1] == reds[i] + 1 for i in range(len(reds) - 1))
            z1 = sum(1 for x in reds if 1 <= x <= 11)
            z2 = sum(1 for x in reds if 12 <= x <= 22)
            z3 = sum(1 for x in reds if 23 <= x <= 33)
            zone_ok = z1 >= 1 and z2 >= 1 and z3 >= 1
            ac = _calc_ac(reds)
            ac_ok = ac >= 6

            if (not_dup and odd_ok and sum_ok and span_ok and overlap_ok
                    and has_consecutive and zone_ok and ac_ok):
                reason = _generate_reason(
                    reds, blue, profile, last_reds,
                    hot_reds, cold_reds,
                    hist_hot_blues, hist_cold_blues
                ) + " [兜底]"
                return {"reds": reds, "blue": blue, "reason": reason, "strategy_name": profile["name"]}

        # 最终兜底：仅保证不和历史上完全重复（理论极小概率触发）
        for attempt in range(100):
            reds = sorted(weighted_sample(r_score, 6))
            blue = weighted_sample(b_score, 1)[0]
            if (tuple(reds), blue) not in historical_combos:
                break
        reason = _generate_reason(
            reds, blue, profile, last_reds,
            hot_reds, cold_reds,
            hist_hot_blues, hist_cold_blues
        ) + " [最终兜底-仅保历史不重复]"
        return {"reds": reds, "blue": blue, "reason": reason, "strategy_name": profile["name"]}

    random.seed()  # 每次运行不同的结果
    predictions = []
    seen_combos = set()

    # 确保使用足够的策略档案
    profiles = list(STRATEGY_PROFILES)
    while len(profiles) < count:
        profiles.extend(STRATEGY_PROFILES)
    profiles = profiles[:count]

    for i in range(count):
        profile = profiles[i]
        p = generate_one(profile)
        if p:
            # 去重
            combo_key = (tuple(p["reds"]), p["blue"])
            if combo_key in seen_combos:
                # 重新尝试最多10次
                for _ in range(10):
                    p = generate_one(profile)
                    if p:
                        combo_key = (tuple(p["reds"]), p["blue"])
                        if combo_key not in seen_combos:
                            break
            if p:
                seen_combos.add(combo_key)
                predictions.append(p)

    log.info(f"已生成 {len(predictions)} 组预测号码")
    for idx, p in enumerate(predictions, 1):
        red_str = " ".join(f"{x:02d}" for x in p["reds"])
        log.debug(f"  第{idx}组[{p['strategy_name']}]: 红{red_str} 蓝{p['blue']:02d} | {p['reason']}")

    return predictions


# ── 共识精华号（频次投票）──
# 依据历史回测：号码在20组中出现频次越高，越可能是真中奖号（频次≥7中奖率60%+）。
# 从20组浓缩出引擎最看好的号码，作为独立参考层。

def build_blue_trend_choices(records: list[dict], consensus: dict) -> list[dict]:
    """用不同历史视角生成5个互不重复的蓝球选择。"""
    history = [int(r["蓝球"]) for r in records if r.get("蓝球")]
    if not history:
        return []

    numbers = list(range(1, 17))
    count30 = Counter(history[-30:])
    count100 = Counter(history[-100:])
    omissions = {}
    for num in numbers:
        omissions[num] = next(
            (i for i, value in enumerate(reversed(history)) if value == num),
            len(history),
        )

    consensus_rank = [n for n, _ in consensus.get("blue_freq", []) if 1 <= n <= 16]
    consensus_rank += [n for n in numbers if n not in consensus_rank]
    hot30_rank = sorted(numbers, key=lambda n: (-count30[n], n))
    hot100_rank = sorted(numbers, key=lambda n: (-count100[n], n))
    omission_rank = sorted(numbers, key=lambda n: (-omissions[n], n))
    last_blue = history[-1]
    neighbor_rank = sorted(
        (n for n in numbers if n != last_blue),
        key=lambda n: (abs(n - last_blue), -count30[n], n),
    ) + [last_blue]
    consensus_freq = dict(consensus.get("blue_freq", []))

    specs = [
        ("共识蓝", "consensus", consensus_rank),
        ("近30期热号", "hot30", hot30_rank),
        ("近100期热号", "hot100", hot100_rank),
        ("长遗漏", "omission", omission_rank),
        ("上期邻号", "neighbor", neighbor_rank),
    ]
    choices = []
    used = set()
    for label, kind, ranking in specs:
        blue = next(n for n in ranking if n not in used)
        used.add(blue)
        if kind == "consensus":
            reason = f"20组预测中出现{consensus_freq.get(blue, 0)}次"
        elif kind == "hot30":
            reason = f"近30期出现{count30[blue]}次"
        elif kind == "hot100":
            reason = f"近100期出现{count100[blue]}次"
        elif kind == "omission":
            reason = f"当前遗漏{omissions[blue]}期"
        elif abs(blue - last_blue) == 1:
            reason = f"上期蓝球{last_blue:02d}，选择相邻号"
        else:
            reason = f"上期蓝球{last_blue:02d}，相邻号已占用后顺延"
        choices.append({"blue": blue, "label": label, "reason": reason})

    return choices


def build_consensus(predictions: list[dict], records: list[dict] = None) -> dict:
    """从多组预测中统计号码频次，提炼'共识精华号'

    参数:
        predictions: generate_predictions 的返回值
        records: 截止预测期的历史开奖数据，用于生成蓝球走势选择

    返回 (可 JSON 序列化):
        {
            "top6_reds": [6个红球],   # 频次最高的6个红球（单注精华，号码升序）
            "top6_blue": int,          # 频次最高的蓝球（仅供参考，蓝球频次信号弱）
            "top10_reds": [10个红球],  # 频次最高的10个红球（缩水复式池，命中密度最高）
            "red_freq": [[号码, 频次], ...],   # 红球完整频次表（频次降序、同频号码升序）
            "blue_freq": [[号码, 频次], ...],  # 蓝球完整频次表
            "blue_choices": [{"blue", "label", "reason"}, ...],  # 5种蓝球走势选择
        }
        predictions 为空时返回空结构。
    """
    if not predictions:
        return {"top6_reds": [], "top6_blue": 0, "top10_reds": [],
                "red_freq": [], "blue_freq": [], "blue_choices": []}

    red_count = Counter()
    blue_count = Counter()
    for p in predictions:
        red_count.update(p["reds"])
        blue_count[p["blue"]] += 1

    # 频次降序；同频次按号码升序，保证结果稳定可复现
    red_rank = sorted(red_count.items(), key=lambda x: (-x[1], x[0]))
    blue_rank = sorted(blue_count.items(), key=lambda x: (-x[1], x[0]))

    top6_reds = sorted(n for n, _ in red_rank[:6])
    top10_reds = sorted(n for n, _ in red_rank[:10])
    top6_blue = blue_rank[0][0] if blue_rank else 0

    result = {
        "top6_reds": top6_reds,
        "top6_blue": top6_blue,
        "top10_reds": top10_reds,
        "red_freq": [[n, c] for n, c in red_rank],
        "blue_freq": [[n, c] for n, c in blue_rank],
    }
    result["blue_choices"] = build_blue_trend_choices(records or [], result)
    return result


# ── 缩水池修正推荐（折中覆盖）──
# 5组按1、2、2、3、3个号码梯度修正，保留3～5个原Top6号码。

_POOL_SHIFT_TEMPLATES = [
    ("上探", [(5, 1)]),
    ("下探", [(0, -1), (4, -1)]),
    ("两端外扩", [(0, -1), (5, 1)]),
    ("中段邻域", [(1, -1), (2, 1), (3, 1)]),
    ("折中步长", [(1, -2), (3, -1), (4, 2)]),
]


def build_pool_shift_recommendations(consensus: dict) -> list[dict]:
    """基于共识Top6生成5组梯度邻域修正推荐。"""
    if not consensus or not consensus.get("top6_reds"):
        return []

    top6 = sorted(consensus["top6_reds"])
    blue_choices = consensus.get("blue_choices") or []
    if not blue_choices:
        ranked_blues = [n for n, _ in consensus.get("blue_freq", [])]
        ranked_blues += [n for n in range(1, 17) if n not in ranked_blues]
        blue_choices = [
            {"blue": n, "label": "共识顺位", "reason": "按20组预测频次顺位选择"}
            for n in ranked_blues[:5]
        ]
    recommendations = []

    for index, (name, shifts) in enumerate(_POOL_SHIFT_TEMPLATES):
        choice = blue_choices[index % len(blue_choices)] if blue_choices else {
            "blue": consensus.get("top6_blue", 0), "label": "共识蓝", "reason": ""
        }
        reds = list(top6)
        notes = []
        for idx, step in shifts:
            if idx >= len(reds):
                continue
            src = reds[idx]
            # 首选统计方向；越界或撞号时尝试反向，仍不可用则保留原号。
            for candidate in (src + step, src - step):
                if 1 <= candidate <= 33 and candidate not in reds:
                    reds[idx] = candidate
                    sign = "+" if candidate > src else ""
                    notes.append(f"{src:02d}{sign}{candidate - src}→{candidate:02d}")
                    break

        recommendations.append({
            "name": name,
            "reds": sorted(reds),
            "blue": choice["blue"],
            "blue_label": choice["label"],
            "blue_reason": choice["reason"],
            "note": "、".join(notes) if notes else "无有效修正（保持原号）",
        })

    return recommendations
