"""2026-12-06: opinion pieces about money a company needs are not 🏛️ contract wins."""
import unittest

import news


class ContractCommentary(unittest.TestCase):
    def test_commentary_headline_is_not_a_win(self):
        t = "Zentrox Is 'Existentially Tied' to Bigco, Warns Analyst. It Needs $10 Billion for the Build"
        self.assertFalse(news.contract_info(t + " The data-center lease contract with Bigco...", t)[0])

    def test_contract_word_only_in_snippet_is_not_a_win(self):
        t = "Zentrox shares climb $2 after strong quarter"
        self.assertFalse(news.contract_info(t + " The company also signed a $50 million contract.", t)[0])

    def test_real_win_still_tagged(self):
        t = "Zentrox awarded $45 million US Army contract"
        ok, gov, amt = news.contract_info(t + " more text", t)
        self.assertTrue(ok and gov and amt == 45e6)
        t = "Zentrox secures $120 million supply agreement deal with utility"
        self.assertTrue(news.contract_info(t, t)[0])

    def test_question_headline_not_a_win(self):
        t = "Will Zentrox win the $2 billion Navy contract?"
        self.assertFalse(news.contract_info(t, t)[0])

    def test_old_single_argument_call_unchanged(self):
        self.assertTrue(news.contract_info("Zentrox receives $40 million BARDA funding award")[0])


if __name__ == "__main__":
    unittest.main()
