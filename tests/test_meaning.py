import unittest
from tools.claim_ledger import audit_baseline, audit_text, build_ledger


class MeaningTests(unittest.TestCase):
    def test_changed_meaning_with_unchanged_numbers_and_citations(self):
        pairs = [
            ("两份独立材料的统计范围一致。", "两份独立材料的统计范围不一致。"),
            ("该服务支持离线运行[2]。", "该服务不支持离线运行[2]。"),
            ("节省了 10% 的人工时间。[1]", "增加了 10% 的人工时间。[1]"),
            ("系统保存结果，并允许补录。", "系统保存结果，并不允许补录。"),
            ("保持观察。", "立即扩大投入。"),
            ("全国市场规模为 10 亿元。", "本市市场规模为 10 亿元。"),
            ("厂商尚未披露收入。", "厂商已披露收入。"),
            ("能耗下降10%。", "能耗并未下降10%。"),
            ("先维持高峰班次。", "建议削减高峰班次。"),
            ("中国市场规模为 10 亿元[1]。", "中国市场规模为 10 亿元，但该数字只代表其中一个城市[1]。"),
            ("仅适用于试点客户。", "适用于全部客户。"),
            ("计入返工后节省了 10% 的人工时间。[1][2]", "计入返工后高峰期需要的坐席减少了 10%。[1][2]"),
            ("| 人工耗时 | 上升 5% |", "| 人工耗时 | 下降 5% |"),
        ]
        for old, new in pairs:
            with self.subTest(old=old):
                result = audit_text(new, build_ledger(old, []))
                self.assertTrue(any('语义' in e and '终稿第' in e for e in result["errors"]), result)

    def test_legitimate_edits_and_unrelated_contexts(self):
        for old, new in [
            ("保持观察。", "建议继续观察。"),
            ("工时下降 10%[1]。", "工时减少了 10%[1]。"),
            ("甲上升 10%。乙下降 10%。", "乙下降10%。甲上升10%。"),
            ("A 下降 10%[1]。", "B 上升 10%[2]。A 下降 10%[1]。"),
            ("销售额下降 10%。", "销售额实际下降 10%。"),
            ("甲的范围一致。", "甲的范围一致。乙的范围不一致。"),
            ("工时减少 10%[1]。", "工时减少 10%[1]。坐席减少 10%[2]。"),
            ("甲一致。\n\n```\n乙一致。\n```", "甲一致。\n\n```\n乙不一致。\n```"),
        ]:
            with self.subTest(new=new):
                result = audit_text(new, build_ledger(old, []))
                self.assertFalse([e for e in result["errors"] if "语义" in e])

    def test_emphasis_does_not_invent_an_entity(self):
        ledger = build_ledger("甲公司与乙公司合作。", [])
        self.assertFalse(audit_text("甲公司**与**乙公司合作。", ledger)["errors"])
        self.assertTrue(audit_text("甲公司**与**丙公司合作。", ledger)["errors"])

    def test_old_ledger_uses_verified_source_without_changing_it(self):
        old = '工时增加 10%[1]。'
        ledger = build_ledger(old, [])
        ledger.pop("meaning_rows", None)
        checked = audit_baseline(ledger, old)
        self.assertTrue(audit_text("工时减少 10%[1]。", checked)["errors"])
        self.assertNotIn("meaning_rows", ledger)
