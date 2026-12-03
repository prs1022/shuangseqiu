"""大乐透中奖判定 — 按现行七个奖级规则计算。"""

PRIZE_NAMES = {
    1: "一等奖", 2: "二等奖", 3: "三等奖", 4: "四等奖",
    5: "五等奖", 6: "六等奖", 7: "七等奖",
}

# 仅在官方开奖数据缺少奖金字段时兜底；正常结算优先使用当期实际单注奖金。
DEFAULT_PRIZE_AMOUNTS = {
    1: 5_000_000,
    2: 200_000,
    3: 6_666,
    4: 380,
    5: 200,
    6: 18,
    7: 7,
}


def _determine_prize(front_hits: int, back_hits: int) -> int | None:
    if front_hits == 5 and back_hits == 2:
        return 1
    if front_hits == 5 and back_hits == 1:
        return 2
    if (front_hits == 5 and back_hits == 0) or (front_hits == 4 and back_hits == 2):
        return 3
    if front_hits == 4 and back_hits == 1:
        return 4
    if (front_hits == 4 and back_hits == 0) or (front_hits == 3 and back_hits == 2):
        return 5
    if (front_hits == 3 and back_hits == 1) or (front_hits == 2 and back_hits == 2):
        return 6
    if ((front_hits == 3 and back_hits == 0)
            or (front_hits == 2 and back_hits == 1)
            or (front_hits == 1 and back_hits == 2)
            or (front_hits == 0 and back_hits == 2)):
        return 7
    return None


def check_prize(prediction: dict, result: dict) -> dict:
    hit_fronts = sorted(set(prediction["front"]) & set(result["front"]))
    hit_backs = sorted(set(prediction["back"]) & set(result["back"]))
    front_hits = len(hit_fronts)
    back_hits = len(hit_backs)
    prize_level = _determine_prize(front_hits, back_hits)
    return {
        "front_hits": front_hits,
        "back_hits": back_hits,
        "hit_fronts": hit_fronts,
        "hit_backs": hit_backs,
        "prize_level": prize_level,
        "prize_name": PRIZE_NAMES.get(prize_level, "未中奖") if prize_level else "未中奖",
    }


def check_all_predictions(predictions: list[dict], result: dict) -> list[dict]:
    results = []
    for index, prediction in enumerate(predictions, 1):
        results.append({
            "index": index,
            "front": prediction["front"],
            "back": prediction["back"],
            "reason": prediction.get("reason", ""),
            "strategy_name": prediction.get("strategy_name", ""),
            **check_prize(prediction, result),
        })
    return results


def calc_total_winnings(results: list[dict], prize_amounts: dict = None) -> int:
    total = 0
    prize_amounts = prize_amounts or {}
    for result in results:
        level = result.get("prize_level")
        if not level:
            continue
        amount = prize_amounts.get(str(level), prize_amounts.get(level))
        total += int(amount if amount is not None else DEFAULT_PRIZE_AMOUNTS[level])
    return total


def has_winning(results: list[dict]) -> bool:
    return any(result.get("prize_level") for result in results)


def get_winning_results(results: list[dict]) -> list[dict]:
    return [result for result in results if result.get("prize_level")]
