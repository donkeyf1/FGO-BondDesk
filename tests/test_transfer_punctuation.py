"""礼装转移仅忽略末尾问号分数，不降低正文和双方姓名的要求。"""
from unittest import TestCase
from unittest.mock import patch

import numpy as np

import transfer


QUESTION = '是否进行所装备的概念礼装的变更'


class TransferPunctuation(TestCase):
    def setUp(self):
        self.image = np.full((720, 1280, 3), 255, dtype=np.uint8)
        self.enterContext(patch('cevision.transfer_dialog', return_value=True))
        self.ocr = self.enterContext(patch('lantern.read'))
        self.lines = [(t, .99) for t in (
            '装备概念礼装的变更', '现在装备中的从者', '甲', '变更后装备的从者', '乙')]
        self.scores = [.98] * len(QUESTION) + [.834]

    def test_question_scores_reused_without_reopening_ocr(self):
        lines = [(text, [score] * len(text)) for text, score in self.lines]
        for mark in ('？', '?'):
            with self.subTest(mark=mark):
                self.ocr.reset_mock()
                self.ocr.return_value = lines + [(QUESTION + mark, self.scores)]
                self.assertTrue(transfer.matches(self.image, ('甲', '乙')))
                self.ocr.assert_called_once()
                self.assertEqual(len(self.ocr.call_args.args[1]), 6)
                self.assertEqual(self.ocr.call_args.kwargs, {'details': True})

    def test_one_pass_still_requires_both_names_and_every_body_character(self):
        lines = [(text, [score] * len(text)) for text, score in self.lines]
        lines.append((QUESTION + '？', self.scores))
        for index, text, scores in (
            (2, '丙', [.999]),
            (4, '乙', [.82]),
            (4, '乙', []),
            (4, '乙', [1.0, .99]),
            (5, QUESTION + '？', [.83] + self.scores[1:]),
            (5, QUESTION + '？', self.scores[:-1] + [float('nan')]),
            (5, QUESTION + '？', self.scores[:-1] + [None]),
        ):
            with self.subTest(index=index, text=text, scores=scores):
                self.ocr.reset_mock()
                self.ocr.return_value = lines.copy()
                self.ocr.return_value[index] = (text, scores)
                self.assertFalse(transfer.matches(self.image, ('甲', '乙')))
                self.ocr.assert_called_once()

    def test_low_question_mark_only(self):
        for mark in ('？', '?'):
            with self.subTest(mark=mark):
                self.ocr.reset_mock()
                line = QUESTION + mark
                self.ocr.side_effect = [self.lines + [(line, .834)], [(line, self.scores)]]
                self.assertTrue(transfer.matches(self.image, ('甲', '乙')))
                first, retry = self.ocr.call_args_list
                self.assertEqual(retry.args[1], [first.args[1][-1]])
                self.assertEqual(retry.kwargs, {'details': True})

    def test_reject_body_mismatch_weak_character_and_invalid_details(self):
        line = QUESTION + '？'
        for details in (
            [(line.replace('变更', '替换'), self.scores)],
            [(line, self.scores[:-2] + [.834, .998])],
            [(line, self.scores[:-1])],
            [(line, self.scores + [.9])],
            [(line, self.scores[:-1] + [None])],
            [(QUESTION, self.scores[:-1])],
            [],
            RuntimeError('OCR unavailable'),
        ):
            with self.subTest(details=details):
                self.ocr.side_effect = [self.lines + [(line, .834)], details]
                self.assertFalse(transfer.matches(self.image, ('甲', '乙')))

    def test_no_retry_for_wrong_direction_or_name_or_partial_question(self):
        line = QUESTION + '？'
        for expected, name_score, text in (
            (('乙', '甲'), .99, line),
            (('甲', '乙'), .834, line),
            (('甲', '乙'), .99, line[:-2] + '？'),
            (('甲', '乙'), .99, QUESTION),
        ):
            with self.subTest(expected=expected, name_score=name_score, text=text):
                self.ocr.reset_mock()
                self.ocr.return_value = self.lines[:-1] + [('乙', name_score), (text, .834)]
                self.assertFalse(transfer.matches(self.image, expected))
                self.ocr.assert_called_once()
