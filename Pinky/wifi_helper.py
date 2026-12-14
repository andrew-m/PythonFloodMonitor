import network
import utime


_STATUS_TEXT = {
    -3: "wrong password",
    -2: "network not found",
    -1: "connection failed",
    0: "idle",
    1: "joining",
    2: "no IP address",
    3: "connected",
}


def _status_text(wlan) -> str:
    try:
        status = wlan.status()
    except Exception:
        return "unknown"
    return "{} ({})".format(_STATUS_TEXT.get(status, "status"), status)


def _set_hostname(wlan, hostname: str):
    # Must be set before the interface is activated. network.hostname() is the
    # current API; older firmware used wlan.config(hostname=...).
    if not hostname:
        return
    try:
        network.hostname(hostname)
        return
    except Exception:
        pass
    try:
        wlan.config(hostname=hostname)
    except Exception:
        pass


def connect_wifi(ssid: str, password: str, timeout_s: int = 30, hostname: str = "") -> None:
    """Connect to WiFi. Raises RuntimeError (after tidying up) if it fails.

    Callers should always call disconnect_wifi() when finished, in a finally block.
    """
    wlan = network.WLAN(network.STA_IF)
    _set_hostname(wlan, hostname)
    wlan.active(True)

    if wlan.isconnected():
        return

    wlan.connect(ssid, password)

    start = utime.time()
    while not wlan.isconnected():
        if utime.time() - start > timeout_s:
            reason = _status_text(wlan)
            # Abandon the half-finished attempt so the router isn't left with a
            # dangling association and the next attempt starts clean.
            disconnect_wifi()
            raise RuntimeError("WiFi connect failed: {}".format(reason))
        utime.sleep_ms(500)


def disconnect_wifi():
    """Leave the network politely and power the radio down. Never raises."""
    wlan = network.WLAN(network.STA_IF)
    try:
        # Always disconnect (not only when connected) so an in-progress join is
        # abandoned too. This tells the router we're leaving.
        wlan.disconnect()
    except Exception:
        pass
    try:
        wlan.active(False)
    except Exception:
        pass
