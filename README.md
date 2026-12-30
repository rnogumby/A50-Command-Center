# ASTRO A50 Audio Center — v1.11

A native PyQt6 desktop application for Nobara Linux and Linux desktops, focused on ASTRO A50 headset audio.

## Interface preview

![ASTRO A50 Audio Center EQ sliders](docs/screenshots/eq-sliders.png)

## Audio controls

- Read, switch, and save the three onboard A50 Gen 4 EQ presets.
- Edit the five headset EQ gains and save them to the selected preset.
- Adjust and monitor the live Game / Chat balance.
- Show guidance for the A50 Gen 4 physical Dolby control.

## Onboard EQ presets

- Three preset slots stored on the headset/base station (Preset 1, 2 and 3).
- Connect and read the active onboard preset.
- Switch the active onboard preset from the app.
- Read the five EQ gain values for the selected slot.
- Adjust the five gains (-7 dB to +7 dB) and explicitly save them to the selected headset slot.
- Local PC EQ profile and Game/Voice preference controls remain available.

## Dolby / surround sound control — Gen 4

The app includes a Dolby help panel, but it does **not** claim to switch Dolby on/off
through USB. The published `eh-fifty` Gen 4 command set has no verified Dolby status
or setter command; its original documentation explicitly marked get/set Dolby status
as possibly not possible. The A50 Gen 4 Dolby processor is selected with the physical
Dolby button on the headset. For Dolby Digital processing by the base station, use a
compatible optical (TOSLINK) source configured for Dolby Digital / Bitstream output.
A USB-only or PCM-only connection should not be assumed to activate the base station's
optical Dolby processor. No undocumented USB command is sent by this application.

The GUI's **HOW TO ENABLE DOLBY** button explains the hardware setup. It is deliberately
not an ON/OFF software toggle, because the app cannot verify the actual hardware state.

## Hardware compatibility — important

Actual onboard preset read/write is enabled **only for ASTRO A50 Gen 4** with USB ID
`9886:002c`, using the `eh-fifty` community library. This is the same protocol path
used by the original v0.1 prototype. It has not been tested against every firmware
revision or physical unit; use at your own risk and verify the result on the headset.

A50 Gen 5 and A50 X are detected separately but are not sent Gen 4 commands. Their
hardware protocols need separate implementations and testing.

The five-band onboard protocol exposes five gain values. The frequency boxes are
retained as PC-side profile settings; changing them does not alter the headset's
fixed onboard EQ center frequencies. Game/Voice balance is still a locally saved
preference and does not yet control the headset's physical rocker/mix.

## Install on Nobara

Extract the ZIP, open a terminal in the extracted folder, then run:

```bash
chmod +x install.sh
./install.sh
```

Launch from the KDE application menu, or run:

```bash
~/.local/bin/a50-command-center
```

The installer creates a private Python environment and installs PyQt6, PyUSB and
`eh-fifty`. It does not add system-wide udev rules or run USB commands as root.
If USB permissions prevent access, reconnect the base station and check the Linux
user-session USB access policy before changing system permissions.

## Uninstall

```bash
chmod +x uninstall.sh
./uninstall.sh
```

Unofficial community project; not affiliated with Logitech or ASTRO.


## v1.8 Game / Chat balance

This release includes the Game / Chat balance GUI changes from the Balance Fix source: slider-to-hardware conversion, CENTER BALANCE action, and hardware read-back verification. Physical rocker changes continue to be mirrored into the GUI. The write path uses the eh-fifty `set_default_balance()` method followed by `get_balance()` read-back; actual live-mix behavior should be confirmed on the connected A50 Gen 4.
