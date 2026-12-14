import machine
import utime


# The RP2040 hardware watchdog can't wait longer than ~8.3s, but an e-ink refresh,
# a TLS download or the hourly sleep all take longer than that. So a 1s timer
# feeds the hardware watchdog, but only while the main loop keeps calling pet().
# If the main loop stops making progress for stall_limit_s (stuck socket, wedged
# driver, anything), feeding stops and the hardware resets the Pico ~8s later.
# If the whole interpreter locks up, the timer stops too, with the same result.
_HW_TIMEOUT_MS = 8000
_FEED_PERIOD_MS = 1000


class Watchdog:
    def __init__(self, enabled: bool, stall_limit_s: int):
        self._last_pet = utime.ticks_ms()
        self._limit_ms = int(stall_limit_s * 1000)
        self._wdt = None
        self._timer = None
        if not enabled:
            return
        self._wdt = machine.WDT(timeout=_HW_TIMEOUT_MS)
        # Create the bound method here: the callback runs in interrupt context,
        # where allocating memory isn't allowed.
        self._callback = self._tick
        self._timer = machine.Timer(period=_FEED_PERIOD_MS, mode=machine.Timer.PERIODIC, callback=self._callback)

    def _tick(self, _timer):
        if utime.ticks_diff(utime.ticks_ms(), self._last_pet) < self._limit_ms:
            self._wdt.feed()

    def pet(self):
        """Tell the watchdog the main loop is still making progress."""
        self._last_pet = utime.ticks_ms()

    def keep_feeding(self):
        """Feed regardless of progress (after Ctrl-C, so the REPL stays usable).

        The hardware watchdog can't be stopped: a soft reboot (Ctrl-D / Thonny
        Stop) still ends with a hardware reset ~8s later.
        """
        self._limit_ms = 1 << 29
