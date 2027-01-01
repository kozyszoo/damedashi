"""Locks between processes, private folders and the retry for files that are open elsewhere."""
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from damedashi import store

SRC = Path(store.__file__).resolve().parents[1]
ADD = """import sys, time
sys.path.insert(0, sys.argv[2])
from pathlib import Path
from damedashi import store
f = Path(sys.argv[1]) / "n.txt"
for _ in range(20):
    with store.locked(sys.argv[1]):
        n = int(f.read_text(encoding="utf-8"))
        time.sleep(0.002)
        f.write_text(str(n + 1), encoding="utf-8")
"""


class Store(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)

    def test_lock_between_processes(self):
        (self.dir / "n.txt").write_text("0", encoding="utf-8")
        ps = [subprocess.Popen([sys.executable, "-c", ADD, str(self.dir), str(SRC)]) for _ in range(4)]
        self.assertEqual([p.wait(60) for p in ps], [0] * 4)
        self.assertEqual((self.dir / "n.txt").read_text(encoding="utf-8"), "80")

    def test_lock_is_released_after_an_error(self):
        with self.assertRaises(ValueError), store.locked(self.dir):
            raise ValueError
        done = threading.Event()

        def again():
            with store.locked(self.dir):
                done.set()
        threading.Thread(target=again, daemon=True).start()
        self.assertTrue(done.wait(10))

    def test_write_while_it_is_being_read(self):
        f, stop, errors = self.dir / "a.json", threading.Event(), []
        store.write_json(f, {"n": 0})

        def reader():
            while not stop.is_set():
                try:
                    store.read_json(f)["n"]
                except Exception as e:
                    errors.append(repr(e))
                time.sleep(0.001)          # readers that never pause can keep the file open for longer than steady() waits
        ts = [threading.Thread(target=reader) for _ in range(3)]
        [t.start() for t in ts]
        try:
            for n in range(100):
                store.write_json(f, {"n": n})
        finally:
            stop.set()
            [t.join() for t in ts]
        self.assertEqual(errors, [])
        self.assertEqual(store.read_json(f)["n"], 99)

    def test_steady_tries_again_only_on_windows(self):
        for windows, tries in ((True, 3), (False, 1)):
            calls = []

            def action():
                calls.append(1)
                if len(calls) < 3:
                    raise PermissionError
            with mock.patch.object(store, "WINDOWS", windows):
                if windows:
                    store.steady(action)
                else:
                    self.assertRaises(PermissionError, store.steady, action)
            self.assertEqual(len(calls), tries)

    def test_steady_gives_up(self):
        start = time.monotonic()
        with mock.patch.object(store, "WINDOWS", True), self.assertRaises(PermissionError):
            store.steady(mock.Mock(side_effect=PermissionError), 0.1)
        self.assertLess(time.monotonic() - start, 2)


if __name__ == "__main__":
    unittest.main()
