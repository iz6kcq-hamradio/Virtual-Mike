# HAM RADIO VIRTUAL MIKE by IZ6KCQ

Free real-time microphone processor for ham radio on Windows: noise gate, de-esser, compressor, limiter, switchable graphic / parametric EQ with presets, tube preamp, reverbs, roger beep and voice keyer. PTT/VOX and CAT control (OmniRig, Yaesu/Kenwood serial, Icom CI-V), FTDX101-style display, two rig profiles.

![HAM RADIO VIRTUAL MIKE](docs/interfaccia.png)

![Platform](https://img.shields.io/badge/platform-Windows-blue) ![License](https://img.shields.io/badge/license-freeware-green)

## Features

- **Four rack modules:** VM-1 meters and display, VM-2 audio / DSP with active-effects panel and TX spectrum, VM-3 equalizer and effects, VM-4 PTT, voice keyer and REPLAY RX
- **Audio chain:** noise gate, de-esser, voice changer, tube preamp, Big Bottom, Aural Exciter, phase rotator, multiband compressor, speech clipper, noise reduction, 80-3200 / 80-4000 Hz voice filter, switchable equalizer (9-band graphic +/-12 dB in 0.5 dB steps, or 3-band parametric in FTDX101 style; 14 presets + 2 user slots each) with a live response-curve display, compressor, slapback / room / plate reverb, limiter
- **Automatic setup:** automatic MIC IN and GATE adjustment (no transmission), automatic TX level calibration against the radio's ALC (target 30), selectable audio buffer 128-1024 with low-latency tips
- **Meters:** VU meter, ALC, bar S-meter (TS-990 style), LED bars, voice scope and TX spectrum
- **Radio control:** CAT through OmniRig, direct serial (Yaesu / Kenwood) or Icom CI-V; FTDX101-style display with VFO A/B, mode, local time and UTC
- **PTT:** on-screen button, keyboard key, joystick / gamepad / USB button, or VOX
- **Voice keyer** with 6 recordable messages, **REPLAY RX** (record what you receive and play it back), per-function level sliders and configurable hotkeys (F1-F12, Ctrl+1...9)
- **Roger beep** (Old CB, selective call, Quindar and more)
- **Two rig profiles** (RIG 1 / RIG 2) with separate settings, switched with one button
- Update check, DPI-sharp graphics and automatic adaptation to multi-monitor setups
- **Languages:** Italian, English, German, French, Spanish, Portuguese
- Built-in manual in all six languages

## Download

Get the Windows installer from the [Releases](../../releases) page.

Notes:

- Windows SmartScreen may show "Windows protected your PC" because the program is not code-signed. Click "More info" > "Run anyway".
- The program runs as administrator (needed for OmniRig and the PTT key).
- CAT through OmniRig requires [OmniRig](https://www.dxatlas.com/OmniRig/) installed and configured.

Settings are stored in `%APPDATA%\VirtualMike_IZ6KCQ` (put an empty `portable.txt` next to the program to keep everything in its own folder).

## Manual

[Manuale_VirtualMike_IZ6KCQ_v1.4.0.pdf](Manuale_VirtualMike_IZ6KCQ_v1.4.0.pdf) - user manual in Italian, English, German, French, Spanish and Portuguese (also available inside the program from the Manual menu).

## Support and feedback

Bug reports and suggestions: open an [Issue](../../issues) or use the Info menu of the program. If you like the program you can support it with a voluntary donation: [ko-fi.com/iz6kcq](https://ko-fi.com/iz6kcq).

## Licence

Freeware, all rights reserved - see [LICENSE](LICENSE).
