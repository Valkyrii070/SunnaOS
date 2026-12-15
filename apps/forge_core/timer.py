"""Restartable delays and polls owned by a workspace."""
class Timer:
    def __init__(self, loop, milliseconds, callback, *, repeat=False):
        self.loop = loop
        self.delay = milliseconds
        self.callback = callback
        self.repeat = repeat
        self.handle = None

    def start(self):
        self.stop()
        if self.repeat:
            self.handle = self.loop.every(self.delay, self.callback)
        else:
            self.handle = self.loop.later(self.delay, self._once)

    def _once(self):
        self.handle = None
        self.callback()

    def stop(self):
        if self.handle is not None:
            self.handle.cancel()
            self.handle = None

    def isActive(self):
        return self.handle is not None
