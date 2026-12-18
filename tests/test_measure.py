import unittest
from decimal import Decimal

from measure import MeasureError, Q, evaluate, number, prove


class Dimensions(unittest.TestCase):
    def test_conversion(self):
        self.assertEqual(Q("0.25", "kN"), Q(250, "N"))
        self.assertEqual(Q(5, "N/mm^2"), Q(5, "MPa"))
        self.assertEqual(Q(1000, "kW") * Q(1, "h"), Q(1, "MWh"))
        self.assertEqual(Q(1, "USD/kWh") * Q("0.001", "MWh"), Q(1, "USD"))
        self.assertEqual(Q(1, "L/s") * Q(1, "h"), Q("3.6", "m3"))
        self.assertEqual(Q(1, "ft"), Q(12, "in"))
        self.assertEqual(Q("0.1", "m") + Q("1e2", "mm"), Q("20", "cm"))
        self.assertEqual(Q(50, "%"), Q("0.5", "1"))
        self.assertEqual(Q(1, "N*m"), Q(1, "J"))
        self.assertEqual(Q(1, "mΩ") * Q(1, "A"), Q(1, "mV"))

    def test_mistakes(self):
        for val, unit in [
            (True, "1"),
            (None, ""),
            ("nan", "Pa"),
            ("infinity", "N"),
            ("1e9999", "m"),
            (2, "mn"),
            (2, "m**s"),
            (2, "kwh"),
            (2, "m^31"),
            (2, "°C"),
            (1, "m^1.1"),
        ]:
            with self.subTest(value=val, unit=unit):
                with self.assertRaises(MeasureError):
                    Q(val, unit)
        for a in (
            lambda: Q(1, "kg") + Q(1, "N"),
            lambda: Q(1, "m") < Q(1, "s"),
            lambda: Q(1, "V") / Q(0, "A"),
        ):
            with self.assertRaises(MeasureError):
                a()

    def test_numeric_formats(self):
        self.assertEqual(number(" 9.1e1 in "), Q("91", "in"))
        self.assertEqual(number({"value": "3e3", "unit": "mm"}, "m"), Q(3, "m"))
        self.assertEqual(number("42", "cm"), Q("0.42", "m"))
        self.assertEqual(number("1.2 L/s", "m³/s"), Q(".0012", "m³/s"))
        with self.assertRaises(MeasureError):
            number("3 h", "mm")
        for x in ("3,5 ft", "1:50", "0xFF", "NaN", "1/2", "3kN to 5kN"):
            with self.assertRaises(MeasureError):
                number(x)

    def test_evaluate(self):
        values = {
            "a#/x": "1.5 m",
            "a#/y": "2000 mm",
            "t#/x": [2, "2.5 kg"],
            "a#/count": 3,
        }
        get = lambda selector: values[selector]
        self.assertTrue(prove('V("a#/x") < V("a#/y") <= Q(202,"cm")', get))
        self.assertTrue(prove('Sum("t#/x","kg") / V("a#/count") == Q(1.5,"kg")', get))
        self.assertTrue(
            prove('sqrt(V("a#/x") ** 2 + V("a#/y") ** 2) == Q(2500,"mm")', get)
        )
        self.assertFalse(prove('abs(V("a#/x") - V("a#/y")) < Q(500,"mm")', get))
        q = evaluate('max(V("a#/x"),V("a#/y"))/Q(1,"m")', get)
        self.assertEqual(q.value, Decimal(2))
        self.assertTrue(prove('V("a#/count") >= 1 and Count("t#/x") == 2', get))

    def test_expression_is_not_python(self):
        for formula in (
            "0 == 0",
            'V("x")',
            '__import__("os")',
            "False",
            'V("x").real',
            'V("x", bogus=0) == 1',
            'V("x")**9999==0',
            '[V("x")][0] == 1',
            'Q(0,"m") == V("x")',
            'V("x") / 0 < 2',
            'V("x") < 2 or True',
            'V("x") if 1 else 0',
            'Q("NaN") <= V("x")',
            'V("x") < 2 and 1 == 1',
            'sqrt(V("x")) == 2j',
        ):
            with self.subTest(formula=formula):
                with self.assertRaises(MeasureError):
                    prove(formula, lambda s: 0)
