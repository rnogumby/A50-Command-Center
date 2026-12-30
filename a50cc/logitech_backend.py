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
    # Fedora/Nobara ratbagctl uses: ratbagctl <device> <command> ...
    return _run(device, *args)


def dpi_stages(device):
    """Return (profile_index, DPI values) for the active profile's resolution slots."""
    profile_text = _device(device, "profile", "active", "get")
    match = re.search(r"\b(\d+)\b", profile_text)
    if not match:
        raise LogitechBackendError(f"Could not read the active profile: {profile_text}")
    profile = int(match.group(1))
    info = _device(device, "profile", str(profile), "get")
    stages = []
    for line in info.splitlines():
        row = re.match(r"\s*(\d+)\s*:\s*(\d+)\s*dpi\b(.*)$", line, re.IGNORECASE)
        if row:
            stages.append({"index": int(row.group(1)), "dpi": int(row.group(2)),
                           "active": "active" in row.group(3).lower(),
                           "default": "default" in row.group(3).lower(),
                           "disabled": "disabled" in row.group(3).lower()})
    if not stages:
        raise LogitechBackendError("The active profile did not report any DPI stages.")
    return profile, stages


def set_dpi_stages(device, values):
    profile, stages = dpi_stages(device)
    if len(values) != len(stages):
        raise LogitechBackendError("The number of DPI stages must match the mouse's supported slots.")
    for stage, dpi in zip(stages, values):
        allowed = dpi_values(device)
        dpi = int(dpi)
        if allowed and dpi not in allowed:
            raise LogitechBackendError(f"{dpi} DPI is not supported by this mouse.")
        resolution_args = ("profile", str(profile), "resolution", str(stage["index"]))
        if stage.get("disabled"):
            _device(device, *resolution_args, "enabled", "set")
        _device(device, *resolution_args, "dpi", "set", str(dpi))
    return dpi_stages(device)[1]


def mouse_snapshot(device):
    """Read the current profile, DPI slots, and button actions for the UI."""
    profile, stages = dpi_stages(device)
    count = button_count(device)
    actions = {button: button_action(device, button) for button in range(count)}
    return profile, stages, count, actions


def bind_resolution_cycle(device, button):
    count = button_count(device)
    button = int(button)
    if not 1 <= button < count:
        raise LogitechBackendError("Choose a button other than Button 1 (left click) for DPI cycling.")
    _device(device, "button", str(button), "action", "set", "special", "resolution-cycle-up")
    return button_action(device, button)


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
    dpi = int(dpi)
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

