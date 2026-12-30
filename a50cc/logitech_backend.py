"""Optional Logitech controls backed by Linux's libratbag tools.

Only devices exposed by ratbagd are offered DPI and button controls. Other
Logitech devices can be managed with Solaar when it is installed; this module
does not send guessed HID++ or USB commands.
"""
from __future__ import annotations

import re
import shutil
import subprocess


class LogitechBackendError(RuntimeError):
    pass


def ratbagctl_path():
    return shutil.which("ratbagctl")


def solaar_path():
    return shutil.which("solaar")


def _run(*args):
    binary = ratbagctl_path()
    if not binary:
        raise LogitechBackendError(
            "ratbagctl is not installed. On Nobara/Fedora install libratbag-ratbagd; elsewhere install your distribution's libratbag tools. "
            "ratbagd is normally started by D-Bus when ratbagctl is used."
        )
    try:
        result = subprocess.run(
            [binary, *map(str, args)], capture_output=True, text=True,
            timeout=8, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise LogitechBackendError(str(exc)) from exc
    if result.returncode:
        message = (result.stderr or result.stdout).strip()
        raise LogitechBackendError(message or "ratbagctl could not complete the request.")
    return result.stdout.strip()


def list_mice():
    """Return ratbagctl-supported mice as {name, device} dictionaries."""
    if not ratbagctl_path():
        return []
    output = _run("list")
    mice = []
    for line in output.splitlines():
        line = line.strip()
        if not line or ":" not in line:
            continue
        device, name = line.split(":", 1)
        name = name.strip()
        if device.strip() and "logitech" in name.lower():
            mice.append({"name": name, "device": device.strip()})
    return mice


def _device(device, *args):
    return _run(device, *args)


def dpi_values(device):
    output = _device(device, "dpi", "get-all")
    return sorted({int(value) for value in re.findall(r"\b\d{2,5}\b", output)})


def current_dpi(device):
    output = _device(device, "dpi", "get")
    match = re.search(r"\b(\d{2,5})\b", output)
    if not match:
        raise LogitechBackendError(f"Could not read the current DPI value: {output}")
    return int(match.group(1))


def set_dpi(device, dpi):
    supported = dpi_values(device)
    dpi = int(dpi)
    if supported and dpi not in supported:
        raise LogitechBackendError(f"{dpi} DPI is not listed as supported by this mouse.")
    _device(device, "dpi", "set", str(dpi))
    actual = current_dpi(device)
    if actual != dpi:
        raise LogitechBackendError(f"The mouse read back {actual} DPI after requesting {dpi}.")
    return actual


def button_count(device):
    output = _device(device, "button", "count")
    match = re.search(r"\b\d+\b", output)
    if not match:
        raise LogitechBackendError(f"Could not read the button count: {output}")
    return int(match.group(0))


def button_action(device, button):
    return _device(device, "button", str(int(button)), "action", "get")


def map_button_to_button(device, button, target):
    count = button_count(device)
    button, target = int(button), int(target)
    if not (0 <= button < count and 0 <= target < count):
        raise LogitechBackendError("That button number is outside this mouse's supported range.")
    # ratbagctl indexes the button being edited from zero, while a button
    # action's target number is the user's one-based button number.
    _device(device, "button", str(button), "action", "set", "button", str(target + 1))
    actual = button_action(device, button)
    if not re.search(rf"\bbutton\s+{target + 1}\b", actual, re.IGNORECASE):
        raise LogitechBackendError(
            f"The mouse did not confirm Button {button + 1} → Button {target + 1}; it reports {actual}."
        )
    return actual

