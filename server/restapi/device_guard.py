"""Check the live Server Device after queueing and parsing a native LAN write."""

from contextlib import contextmanager


@contextmanager
def client_device_access(manager, request, *, switching=False):
    restricted = request is not None and request.headers.get("x-vcc-client-only") == "1"
    if not restricted and not switching:
        yield True
        return

    # Serialize start requests with the check AND the protected operation.
    # The manager lock is reentrant for slot changes such as beatriceSelection.
    with manager._model_registration_lock:
        if not restricted:
            yield True
            return
        device = manager.serverDevice
        yield (
            not switching
            and getattr(device.settings, "serverAudioStated", None) == 0
            and getattr(device, "_device_state", None) == "stopped"
            and getattr(device, "_device_owns_audio", None) is False
            and getattr(device, "_active_streams", None) == ()
        )
