"""runloop.until(function, timeout) polls the predicate (issue #24)."""
import sys
import unittest
import mock_js
import spike_bridge as sb

try:
    import asyncio
except ImportError:  # pragma: no cover
    import uasyncio as asyncio


def _run(coro):
    return asyncio.run(coro)


class TestRunloopUntil(unittest.TestCase):

    def setUp(self):
        mock_js.bridge_mock.install()

    def test_returns_immediately_when_predicate_already_true(self):
        self.assertTrue(_run(sb.runloop.until(lambda: True)))
        # No polling wait was needed.
        self.assertEqual(mock_js.bridge_mock.all(), [])

    def test_polls_until_predicate_becomes_true(self):
        calls = [0]

        def pred():
            calls[0] += 1
            return calls[0] >= 4

        self.assertTrue(_run(sb.runloop.until(pred)))
        self.assertEqual(calls[0], 4)
        # One bridge wait between each failed poll (3 failures -> 3 waits).
        waits = [c for c in mock_js.bridge_mock.all() if c['type'] == 'wait']
        self.assertEqual(len(waits), 3)

    def test_times_out_and_returns_false(self):
        self.assertFalse(_run(sb.runloop.until(lambda: False, timeout=50)))
        waits = [c for c in mock_js.bridge_mock.all() if c['type'] == 'wait']
        self.assertEqual(sum(c['ms'] for c in waits), 50)

    def test_zero_timeout_means_no_timeout(self):
        calls = [0]

        def pred():
            calls[0] += 1
            return calls[0] >= 200

        self.assertTrue(_run(sb.runloop.until(pred, timeout=0)))
        self.assertEqual(calls[0], 200)

    def test_accepts_async_predicate(self):
        calls = [0]

        async def pred():
            calls[0] += 1
            return calls[0] >= 2

        self.assertTrue(_run(sb.runloop.until(pred)))
        self.assertEqual(calls[0], 2)

    def test_predicate_sees_state_change_between_polls(self):
        # Mimics "drive until sensor X": state flips after a few waits.
        state = {'n': 0}
        orig = sb._bridge_call

        def fake(cmd):
            if cmd.get('type') == 'wait':
                state['n'] += 1
            return orig(cmd)

        sb._bridge_call = fake
        try:
            self.assertTrue(_run(sb.runloop.until(lambda: state['n'] >= 5)))
        finally:
            sb._bridge_call = orig


if __name__ == '__main__':
    unittest.main()
