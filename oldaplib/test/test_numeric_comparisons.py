"""Isolated comparisons of XSD numeric values used in range constraints."""

import operator
import unittest

from oldaplib.src.helpers.oldaperror import OldapErrorValue
from oldaplib.src.xsd.xsd_decimal import Xsd_decimal
from oldaplib.src.xsd.xsd_double import Xsd_double
from oldaplib.src.xsd.xsd_float import Xsd_float
from oldaplib.src.xsd.xsd_int import Xsd_int
from oldaplib.src.xsd.xsd_integer import Xsd_integer
from oldaplib.src.xsd.xsd_string import Xsd_string


class TestNumericComparisons(unittest.TestCase):
    """Check both operand orders and the equality contract for sets and mappings."""

    def test_mixed_comparisons(self):
        for integer in (Xsd_integer(12), Xsd_int(12)):
            for number in (Xsd_decimal, Xsd_double, Xsd_float, float):
                for value in (11.5, 12.0, 12.5):
                    wrapped = number(value)
                    for compare in (operator.eq, operator.ne, operator.lt, operator.le, operator.gt, operator.ge):
                        with self.subTest(integer=integer, other=wrapped, op=compare.__name__):
                            self.assertEqual(compare(integer, wrapped), compare(12, value))
                            self.assertEqual(compare(wrapped, integer), compare(value, 12))

    def test_equal_numbers_have_matching_hashes(self):
        self.assertEqual(len({Xsd_integer(0), Xsd_decimal('0.0'), Xsd_float(0.0), Xsd_double(-0.0)}), 1)

    def test_large_integer_is_not_rounded_before_comparison(self):
        integer = Xsd_integer(2**53 + 1)
        smaller = Xsd_double(float(2**53))
        self.assertLess(smaller, integer)
        self.assertGreater(integer, smaller)
        self.assertNotEqual(integer, smaller)

    def test_existing_nonnumeric_operand_rules(self):
        self.assertEqual(Xsd_decimal('1.5'), '1.5')
        for number in (Xsd_integer(1), Xsd_decimal('1.0')):
            self.assertFalse(operator.eq(number, None))
            self.assertTrue(operator.ne(number, None))
            with self.assertRaises(OldapErrorValue):
                operator.lt(number, Xsd_string('2'))
