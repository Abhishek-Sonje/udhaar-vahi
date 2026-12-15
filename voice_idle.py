import asyncio
from time import monotonic


VOICE_IDLE_SECONDS = 120


class LedgerIdle:
    def __init__(self, timeout=VOICE_IDLE_SECONDS, clock=monotonic):
        self.timeout = timeout
        self.clock = clock
        self.deadline = self.clock() + timeout

    def note_activity(self):
        now = self.clock()
        if now >= self.deadline:
            return False
        self.deadline = now + self.timeout
        return True

    async def wait(self, sleep=asyncio.sleep):
        while (remaining := self.deadline - self.clock()) > 0:
            await sleep(remaining)
