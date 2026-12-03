"""大乐透预测引擎 — 多策略加权随机、结构约束与共识号码。"""
import random
from collections import Counter
from typing import Optional

from logger import log


STRATEGY_PROFILES = [
    {"name": "热门号优先", "front_weight": "boost_hot", "back_weight": None, "extra": []},
    {"name": "热门号+连号", "front_weight": "boost_hot", "back_weight": None, "extra": ["must_consecutive"]},
    {"name": "热门号+重号", "front_weight": "boost_hot", "back_weight": None, "extra": ["overlap_1"]},
    {"name": "冷门号优先", "front_weight": "boost_cold", "back_weight": None, "extra": []},
    {"name": "冷门号+连号", "front_weight": "boost_cold", "back_weight": None, "extra": ["must_consecutive"]},
    {"name": "冷门号+重号", "front_weight": "boost_cold", "back_weight": None, "extra": ["overlap_1"]},
    {"name": "连号优先", "front_weight": None, "back_weight": None, "extra": ["must_consecutive"]},
    {"name": "三连号尝试", "front_weight": None, "back_weight": None, "extra": ["must_triple_consecutive"]},
    {"name": "连号+重号", "front_weight": None, "back_weight": None, "extra": ["must_consecutive", "overlap_1"]},
    {"name": "重号1个", "front_weight": None, "back_weight": None, "extra": ["overlap_1"]},
    {"name": "重号2个", "front_weight": None, "back_weight": None, "extra": ["overlap_2"]},
    {"name": "高AC值", "front_weight": None, "back_weight": None, "extra": ["ac_high"]},
    {"name": "中AC值+连号", "front_weight": None, "back_weight": None, "extra": ["ac_medium", "must_consecutive"]},
    {"name": "尾数分散", "front_weight": None, "back_weight": None, "extra": ["tail_diverse"]},
    {"name": "热尾偏重", "front_weight": "boost_hot_tail", "back_weight": None, "extra": []},
    {"name": "热门后区", "front_weight": None, "back_weight": "boost_hot", "extra": []},
    {"name": "冷门后区", "front_weight": None, "back_weight": "boost_cold", "extra": []},
    {"name": "均衡奇偶", "front_weight": None, "back_weight": None, "extra": ["odd_even_balanced"]},
    {"name": "均衡2:2:1区间", "front_weight": None, "back_weight": None, "extra": ["zone_221"]},
    {"name": "经典均衡", "front_weight": None, "back_weight": None, "extra": []},
]


def _calc_ac(front: list[int]) -> int:
    diffs = {
        abs(front[i] - front[j])
        for i in range(len(front)) for j in range(i + 1, len(front))
    }
    return len(diffs) - (len(front) - 1)


def _count_consecutive(front: list[int]) -> list[list[int]]:
    groups = []
    current = [front[0]]
    for i in range(1, len(front)):
        if front[i] == front[i - 1] + 1:
            current.append(front[i])
        else:
            if len(current) >= 2:
                groups.append(current[:])
            current = [front[i]]
    if len(current) >= 2:
        groups.append(current[:])
    return groups


def _check_extra_constraints(front: list[int], last_front: set, constraints: list[str]) -> bool:
    for constraint in constraints:
        if constraint == "must_consecutive" and not _count_consecutive(front):
            return False
        if constraint == "must_triple_consecutive" and not any(
                len(group) >= 3 for group in _count_consecutive(front)):
            return False
        if constraint == "overlap_1" and len(set(front) & last_front) != 1:
            return False
        if constraint == "overlap_2" and len(set(front) & last_front) != 2:
            return False
        if constraint == "ac_high" and _calc_ac(front) < 5:
            return False
        if constraint == "ac_medium" and not 3 <= _calc_ac(front) <= 4:
            return False
        if constraint == "tail_diverse" and len({x % 10 for x in front}) != 5:
            return False
        if constraint == "odd_even_balanced" and sum(x % 2 for x in front) not in (2, 3):
            return False
        if constraint == "zone_221":
            zones = [
                sum(1 <= x <= 12 for x in front),
                sum(13 <= x <= 24 for x in front),
                sum(25 <= x <= 35 for x in front),
            ]
            if sorted(zones) != [1, 2, 2]:
                return False
    return True


def _apply_weight_override(base_scores: dict, override_type: str,
                           hot_nums: list, cold_nums: list, tail_freq: dict = None) -> dict:
    scores = base_scores.copy()
    if override_type == "boost_hot":
        for num in hot_nums:
            scores[num] *= 2.0
    elif override_type == "boost_cold":
        for num in cold_nums:
            scores[num] *= 2.0
        for num in hot_nums:
            scores[num] *= 0.5
    elif override_type == "boost_hot_tail" and tail_freq:
        for num in scores:
            scores[num] *= 1 + tail_freq.get(num % 10, 0) * 0.5
    return scores


def _weighted_sample(scores: dict, count: int) -> list[int]:
    remaining = list(scores)
    selected = []
    for _ in range(count):
        weights = [max(scores[num], 0.000001) for num in remaining]
        chosen = random.choices(remaining, weights=weights, k=1)[0]
        selected.append(chosen)
        remaining.remove(chosen)
    return selected


def _hard_constraints_ok(front: list[int], back: list[int], historical_combos: set) -> bool:
    odd = sum(x % 2 for x in front)
    span = front[-1] - front[0]
    return (
        (tuple(front), tuple(back)) not in historical_combos
        and 1 <= odd <= 4
        and 45 <= sum(front) <= 135
        and 15 <= span <= 34
        and _calc_ac(front) >= 3
    )


def _generate_reason(front: list[int], back: list[int], profile: dict,
                     last_front: set, hot_front: list, cold_front: list,
                     hot_back: list, cold_back: list) -> str:
    parts = [f"【{profile['name']}】"]
    consecutive = _count_consecutive(front)
    if consecutive:
        parts.append("连号" + ",".join("-".join(str(x) for x in group) for group in consecutive))
    overlap = sorted(set(front) & last_front)
    if overlap:
        parts.append("与上期重号" + ",".join(f"{x:02d}" for x in overlap))
    hot_in = [x for x in front if x in hot_front]
    cold_in = [x for x in front if x in cold_front]
    if hot_in:
        parts.append("热门" + ",".join(f"{x:02d}" for x in hot_in))
    if cold_in:
        parts.append("冷门" + ",".join(f"{x:02d}" for x in cold_in))
    back_hot = [x for x in back if x in hot_back]
    back_cold = [x for x in back if x in cold_back]
    if back_hot:
        parts.append("后区热门" + ",".join(f"{x:02d}" for x in back_hot))
    if back_cold:
        parts.append("后区冷门" + ",".join(f"{x:02d}" for x in back_cold))
    odd = sum(x % 2 for x in front)
    parts.append(f"AC={_calc_ac(front)} 奇偶{odd}:{5 - odd}")
    return " ".join(parts)


def generate_predictions(records: list[dict], count: int = 20) -> list[dict]:
    if not records:
        return []
    total = len(records)
    recent = records[-50:]
    historical_combos = {(tuple(r["front"]), tuple(r["back"])) for r in records}
    front_counter = Counter(x for record in records for x in record["front"])
    back_counter = Counter(x for record in records for x in record["back"])
    recent_front = Counter(x for record in recent for x in record["front"])
    recent_back = Counter(x for record in recent for x in record["back"])

    front_score = {
        num: front_counter[num] / total * 0.4 + recent_front[num] / len(recent) * 0.6
        for num in range(1, 36)
    }
    back_score = {
        num: back_counter[num] / total * 0.4 + recent_back[num] / len(recent) * 0.6
        for num in range(1, 13)
    }
    front_rank = sorted(range(1, 36), key=lambda n: (-recent_front[n], n))
    back_rank = sorted(range(1, 13), key=lambda n: (-recent_back[n], n))
    hot_front, cold_front = front_rank[:10], front_rank[-10:]
    hot_back, cold_back = back_rank[:4], back_rank[-4:]
    last_front = set(records[-1]["front"])

    tail_counter = Counter(x % 10 for record in records for x in record["front"])
    max_tail = max(tail_counter.values(), default=1)
    tail_freq = {tail: value / max_tail for tail, value in tail_counter.items()}

    def generate_one(profile: dict) -> Optional[dict]:
        front_weights = _apply_weight_override(
            front_score, profile["front_weight"], hot_front, cold_front, tail_freq,
        ) if profile["front_weight"] else front_score
        back_weights = _apply_weight_override(
            back_score, profile["back_weight"], hot_back, cold_back,
        ) if profile["back_weight"] else back_score

        for strict in (True, False):
            attempts = 500 if strict else 200
            for _ in range(attempts):
                front = sorted(_weighted_sample(front_weights, 5))
                back = sorted(_weighted_sample(back_weights, 2))
                if not _hard_constraints_ok(front, back, historical_combos):
                    continue
                if strict and not _check_extra_constraints(front, last_front, profile["extra"]):
                    continue
                reason = _generate_reason(
                    front, back, profile, last_front, hot_front, cold_front, hot_back, cold_back,
                )
                if not strict:
                    reason += " [结构兜底]"
                return {
                    "front": front, "back": back, "reason": reason,
                    "strategy_name": profile["name"],
                }

        for _ in range(100):
            front = sorted(_weighted_sample(front_weights, 5))
            back = sorted(_weighted_sample(back_weights, 2))
            if (tuple(front), tuple(back)) not in historical_combos:
                break
        return {
            "front": front, "back": back,
            "reason": _generate_reason(
                front, back, profile, last_front, hot_front, cold_front, hot_back, cold_back,
            ) + " [最终兜底]",
            "strategy_name": profile["name"],
        }

    random.seed()
    profiles = list(STRATEGY_PROFILES)
    while len(profiles) < count:
        profiles.extend(STRATEGY_PROFILES)
    predictions = []
    seen = set()
    for profile in profiles[:count]:
        prediction = generate_one(profile)
        for _ in range(10):
            key = (tuple(prediction["front"]), tuple(prediction["back"]))
            if key not in seen:
                break
            prediction = generate_one(profile)
        seen.add((tuple(prediction["front"]), tuple(prediction["back"])))
        predictions.append(prediction)

    log.info(f"大乐透已生成 {len(predictions)} 组预测号码")
    for index, prediction in enumerate(predictions, 1):
        front = " ".join(f"{x:02d}" for x in prediction["front"])
        back = " ".join(f"{x:02d}" for x in prediction["back"])
        log.debug(f"  大乐透第{index}组[{prediction['strategy_name']}]: 前[{front}] 后[{back}]")
    return predictions


def build_consensus(predictions: list[dict]) -> dict:
    if not predictions:
        return {
            "top5_front": [], "top2_back": [], "top10_front": [],
            "front_freq": [], "back_freq": [],
        }
    front_count = Counter(x for prediction in predictions for x in prediction["front"])
    back_count = Counter(x for prediction in predictions for x in prediction["back"])
    front_rank = sorted(front_count.items(), key=lambda item: (-item[1], item[0]))
    back_rank = sorted(back_count.items(), key=lambda item: (-item[1], item[0]))
    return {
        "top5_front": sorted(num for num, _ in front_rank[:5]),
        "top2_back": sorted(num for num, _ in back_rank[:2]),
        "top10_front": sorted(num for num, _ in front_rank[:10]),
        "front_freq": [[num, count] for num, count in front_rank],
        "back_freq": [[num, count] for num, count in back_rank],
    }
