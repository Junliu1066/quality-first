"""Check the exact expected test inventory, including actual completions."""
from collections import Counter
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent


class Receipt(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.successes = Counter()

    def addSuccess(self, test):
        super().addSuccess(test)
        self.successes[test.id()] += 1


def main():
    expected = (ROOT / 'cases.txt').read_text().splitlines()
    if not expected or len(set(expected)) != len(expected):
        sys.exit('Missing or duplicate required cases')
    suite = unittest.defaultTestLoader.discover(str(ROOT / 'tests'))
    result = unittest.TextTestRunner(resultclass=Receipt, verbosity=2).run(suite)
    if not result.wasSuccessful() or result.skipped or result.expectedFailures:
        sys.exit('Test failure or missing evidence')
    if result.successes != Counter(expected) or result.testsRun != len(expected):
        sys.exit('Test inventory mismatch: review cases.txt against the protected baseline')


if __name__ == '__main__':
    main()
