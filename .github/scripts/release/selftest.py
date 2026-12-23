"""Runs the tests of the release scripts. Fails when a test fails, is skipped, or none is found."""

import os
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))

if __name__ == "__main__":
    sys.path.insert(0, HERE)
    suite = unittest.defaultTestLoader.discover(os.path.join(HERE, "tests"), top_level_dir=os.path.join(HERE, "tests"))
    result = unittest.TextTestRunner(verbosity=1).run(suite)
    print("selftest: %d tests, %d failures, %d errors, %d skipped" % (result.testsRun, len(result.failures), len(result.errors), len(result.skipped)))
    sys.exit(0 if result.wasSuccessful() and result.testsRun > 0 and not result.skipped else 1)
