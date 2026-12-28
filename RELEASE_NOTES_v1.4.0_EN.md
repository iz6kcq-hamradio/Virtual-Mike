# HAM RADIO VIRTUAL MIKE by IZ6KCQ — v1.4.0

## New: TCI connection (Expert Electronics SunSDR / ExpertSDR)

The program can now control a radio over the **TCI** protocol and exchange its audio through the local network, with no USB audio cable and no serial port. Tested with a SunSDR2 PRO + ExpertSDR3 running on another PC connected by cable.

- **New CAT mode "TCI"** (Settings > Radio / CAT): VFO A and B frequency, mode and **S-meter** read from the radio; PTT via the TCI command.
- **RX/TX audio via TCI**: the processed voice goes to the radio over the network; received audio arrives over the network, so RX MONITOR (headphone listening) and REPLAY RX work. With this option the Radio output and the RX input of the Audio page are not needed.
- **PWR meter**: TCI does not provide ALC, so in TCI mode the ALC meter becomes **PWR** and shows the output power read from the radio; the **PWR (W)** field sets the full scale.
- **Automatic TX level calibration with TCI**: not available; the program shows a window explaining how to set the TX LEVEL by hand while watching the PWR meter. With TCI the TX LEVEL must be raised until the power reaches the one set on the radio.
- **Stable transmission**: dedicated buffer with a reserve for the TCI stream, no RX audio traffic delaying TX, and a shorter RX monitor delay when switching from TX to RX.
- In the TCI settings page, a short description of the value to enter appears under each field.
- TCI settings (IP, port, receiver, audio via TCI, PWR full scale) are saved separately for RIG 1 and RIG 2.
- No library to install: the WebSocket client is built into the program.
- Diagnostics: the lines of `iz6kcq_error.log` starting with `TCI` report the peak sent, power, buffer gaps and the intervals of the radio's requests.

## Other changes
- **Version number** in the window title, after the program name.
- **RX monitor**: with the volume slider at its minimum the audio now really goes to zero.
- **Rewritten manual** (in the program and PDF, 6 languages): the per-version "What's new" chapters are gone; 17 topic-based chapters with a complete description of all functions and settings, including TCI mode. The PDF shows the version in its title.

## How to use it
1. In ExpertSDR enable the TCI server (default port 50001).
2. Settings > Radio / CAT: CAT mode = TCI; enter IP, port and receiver number; leave "RX/TX audio via TCI" on.
3. Press CONNECT.
4. Set the TX LEVEL by hand using the PWR meter (see the chapter "Automatic TX level calibration", paragraph WITH TCI).
