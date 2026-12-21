# HAM RADIO VIRTUAL MIKE v1.2.1

## Fixed
- **REG RX (REPLAY RX)**: in v1.2.0 the recording stopped after about 0.1 s with the message "empty" when RX MONITOR was on and the RX input was a WASAPI or MME device. The recording now opens its own input again, as in v1.1.x.
- With an ASIO RX card the recording still shares the already open RX input (ASIO cannot open the same card twice). This case is not yet tested: please report any problem.

## Notes
- Install over the previous version: your settings are kept.
- Windows SmartScreen may warn because the program is not code-signed: "More info" > "Run anyway".
