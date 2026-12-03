"""大乐透核心逻辑与主流程测试（不发送真实邮件、不写正式状态）。"""
import unittest
from unittest.mock import patch

from dlt_analyzer import generate_predictions, build_consensus
from dlt_data_manager import load_data
from dlt_email_sender import _build_html
from dlt_prize_checker import check_prize, check_all_predictions, calc_total_winnings
from dlt_runner import DltRunner, _next_issue


class DltEngineTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.records = load_data()
        if not cls.records:
            raise RuntimeError("请先初始化大乐透历史数据")
        cls.predictions = generate_predictions(cls.records, count=20)

    def test_history_and_predictions(self):
        self.assertGreater(len(self.records), 2000)
        self.assertEqual(len(self.predictions), 20)
        combos = set()
        for prediction in self.predictions:
            front = prediction["front"]
            back = prediction["back"]
            self.assertEqual(front, sorted(front))
            self.assertEqual(back, sorted(back))
            self.assertEqual(len(set(front)), 5)
            self.assertEqual(len(set(back)), 2)
            self.assertTrue(all(1 <= x <= 35 for x in front))
            self.assertTrue(all(1 <= x <= 12 for x in back))
            combos.add((tuple(front), tuple(back)))
        self.assertEqual(len(combos), 20)

    def test_consensus(self):
        consensus = build_consensus(self.predictions)
        self.assertEqual(len(consensus["top5_front"]), 5)
        self.assertEqual(len(consensus["top2_back"]), 2)
        self.assertEqual(len(consensus["top10_front"]), 10)

    def test_all_current_prize_rules(self):
        expected = {
            (5, 2): 1, (5, 1): 2, (5, 0): 3,
            (4, 2): 3, (4, 1): 4, (4, 0): 5,
            (3, 2): 5, (3, 1): 6, (3, 0): 7,
            (2, 2): 6, (2, 1): 7, (2, 0): None,
            (1, 2): 7, (1, 1): None, (1, 0): None,
            (0, 2): 7, (0, 1): None, (0, 0): None,
        }
        result = {"front": [1, 2, 3, 4, 5], "back": [1, 2]}
        front_pool = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10]
        back_pool = [1, 2, 3, 4]
        for front_hits in range(6):
            for back_hits in range(3):
                prediction = {
                    "front": front_pool[:front_hits] + front_pool[5:10 - front_hits],
                    "back": back_pool[:back_hits] + back_pool[2:4 - back_hits],
                }
                check = check_prize(prediction, result)
                self.assertEqual(check["front_hits"], front_hits)
                self.assertEqual(check["back_hits"], back_hits)
                self.assertEqual(check["prize_level"], expected[(front_hits, back_hits)])

    def test_actual_prize_amounts(self):
        draw = {"front": [1, 2, 3, 4, 5], "back": [1, 2]}
        predictions = [
            {"front": [1, 2, 3, 4, 5], "back": [1, 2]},
            {"front": [1, 2, 3, 4, 5], "back": [1, 3]},
            {"front": [1, 2, 3, 4, 6], "back": [1, 2]},
        ]
        results = check_all_predictions(predictions, draw)
        amounts = {"1": 9_622_283, "2": 71_190, "3": 6_666}
        self.assertEqual(calc_total_winnings(results, amounts), 9_700_139)

    def test_issue_rollover(self):
        self.assertEqual(_next_issue("26137", "2026-11-30"), "26138")
        self.assertEqual(_next_issue("26153", "2026-12-30"), "27001")

    def test_email_html(self):
        draw = dict(self.records[-1])
        results = check_all_predictions(self.predictions, draw)
        consensus = build_consensus(self.predictions)
        html = _build_html(
            results, draw, next_predictions=self.predictions,
            next_consensus=consensus, next_issue="26138",
            balance=9960, cost=40, winnings=0,
        )
        self.assertIn("对比报告", html)
        self.assertIn("本期预测对比", html)
        self.assertIn("下期预测号码", html)
        self.assertIn("引擎共识号码", html)
        self.assertIn("现行七奖级规则", html)
        self.assertGreater(len(html), 20000)


class DltRunnerTest(unittest.TestCase):
    def test_draw_settlement_and_push(self):
        draw = {
            "issue": "26138", "date": "2026-12-02",
            "front": [1, 2, 3, 4, 5], "back": [1, 2],
            "prize_amounts": {"1": 5_000_000},
        }
        runner = DltRunner()
        runner.state = {
            "current_predictions": [{
                "front": [1, 2, 3, 4, 5], "back": [1, 2],
                "reason": "测试", "strategy_name": "测试",
            }],
            "current_consensus": {},
            "predict_for_issue": "26138",
            "last_checked_issue": "26137",
            "balance": 10000,
            "status": "waiting_draw",
        }
        with (
            patch("dlt_runner.load_data", return_value=[draw]),
            patch("dlt_runner.fetch_new_draws", return_value=[draw]),
            patch("dlt_runner.append_draws"),
            patch("dlt_runner.send_comparison_report", return_value=True) as send,
            patch("dlt_runner.save_state"),
        ):
            runner.run_once()
        self.assertEqual(runner.state["balance"], 5_009_960)
        self.assertEqual(runner.state["predict_for_issue"], "26139")
        self.assertEqual(runner.state["last_checked_issue"], "26138")
        self.assertEqual(len(runner.state["current_predictions"]), 20)
        send.assert_called_once()


if __name__ == "__main__":
    unittest.main(verbosity=2)
