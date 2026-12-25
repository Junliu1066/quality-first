"""Check the exact expected test inventory, including actual completions."""
import argparse
from collections import Counter
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / 'skills/quality-first/scripts'))
from lifecycle_guard import guard_case, run_guarded  # noqa: E402


class Receipt(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.successes = Counter()

    def startTest(self, test):
        guard_case(test)
        super().startTest(test)

    def addSuccess(self, test):
        super().addSuccess(test)
        self.successes[test.id()] += 1


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--candidate', type=Path, default=ROOT, help='isolated test tree to execute')
    root = parser.parse_args().candidate.resolve(strict=True)
    expected = (root / 'cases.txt').read_text().splitlines()
    if not expected or len(set(expected)) != len(expected):
        sys.exit('Missing or duplicate required cases')
    runner = unittest.TextTestRunner(resultclass=Receipt, verbosity=2)
    result, unfinished = run_guarded(str(root / 'tests'), runner.run)
    if unfinished or not result.wasSuccessful() or result.skipped or result.expectedFailures:
        sys.exit('Test failure or missing evidence')
    if result.successes != Counter(expected) or result.testsRun != len(expected):
        sys.exit('Test inventory mismatch: review cases.txt against the protected baseline')


if __name__ == '__main__':
    main()
