"""Regression checks for the synthetic review evaluation."""
import unittest

from benchmark_submission_analysis import cases, check_sources, score


class AnalysisBenchmarkTests(unittest.TestCase):
    def test_all_reference_facts_reach_model_input(self):
        samples = cases(False)
        self.assertEqual(len({case.name for case in samples}), 10)
        for case in samples:
            with self.subTest(case=case.name):
                self.assertEqual(check_sources(case), [])

    def test_wrong_attachment_or_similar_value_cannot_earn_credit(self):
        case = next(case for case in cases(False) if case.name == 'wrong-file')
        checks = [dict(criterion='Масса', status='found', attachment=1, quote='96 г'),
                  dict(criterion='Масса', status='found', attachment=2, quote='196 г')]
        result = score(case, dict(checks=checks, files=[]))
        self.assertEqual(result['matched'], 0)
        self.assertEqual(result['false_support'], 1)

    def test_empty_submission_cannot_pass_by_rephrasing_a_false_claim(self):
        case = next(case for case in cases(False) if case.name == 'empty')
        checks = [dict(criterion='Состав группы', status='partial', attachment=None, quote='анкета')]
        result = score(case, dict(checks=checks, files=[]))
        self.assertEqual(result['false_support'], 1)
        self.assertEqual(result['missing_flagged'], 0)
