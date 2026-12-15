import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

from agent import handle_session
from voice_idle import LedgerIdle, VOICE_IDLE_SECONDS


class LedgerIdleTest(unittest.IsolatedAsyncioTestCase):
    async def test_disconnects_after_two_minutes_without_ledger_activity(self):
        now = [0]
        idle = LedgerIdle(clock=lambda: now[0])
        waits = []

        async def advance(seconds):
            waits.append(seconds)
            now[0] += seconds

        # The microphone can hear unrelated conversation throughout this period.
        # That speech has no ledger event to extend the deadline.
        await idle.wait(sleep=advance)
        self.assertEqual(waits, [120])
        self.assertEqual(now[0], VOICE_IDLE_SECONDS)
        self.assertFalse(idle.note_activity())

    async def test_ledger_activity_extends_the_running_timeout(self):
        now = [0]
        idle = LedgerIdle(clock=lambda: now[0])
        waits = []

        async def advance(seconds):
            if not waits:
                now[0] = 75
                self.assertTrue(idle.note_activity())
            waits.append(seconds)
            now[0] = sum(waits)

        await idle.wait(sleep=advance)
        self.assertEqual(waits, [120, 75])
        self.assertEqual(now[0], 195)

    async def test_worker_disconnects_even_if_microphone_hears_conversation(self):
        closed = asyncio.Event()
        session = Mock()
        session.start = AsyncMock()
        handlers = {}

        def on_session_event(event):
            def register(callback):
                handlers[event] = callback
                return callback
            return register

        session.on.side_effect = on_session_event
        ctx = Mock()
        ctx.connect = AsyncMock()
        ctx.room.name = "draft-room-live"
        ctx.job.metadata = "en"
        ctx.room.local_participant.publish_data = AsyncMock()
        ctx.shutdown.side_effect = lambda **_: closed.set()

        with (patch("agent.AgentSession", return_value=session),
              patch("agent.realtime_model"),
              patch("agent.ledger.initialize"),
              patch("agent.LedgerIdle", return_value=LedgerIdle(timeout=0.05))):
            await handle_session(ctx)

        handlers["user_state_changed"](SimpleNamespace(new_state="speaking"))
        handlers["user_input_transcribed"](SimpleNamespace(
            is_final=True, transcript="Can you explain the project documentation?", item_id="ambient",
        ))
        await asyncio.wait_for(closed.wait(), timeout=1)

        ctx.room.local_participant.publish_data.assert_awaited_once_with(
            "idle", topic="ledger-session", destination_identities=["shopkeeper"],
        )
        ctx.shutdown.assert_called_once_with(reason="ledger idle timeout")
        await ctx.add_shutdown_callback.call_args.args[0]()
