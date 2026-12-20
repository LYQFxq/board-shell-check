"""Latest-only preview worker behavior; rendering stays off the Tk thread."""
import threading
import time
import unittest

from board_shell.ui_async_preview import LatestPreviewRenderer


class LatestPreviewRendererTests(unittest.TestCase):
    def test_rapid_requests_keep_only_newest_pending_and_result(self):
        started = threading.Event()
        release = threading.Event()
        calls = []

        def render(payload, cancelled):
            calls.append(payload)
            if payload == "slow":
                started.set()
                release.wait(2)
            return payload.upper()

        worker = LatestPreviewRenderer(render)
        self.addCleanup(worker.close)
        worker.submit("first", "slow")
        self.assertTrue(started.wait(1))
        worker.submit("obsolete", "obsolete")
        newest = worker.submit("newest", "newest")
        release.set()
        result = self._wait_result(worker)
        self.assertEqual(result.key, "newest")
        self.assertEqual(result.value, "NEWEST")
        self.assertEqual(result.token, newest)
        self.assertNotIn("obsolete", calls)

    def test_invalidation_discards_inflight_frame(self):
        started = threading.Event()
        release = threading.Event()

        def render(payload, cancelled):
            started.set()
            release.wait(2)
            return payload

        worker = LatestPreviewRenderer(render)
        self.addCleanup(worker.close)
        worker.submit("old", "frame")
        self.assertTrue(started.wait(1))
        worker.invalidate()
        release.set()
        time.sleep(.05)
        self.assertIsNone(worker.poll())

    def test_exception_is_returned_as_result_instead_of_escaping_worker(self):
        worker = LatestPreviewRenderer(lambda _payload, _cancelled: 1 / 0)
        self.addCleanup(worker.close)
        worker.submit("bad", None)
        result = self._wait_result(worker)
        self.assertEqual(result.key, "bad")
        self.assertIsInstance(result.error, ZeroDivisionError)

    @staticmethod
    def _wait_result(worker):
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            result = worker.poll()
            if result is not None:
                return result
            time.sleep(.005)
        raise AssertionError("preview result was not delivered")


if __name__ == "__main__":
    unittest.main()
