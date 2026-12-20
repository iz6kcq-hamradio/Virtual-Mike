# HAM RADIO VIRTUAL MIKE v1.2.0

## New
- **Automatic update**: when a newer version exists an "UPDATE" button appears in the menu bar. A window shows what is new, the program downloads the installer from GitHub, checks its SHA-256, installs and restarts by itself (from v1.2.0 onwards).
- **CAT**: radio list as in Rig Health Monitor (about 80 models). Choosing a radio fills in protocol, baud, CI-V address and Hamlib model. New HAMLIB mode (rigctld), MIC or DATA PTT.
- **RX MONITOR**: listen to the radio RX audio on the PC headphones or speakers, with its own volume slider in VM-2 and automatic mute while transmitting.
- **Voice monitor**: separate volume slider, and an option to hear your voice only while transmitting (on by default).
- **ASIO drivers** in the device lists, channel choice (Ch), automatic clock-drift compensation between sound cards.
- **Buffer 64** (experimental) added; the radio output now has a ~25 ms reserve, so transmission is clean also at 128 and 64.
- **Equalizer**: new presets (graphic: Conventional, High boost, Formant, Bass boost, Rag-chew, DX, Contest, eSSB...; parametric: Heil, Rag-chew, DX, Contest, Processor, Studio, Anti-boom...), different for each EQ type.
- **Microphone type** selector (dynamic / condenser / headset) that adapts the presets.
- **4 user presets per equalizer** with custom names (SAVE asks the name, right-click renames).
- **TUNE tone** button in VM-4 for calibrating an amplifier or tuning an antenna tuner (frequency and maximum time adjustable).
- **COMP ON / OFF** button under the COMP knob (80 % / 20 %, levels adjustable in Settings > Audio).
- **AGC MIC** slow leveller for the microphone.
- Explanation tooltips on RIG 1/2, VM-2 buttons, microphone type and equalizer type.
- Manual updated in 6 languages (IT, EN, DE, FR, ES, PT), new chapter "What's new in version 1.2.0".

## Notes
- Only one ASIO card can be used at a time. Use WASAPI entries for the other devices.
- With two USB sound cards use different USB ports.
- Hamlib must be installed separately (rigctld.exe) to use the HAMLIB mode.
- Install over the previous version: your settings are kept.
- Windows SmartScreen may warn because the program is not code-signed: "More info" > "Run anyway".
