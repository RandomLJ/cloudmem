import unittest
from retry import next_attempt


class RetryTests(unittest.TestCase):
    def test_before_deadline(self):
        self.assertEqual(next_attempt(2, 9), 7)

    def test_after_deadline(self):
        self.assertEqual(next_attempt(10, 9), 0)


if __name__ == "__main__":
    unittest.main()
