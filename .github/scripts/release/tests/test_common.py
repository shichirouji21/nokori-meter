import json
import os
import tempfile
import unittest

import common
from common import Refused, sha256_bytes


class Acquire(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir, self.ledger, self.pauses = d.name, os.path.join(d.name, "ledger"), []

    def lines(self):
        with open(self.ledger) as f:
            return [json.loads(l) for l in f]

    def test_a_command_is_tried_three_times_and_each_time_is_recorded(self):
        with self.assertRaises(Refused):
            common.acquire_by(["/bin/sh", "-c", "exit 4"], self.ledger, sleep=self.pauses.append)
        self.assertEqual([(l["attempt"], l["status"]) for l in self.lines()], [(1, 4), (2, 4), (3, 4)])
        self.assertEqual(len(self.pauses), 2)

    def test_it_stops_at_the_first_success(self):
        common.acquire_by(["/bin/sh", "-c", "test -e %s/x || { touch %s/x; exit 1; }" % (self.dir, self.dir)], self.ledger, sleep=self.pauses.append)
        self.assertEqual([l["status"] for l in self.lines()], [1, 0])

    def test_a_file_with_other_content_than_its_pin_is_refused_and_not_replaced(self):
        path = os.path.join(self.dir, "file")
        with open(path, "wb") as f:
            f.write(b"x")
        common.fetch(["https://invalid.invalid/x"], sha256_bytes(b"x"), path, self.ledger)
        with self.assertRaises(Refused):
            common.fetch(["https://invalid.invalid/x"], sha256_bytes(b"y"), path, self.ledger)
        self.assertFalse(os.path.exists(self.ledger))

    def test_no_other_protocol_than_https(self):
        with self.assertRaises(Refused):
            common.fetch(["http://127.0.0.1:9/x", "file:///etc/hosts"], "0" * 64, os.path.join(self.dir, "y"), self.ledger, sleep=self.pauses.append)
        self.assertEqual({l["sha256"] for l in self.lines()}, {None})
        self.assertEqual(os.listdir(self.dir), ["ledger"])

    def test_the_exit_status_of_a_command_counts_and_not_its_words(self):
        self.assertEqual(common.run(["/bin/sh", "-c", "echo out; echo err >&2"]), "out\n")
        with self.assertRaises(Refused) as e:
            common.run(["/bin/sh", "-c", "echo All tests passed; exit 3"])
        self.assertIn("status 3", str(e.exception))


if __name__ == "__main__":
    unittest.main()
