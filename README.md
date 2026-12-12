# HAM RADIO VIRTUAL MIKE by IZ6KCQ

Free real-time microphone processor for ham radio on Windows: noise gate, de-esser, compressor, limiter, 10-band EQ with presets, tube preamp, reverbs, roger beep and voice keyer. PTT/VOX and CAT control (OmniRig, Yaesu/Kenwood serial, Icom CI-V), FTDX101-style display, two rig profiles.

![Platform](https://img.shields.io/badge/platform-Windows-blue) ![Python](https://img.shields.io/badge/python-3-yellow)

## Features

- **Audio chain:** noise gate, de-esser, voice changer, tube preamp, 80-3200 / 80-4500 Hz voice filter, 10-band equalizer (14 presets + 2 user slots), compressor, slapback / room / plate reverb, limiter
- **Meters:** VU meter, ALC, bar S-meter (TS-990 style), LED bars for gate / compressor gain reduction / output level, voice scope and TX spectrum
- **Radio control:** CAT through OmniRig, direct serial (Yaesu / Kenwood) or Icom CI-V; FTDX101-style frequency display with VFO A/B and mode; local time and UTC clock
- **PTT:** on-screen button, keyboard key, joystick / gamepad / USB button, or VOX with adjustable threshold, hang time and attack delay
- **Roger beep** (Old CB, selective call, Quindar and more) and **voice keyer** with 4 recordable messages
- **Two rig profiles** (RIG 1 / RIG 2) with separate settings, switched with one button
- Guided setup wizard and built-in manual (Italian / English)

## Download

Get the Windows installer from the [Releases](../../releases) page.

Notes:

- Windows SmartScreen may show "Windows protected your PC" because the program is not code-signed. Click "More info" > "Run anyway".
- The program runs as administrator (needed for OmniRig and the PTT key).
- CAT through OmniRig requires [OmniRig](https://www.dxatlas.com/OmniRig/) installed and configured.

Settings are stored in `%APPDATA%\VirtualMike_IZ6KCQ` (put an empty `portable.txt` next to the program to keep everything in its own folder).

## Build from source

Requirements: Python 3 (64-bit) and

```
pip install numpy scipy sounddevice pyserial pywin32 keyboard pyinstaller
```

Run directly: `python VirtualMike_IZ6KCQ.py`

Build the executable and the installer (needs [Inno Setup 6](https://jrsoftware.org/isinfo.php)): put `VirtualMike_IZ6KCQ.py`, `.iss`, `.ico` and `COMPILA_INSTALLER.bat` in a folder (not inside OneDrive) and run `COMPILA_INSTALLER.bat`. The installer is created in `installer\`.

## Support

The program is free. If you like it, you can make a voluntary donation: [ko-fi.com/iz6kcq](https://ko-fi.com/iz6kcq)

Feedback and suggestions: iz6kcq@gmail.com

73 de IZ6KCQ
