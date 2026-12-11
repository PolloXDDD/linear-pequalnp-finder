import unittest

from proofshape import may_be_candidate


class CertificateSyntaxTests(unittest.TestCase):
    def test_minimal_concrete_machine_with_constant_proof_reference(self):
        code = "000" + "10" + "0" + "0"
        self.assertTrue(may_be_candidate(code))
        self.assertFalse(may_be_candidate(code + "0"))
        self.assertFalse(may_be_candidate(code[:-1]))

    def test_de_bruijn_scope(self):
        var = "00"
        prop = "11111110" + "0"
        lam = "1110"
        self.assertFalse(may_be_candidate("000" + var))
        self.assertTrue(may_be_candidate("000" + lam + prop + var))
        self.assertFalse(may_be_candidate("000" + lam + var + prop))

    def test_rule_with_three_move_codes(self):
        rule = "0" + "0" + "0" + "0" + "10" + "110" + "111" + "0"
        term = "1111110" + "0"
        self.assertTrue(may_be_candidate("0" + "1" + rule + "0" + "0" + term))

    def test_truncated_invalid_and_nonbinary_codes(self):
        for bits in ("", "0", "00", "000", "0001", "000100X", "0000000"):
            with self.subTest(bits=bits):
                self.assertFalse(may_be_candidate(bits))
