# Dolby support notes — ASTRO A50 Gen 4

## Current result

The application does not issue a Dolby USB command. The published Gen 4 `eh-fifty`
protocol documents the possibility of get/set Dolby status but does not implement it;
its command enum has no Dolby request. The user's A50 HID input capture also did not
record button events. Therefore no command ID or reliable software state is established.

## Safe operation

- Use the physical Dolby button on the headset to switch the base station's Dolby mode.
- For the base station's Dolby Digital processing, use a compatible optical/TOSLINK
  source and configure it for Dolby Digital / Bitstream output.
- Do not send guessed vendor HID commands.
- Do not display a software ON/OFF state unless a future read/write command is verified
  against actual A50 Gen 4 hardware.

## What would be needed for real software control

A verified capture or protocol implementation showing (1) the request or feature report,
(2) its response/state semantics, and (3) successful on/off read-back on Gen 4 hardware.
Until those are available, the UI offers hardware instructions only.
