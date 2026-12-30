# SmartScanner by Junior — v1.0.0

Passive SDR scanning and authorized clear voice recording for Debian 13 amd64. One worker per USB RTL-SDR serial. Public source release based on the operator-approved RC3. [Português](README.md).

## Install and start

On a fresh Debian 13 amd64 server:

```bash
sudo apt update
sudo apt install -y git
git clone --branch v1.0.0 --depth 1 https://github.com/py2pe/SmartScanner.git
cd SmartScanner
sudo bash install.sh --jobs 1
sudo systemctl enable --now sdr-smartscanner
```

The installer builds pinned engines, runs the regression and DMR benchmark, requests an admin password, lists detected USB devices, and selects an unambiguous private LAN IPv4 or falls back to localhost. No receivers or recording permissions are created automatically. Use `--bind PRIVATE_IP` or `--local` if needed; reserve the LAN address. HTTP Basic does not encrypt credentials; use a trusted LAN or VPN/HTTPS, never expose the port directly to the Internet.

For existing installations, see [Upgrade](docs/ATUALIZACAO.md). The upgrade script supports v0.9.4 beta and v0.9.5 RC1–RC3 using the existing pinned engines; it validates configuration, runs regression and the offline DMR test, preserves data and attempts rollback on startup failure. Back up first. Direct upgrades from v0.9.4 to 1.0.0 have not been tested in a live RF installation. Never run the fresh installer over an existing instance.

## Configure a receiver in one place

1. Open **Adicionar receptor USB** (add USB receiver) and choose a detected device with a unique non-empty serial.
2. Enter bands in MHz, separated by commas, semicolons or newlines. Select protocols in each band.
3. Select **Varredura + gravação** (scan and record) for permitted bands, or **Somente varredura** (scan only). **Gravar em todas as faixas** selects recording on all displayed bands.
4. Confirm that you are authorized to record the chosen bands and protocols and save. There is no separate authorization screen. New bands proposed in the form do not become recording-enabled until confirmation and successful save.
5. Edit with **Editar faixas e gravação**. Bands show recording permission and the active scanning band. A legacy restricted authorization can be retained without broadening it. Scan-only bands never record, even if an old exact-frequency permission remains valid on another receiver. If an edit or removal orphans old permissions, confirm the listed incompatible legacy entries before they are removed.

Add/remove restarts all receiver workers through systemd (controlled exit 75); edits close relevant receiving windows. Recordings already stored are preserved. The old explicit-frequency and automatic-scope lists remain supported for compatibility; the new band policy is independent of their legacy global flags. The legacy disable CLI switches do not disable new band-authorized recording: select scan-only in the band editor.

### Examples (only configure bands you are authorized to receive)

| Receivers | RTL 1 | RTL 2 | RTL 3 | RTL 4 |
|---|---|---|---|---|
| One | 148–174;370–380;390–400;450–470 MHz | — | — | — |
| Two | 148–174;370–380 MHz | 390–400;450–470 MHz | — | — |
| Four | 148–174 MHz | 370–380 MHz | 390–400 MHz | 450–470 MHz |

Each receiver visits independent bands sequentially in approximately 2 MHz steps at 2.4 MS/s. Multichannel means up to four simultaneous carriers in a shared usable RF window (16 decoders globally), not continuous reception of multiple disjoint bands. Only positively identified permitted clear voice is recorded; carrier/control signals are not a guarantee of audio. Actual capacity depends on hardware, CPU, RF activity and hold.

In VirtualBox use xHCI USB passthrough. Run rtl_test only when the scanner is stopped. Reduce RF gain and test transmitter power, and increase spacing if a nearby transmitter overloads the receiver. Zero clipping does not rule out tuner overload.

## Validation and licensing

The RC3 foundation passed a clean installation and upgrade on Debian 13.8 amd64 in VirtualBox with a Blog V4 RTL-SDR. 118 application tests and 3 recovery tests passed. The four-channel DMR synthetic-IQ benchmark produced valid WAVs from four actual DSD-neo processes. The operator approved real FM, DMR and TETRA audio, multiple sequential bands, per-band recording permissions and LAN access. Four simultaneous real RF recordings, P25 Phase 2 RF, extended runtime and multiple physical USB receivers in parallel still need full validation. Multichannel remains marked beta.

See [installation in Portuguese](docs/INSTALACAO.md), [validation](docs/VALIDACAO.md), [licenses](docs/LICENCAS.md) and [architecture](docs/ARQUITETURA.md). The application source is GPL-3.0-or-later; third-party dependencies retain their original terms, including unresolved upstream licensing limitations. The installer fetches pinned upstream sources directly; no third-party binaries, recordings or credentials are distributed. Receive and record only communications you are authorized to monitor. No decryption keys or encryption bypass are provided.
