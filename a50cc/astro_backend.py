"""ASTRO A50 Gen 4 onboard EQ backend using the eh-fifty project.

Only the Gen 4 USB protocol (9886:002c) is enabled here. Other generations
must not be sent Gen 4 commands.
"""

SUPPORTED_USB_IDS = {(0x9886, 0x002C)}


class AstroBackendError(RuntimeError):
    pass


def _device_class():
    try:
        from eh_fifty import Device
    except ImportError as exc:
        raise AstroBackendError(
            "The eh-fifty USB library is not installed in this app environment. "
            "Re-run install.sh to install the hardware-control dependency."
        ) from exc
    return Device


def read_headset_state():
    """Read active EQ slot, its five gains, and live Game/Chat rocker balance."""
    Device = _device_class()
    try:
        with Device() as dev:
            slot = int(dev.get_active_eq_preset())
            gains = list(dev.get_eq_preset_gain(slot).gain)
            balance = int(dev.get_balance())
    except Exception as exc:
        raise AstroBackendError(str(exc)) from exc
    if slot not in (1, 2, 3) or len(gains) != 5:
        raise AstroBackendError("The base station returned an unexpected EQ preset response.")
    if not 0 <= balance <= 255:
        raise AstroBackendError("The base station returned an invalid Game/Chat balance value.")
    return slot, [max(-7, min(7, int(v))) for v in gains], balance


def read_active_and_gains():
    slot, gains, _balance = read_headset_state()
    return slot, gains


def read_balance():
    """Read live A50 balance: 0 is all Game, 255 is all Chat."""
    Device = _device_class()
    try:
        with Device() as dev:
            balance = int(dev.get_balance())
    except Exception as exc:
        raise AstroBackendError(str(exc)) from exc
    if not 0 <= balance <= 255:
        raise AstroBackendError("The base station returned an invalid Game/Chat balance value.")
    return balance


def write_balance(raw_balance):
    """Write the A50 Gen 4 Game/Chat mix and verify it through GET_BALANCE.

    The Gen 4 protocol exposes command 0x73 as SET_DEFAULT_BALANCE. The
    implementation deliberately reads command 0x72 back immediately: a
    successful command acknowledgement alone is not treated as proof that
    the live mix changed.
    """
    raw = max(0, min(255, int(raw_balance)))
    Device = _device_class()
    try:
        with Device() as dev:
            dev.set_default_balance(raw)
            actual = int(dev.get_balance())
    except Exception as exc:
        raise AstroBackendError(str(exc)) from exc
    if not 0 <= actual <= 255:
        raise AstroBackendError("The base station returned an invalid Game/Chat balance.")
    if abs(actual - raw) > 2:
        raise AstroBackendError(
            f"The base station acknowledged the balance write but read back {actual}/255 "
            f"instead of {raw}/255. The live mix was not confirmed."
        )
    return actual


def read_slot(slot):
    if slot not in (1, 2, 3):
        raise AstroBackendError("Invalid onboard EQ slot.")
    Device = _device_class()
    try:
        with Device() as dev:
            gains = list(dev.get_eq_preset_gain(slot).gain)
    except Exception as exc:
        raise AstroBackendError(str(exc)) from exc
    if len(gains) != 5:
        raise AstroBackendError("The base station returned an unexpected EQ preset response.")
    return [max(-7, min(7, int(v))) for v in gains]


def activate_slot(slot):
    if slot not in (1, 2, 3):
        raise AstroBackendError("Invalid onboard EQ slot.")
    Device = _device_class()
    try:
        with Device() as dev:
            dev.set_active_eq_preset(slot)
            gains = list(dev.get_eq_preset_gain(slot).gain)
    except Exception as exc:
        raise AstroBackendError(str(exc)) from exc
    if len(gains) != 5:
        raise AstroBackendError("The base station returned an unexpected EQ preset response.")
    return [max(-7, min(7, int(v))) for v in gains]


def write_slot(slot, gains):
    if slot not in (1, 2, 3) or len(gains) != 5:
        raise AstroBackendError("Invalid EQ slot or five-band gain data.")
    safe_gains = [max(-7, min(7, int(v))) for v in gains]
    Device = _device_class()
    try:
        with Device() as dev:
            dev.set_eq_preset_gain(slot, safe_gains)
            dev.save_values()
    except Exception as exc:
        raise AstroBackendError(str(exc)) from exc
    return safe_gains


def surround_control_available():
    """Return True only when the installed Gen 4 library exposes both controls.

    The current upstream eh-fifty API does not expose Dolby/surround methods, so
    this normally returns False. No undocumented USB request is ever sent.
    """
    try:
        Device = _device_class()
    except AstroBackendError:
        return False
    return (callable(getattr(Device, "get_dolby_status", None)) and
            callable(getattr(Device, "set_dolby_status", None)))


def read_surround_state():
    if not surround_control_available():
        raise AstroBackendError(
            "This A50 protocol/library does not expose a verified surround-state read."
        )
    Device = _device_class()
    try:
        with Device() as dev:
            value = dev.get_dolby_status()
    except Exception as exc:
        raise AstroBackendError(str(exc)) from exc
    if hasattr(value, "enabled"):
        value = value.enabled
    elif hasattr(value, "dolby"):
        value = value.dolby
    if isinstance(value, str):
        lowered = value.strip().lower()
        if lowered in ("on", "enabled", "true", "1"):
            return True
        if lowered in ("off", "disabled", "false", "0"):
            return False
        raise AstroBackendError("The headset returned an unknown surround state.")
    if isinstance(value, (bool, int)):
        return bool(value)
    raise AstroBackendError("The headset returned an unsupported surround-state value.")


def set_surround_state(enabled):
    if not surround_control_available():
        raise AstroBackendError(
            "This A50 protocol/library does not expose a verified surround toggle."
        )
    Device = _device_class()
    try:
        with Device() as dev:
            dev.set_dolby_status(bool(enabled))
    except Exception as exc:
        raise AstroBackendError(str(exc)) from exc
    return read_surround_state()
