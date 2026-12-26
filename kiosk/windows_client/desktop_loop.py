import ctypes
import ctypes.wintypes as wt
import heapq
import itertools
import queue
import time

from kiosk.launcher.windows import api, user


class Scheduler:
    def __init__(self, dispatch, failure, clock=time.monotonic):
        self.queue = queue.SimpleQueue()
        self.timers = []
        self.sequence = itertools.count()
        self.dispatch = dispatch
        self.failure = failure
        self.clock = clock
        self.running = True

    def after(self, milliseconds, callback, *args):
        heapq.heappush(self.timers, (self.clock() + milliseconds / 1000, next(self.sequence), callback, args))

    def notify(self, kind, value=None):
        self.queue.put((kind, value))

    def handle(self, callback, *args):
        try:
            callback(*args)
        except Exception as error:
            self.failure(error)

    def cycle(self):
        for _ in range(128):
            if not self.running:
                return
            try:
                pair = self.queue.get_nowait()
            except queue.Empty:
                break
            self.handle(self.dispatch, *pair)
        now = self.clock()
        while self.running and self.timers and self.timers[0][0] <= now:
            _, _, callback, args = heapq.heappop(self.timers)
            self.handle(callback, *args)

    def run(self):
        poll = api(user, "PeekMessageW", wt.BOOL, ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT, wt.UINT)
        translate = api(user, "TranslateMessage", wt.BOOL, ctypes.POINTER(wt.MSG))
        dispatch = api(user, "DispatchMessageW", ctypes.c_ssize_t, ctypes.POINTER(wt.MSG))
        wait = api(user, "MsgWaitForMultipleObjects", wt.DWORD, wt.DWORD, ctypes.c_void_p, wt.BOOL, wt.DWORD, wt.DWORD)
        message = wt.MSG()
        while self.running:
            while poll(ctypes.byref(message), None, 0, 0, 1):
                translate(ctypes.byref(message))
                dispatch(ctypes.byref(message))
            self.cycle()
            wait(0, None, False, 45, 0x04FF)
