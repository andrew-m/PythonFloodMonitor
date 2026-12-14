import gc
import machine
import utime

import config
from pinky_display import PinkyDisplay
from watchdog import Watchdog
from wifi_helper import connect_wifi, disconnect_wifi


# --- Settings (overridable in config.py) -------------------------------------

SCHEDULED_MODE = getattr(config, "SCHEDULED_MODE", False)
CHECK_INTERVAL_S = getattr(config, "SCHEDULE_CHECK_INTERVAL_S", 60 * 60)
ERROR_RETRY_DELAY_S = getattr(config, "ERROR_RETRY_DELAY_S", 5 * 60)
MAX_CONSECUTIVE_FAILURES = getattr(config, "MAX_CONSECUTIVE_FAILURES", 3)
HTTP_TIMEOUT_S = getattr(config, "HTTP_TIMEOUT_S", 30)
WIFI_TIMEOUT_S = getattr(config, "WIFI_TIMEOUT_S", 30)
WATCHDOG_ENABLED = getattr(config, "WATCHDOG_ENABLED", True)
# The watchdog resets the Pico if the main loop makes no progress for this long.
# Must comfortably exceed one fetch/refresh cycle (a few minutes at most).
WATCHDOG_STALL_LIMIT_S = getattr(config, "WATCHDOG_STALL_LIMIT_S", 15 * 60)
# Routine reset once a night, during the first successful check in this UTC
# window. Three hours wide so an hourly check can't fall either side of it.
NIGHTLY_RESET_START_HOUR_UTC = getattr(config, "NIGHTLY_RESET_START_HOUR_UTC", 2)
NIGHTLY_RESET_END_HOUR_UTC = getattr(config, "NIGHTLY_RESET_END_HOUR_UTC", 5)
# Don't do the nightly reset unless we've been up this long (prevents repeats).
NIGHTLY_RESET_MIN_UPTIME_S = 4 * 60 * 60
# If the time is never learned from the server, reset after this much uptime.
FALLBACK_RESET_UPTIME_S = 30 * 60 * 60
HOSTNAME = "FloodMonitor-{}".format(getattr(config, "DEVICE_NUMBER", 1))

DEBUG_SCREEN_LINES = 24
DEBUG_SCREEN_TIME_MS = 20000


# --- Helpers ------------------------------------------------------------------

def _debug_tail(lines: list, max_lines: int) -> list:
    if max_lines <= 0:
        return []
    if len(lines) <= max_lines:
        return lines
    return lines[-max_lines:]


def _use_3color() -> bool:
    return bool(getattr(config, "USE_3COLOR", False))


def _framebuffer_url() -> str:
    if _use_3color():
        name = "FLETCHER_LATEST_3C_BIN_URL"
    else:
        name = "FLETCHER_LATEST_BIN_URL"
    url = getattr(config, name, "")
    if not url:
        raise ValueError("{} not set".format(name))
    return url


def _header(resp, name: str) -> str:
    headers = getattr(resp, "headers", None) or {}
    wanted = name.lower()
    for key in headers:
        if key.lower() == wanted:
            return headers[key]
    return ""


def _hour_from_http_date(value: str):
    """'Mon, 14 Dec 2026 03:00:00 GMT' -> 3 (UTC). None if it can't be parsed."""
    try:
        return int(value.split()[4].split(":")[0])
    except Exception:
        return None


_http_timeout_supported = True


def _http(method: str, url: str, debug_log: list):
    """HTTP request with a socket timeout, if this firmware's urequests supports one."""
    global _http_timeout_supported
    import urequests

    if _http_timeout_supported:
        try:
            return urequests.request(method, url, timeout=HTTP_TIMEOUT_S)
        except TypeError:
            _http_timeout_supported = False
            debug_log.append("HTTP timeout unsupported")
    return urequests.request(method, url)


def _read_exact_into(stream, buf) -> int:
    """Read len(buf) bytes from stream into buf without allocating. Returns bytes read."""
    mv = memoryview(buf)
    total = len(buf)
    got = 0
    readinto = getattr(stream, "readinto", None)
    while got < total:
        if readinto is not None:
            n = readinto(mv[got:])
        else:
            chunk = stream.read(min(1024, total - got))
            n = len(chunk) if chunk else 0
            if n:
                mv[got:got + n] = chunk
        if not n:
            break
        got += n
    return got


def _sleep_s(seconds: int, watchdog: Watchdog):
    """Sleep in short chunks, telling the watchdog we're still alive."""
    end = utime.time() + seconds
    while utime.time() < end:
        watchdog.pet()
        utime.sleep_ms(1000)
    watchdog.pet()


def _show_lines(display: PinkyDisplay, lines: list):
    display.clear()
    y = 5
    for line in _debug_tail(lines, DEBUG_SCREEN_LINES):
        display.text_black(line, 5, y)
        y += 10
    display.show()


def _show_error(display: PinkyDisplay, debug_log: list, exc: BaseException):
    msg = str(exc)
    msg = "{}: {}".format(type(exc).__name__, msg if msg else repr(exc))
    print("ERROR:", msg)
    debug_log.append("")
    debug_log.append("ERROR:")
    debug_log.append(msg)
    try:
        _show_lines(display, debug_log)
    except Exception as e:
        # The display itself may be what failed; carry on regardless.
        print("Could not show error:", e)


def _reset(reason: str):
    print("Resetting:", reason)
    disconnect_wifi()
    utime.sleep_ms(500)
    machine.reset()


# --- One fetch/display cycle --------------------------------------------------

def _fetch_wifi(download_buf, last_modified: str, debug_log: list) -> tuple:
    """Fetch the framebuffer into download_buf over one WiFi session.

    Returns (updated: bool, last_modified: str, server_hour_utc or None).
    Raises on any failure. WiFi is always shut down before returning.
    """
    import secrets

    url = _framebuffer_url()
    ssid = getattr(secrets, "WIFI_SSID", "")
    if not ssid:
        raise ValueError("WiFi SSID not set")
    password = getattr(secrets, "WIFI_PASSWORD", "")
    if not password:
        raise ValueError("WiFi password not set")

    debug_log.append("SSID: {}".format(ssid))
    debug_log.append("Password: [set]")
    debug_log.append("Hostname: {}".format(HOSTNAME))
    debug_log.append("Mode: {}".format("3-color" if _use_3color() else "2-color"))
    debug_log.append("URL: {}".format(url))
    debug_log.append("Connecting...")
    server_hour = None
    try:
        connect_wifi(ssid, password, timeout_s=WIFI_TIMEOUT_S, hostname=HOSTNAME)
        debug_log.append("Connected")
        try:
            debug_log.append("mem_free: {}".format(gc.mem_free()))
        except Exception:
            pass

        if last_modified:
            debug_log.append("Checking for updates...")
            resp = _http("HEAD", url, debug_log)
            try:
                status = getattr(resp, "status_code", 0)
                current = _header(resp, "Last-Modified")
                server_hour = _hour_from_http_date(_header(resp, "Date"))
            finally:
                resp.close()
            debug_log.append("HEAD: HTTP {}".format(status))
            if status == 200 and current and current == last_modified:
                debug_log.append("No update")
                return (False, last_modified, server_hour)
            debug_log.append("Update available")

        debug_log.append("Fetching...")
        resp = _http("GET", url, debug_log)
        try:
            status = getattr(resp, "status_code", 0)
            debug_log.append("HTTP {}".format(status))
            if status != 200:
                raise ValueError("HTTP status {}".format(status))
            expected = len(download_buf)
            length = _header(resp, "Content-Length")
            if length and int(length) != expected:
                raise ValueError("Expected {} bytes, server sent {}".format(expected, length))
            got = _read_exact_into(resp.raw, download_buf)
            debug_log.append("Got {} bytes".format(got))
            if got != expected:
                raise ValueError("Expected {} bytes, got {}".format(expected, got))
            new_last_modified = _header(resp, "Last-Modified")
            hour = _hour_from_http_date(_header(resp, "Date"))
            if hour is not None:
                server_hour = hour
        finally:
            resp.close()
        return (True, new_last_modified, server_hour)
    finally:
        debug_log.append("Disconnecting...")
        disconnect_wifi()


def _fetch_local(download_buf, debug_log: list):
    filename = str(getattr(config, "LOCAL_FRAMEBUFFER_FILENAME", "")).strip()
    if not filename:
        raise ValueError("LOCAL_FRAMEBUFFER_FILENAME is not set")
    debug_log.append("File: {}".format(filename))
    with open(filename, "rb") as f:
        got = _read_exact_into(f, download_buf)
    debug_log.append("Loaded {} bytes".format(got))
    if got != len(download_buf):
        raise ValueError("Expected {} bytes, got {}".format(len(download_buf), got))


def _run_cycle(display: PinkyDisplay, download_buf, last_modified: str, debug_log: list, show_debug: bool) -> tuple:
    """Run one fetch/display cycle. Raises on any failure.

    Returns (last_modified, server_hour_utc or None).
    """
    source = str(getattr(config, "FRAMEBUFFER_SOURCE", "local")).strip().lower()
    debug_log.append("Source: {}".format(source))

    server_hour = None
    if source == "wifi":
        updated, last_modified, server_hour = _fetch_wifi(download_buf, last_modified, debug_log)
        if not updated:
            return (last_modified, server_hour)
    elif source == "local":
        _fetch_local(download_buf, debug_log)
    else:
        raise ValueError("Unknown FRAMEBUFFER_SOURCE")

    gc.collect()
    if show_debug:
        debug_log.append("")
        debug_log.append("Success! Update in approx 20s")
        _show_lines(display, debug_log)
        utime.sleep_ms(DEBUG_SCREEN_TIME_MS)

    display.clear()
    if _use_3color():
        display.set_3color_framebuffer_bytes(download_buf)
    else:
        display.set_black_framebuffer_bytes(download_buf)
    display.show()
    return (last_modified, server_hour)


# --- Main loop ----------------------------------------------------------------

def _nightly_reset_due(uptime_s: int, server_hour) -> bool:
    if uptime_s >= FALLBACK_RESET_UPTIME_S:
        return True
    if server_hour is None or uptime_s < NIGHTLY_RESET_MIN_UPTIME_S:
        return False
    return NIGHTLY_RESET_START_HOUR_UTC <= server_hour < NIGHTLY_RESET_END_HOUR_UTC


_watchdog = None


def main():
    global _watchdog
    boot_time = utime.time()

    # Allocate everything big once, up front, so the heap doesn't fragment over time.
    # (The panel clear here takes ~20s, which also gives a window to interrupt over
    # USB before the watchdog is armed.)
    display = PinkyDisplay()
    download_buf = bytearray(display.frame_size(_use_3color()))

    watchdog = Watchdog(enabled=SCHEDULED_MODE and WATCHDOG_ENABLED, stall_limit_s=WATCHDOG_STALL_LIMIT_S)
    _watchdog = watchdog

    if not SCHEDULED_MODE:
        debug_log = []
        try:
            _run_cycle(display, download_buf, "", debug_log, show_debug=True)
        except Exception as e:
            _show_error(display, debug_log, e)
        return

    last_modified = ""
    failures = 0
    first_run = True
    while True:
        watchdog.pet()
        if failures >= MAX_CONSECUTIVE_FAILURES:
            _reset("{} consecutive failures".format(failures))

        gc.collect()
        debug_log = []
        try:
            last_modified, server_hour = _run_cycle(display, download_buf, last_modified, debug_log, show_debug=first_run)
            failures = 0
            first_run = False
        except Exception as e:
            failures += 1
            # The screen now shows the error, so force a full download and redraw
            # next time even if the server's file hasn't changed.
            last_modified = ""
            _show_error(display, debug_log, e)
            _sleep_s(ERROR_RETRY_DELAY_S, watchdog)
            continue

        if _nightly_reset_due(utime.time() - boot_time, server_hour):
            _reset("routine nightly reset")

        _sleep_s(CHECK_INTERVAL_S, watchdog)


def _run():
    try:
        main()
    except KeyboardInterrupt:
        # Ctrl-C over USB during development: drop to the REPL.
        if _watchdog is not None:
            _watchdog.keep_feeding()
        raise
    except BaseException as e:
        # Last resort: nothing should ever leave Pinky stuck at the REPL.
        try:
            print("Fatal error:", repr(e))
        except Exception:
            pass
        utime.sleep_ms(60 * 1000)
        _reset("fatal error")


_run()
