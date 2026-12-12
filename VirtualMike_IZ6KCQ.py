# -*- coding: utf-8 -*-
"""
HAM RADIO VIRTUAL MIKE by IZ6KCQ
Processore audio DSP in tempo reale + controllo CAT per radioamatori.

Dipendenze:  pip install numpy scipy sounddevice pyserial pywin32 keyboard
Compilazione: pyinstaller --noconsole --onefile VirtualMike_IZ6KCQ.py
"""
import os
import sys
import json
import math
import time
import queue
import threading
import subprocess
import base64
import shutil
import webbrowser
import ctypes
import random
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
from collections import deque

try:
    import numpy as np
    from scipy.signal import butter, lfilter, resample_poly
    from scipy.io import wavfile
except Exception as _e:  # numpy/scipy sono indispensabili
    _r = tk.Tk()
    _r.withdraw()
    messagebox.showerror("IZ6KCQ Virtual Mike", "numpy / scipy mancanti:\n%s" % _e)
    sys.exit(1)

try:
    import sounddevice as sd
except Exception as _e:
    sd = None
    SD_ERROR = str(_e)
else:
    SD_ERROR = ""

try:
    import serial
    import serial.tools.list_ports
except Exception:
    serial = None

try:
    import pythoncom
    import win32com.client
except Exception as _e:
    pythoncom = None
    win32com = None
    PYWIN_ERROR = "pywin32: %s" % _e

try:
    import keyboard
except Exception:
    keyboard = None

try:
    import winreg
except Exception:
    winreg = None

# ----------------------------------------------------------------- costanti
APP_NAME = "HAM RADIO VIRTUAL MIKE by IZ6KCQ"
BASE_DIR = os.path.dirname(sys.executable if getattr(sys, "frozen", False)
                           else os.path.abspath(__file__))
APP_VERSION = "1.1"
KOFI_URL = "https://ko-fi.com/iz6kcq"


def _data_dir():
    """Cartella scrivibile per impostazioni, log e messaggi registrati.
    Installato in Program Files non si puo' scrivere accanto al programma: si usa %APPDATA%.
    Versione portatile: se accanto al programma c'e' il file 'portable.txt' resta tutto li'."""
    if os.path.exists(os.path.join(BASE_DIR, "portable.txt")):
        return BASE_DIR
    base = os.environ.get("APPDATA") if sys.platform.startswith("win") else None
    if base:
        d = os.path.join(base, "VirtualMike_IZ6KCQ")
        try:
            os.makedirs(d, exist_ok=True)
            return d
        except Exception:
            pass
    return BASE_DIR


DATA_DIR = _data_dir()
CONFIG_PATH = os.path.join(DATA_DIR, "iz6kcq_config.json")
LOG_PATH = os.path.join(DATA_DIR, "iz6kcq_error.log")
MSG_DIR = os.path.join(DATA_DIR, "messaggi")
if DATA_DIR != BASE_DIR:       # primo avvio dopo l'installazione: recupera le impostazioni della vecchia versione .exe
    try:
        _home = os.path.expanduser("~")
        _cands = [BASE_DIR, "C:\\VirtualMike", os.path.join(_home, "Desktop", "VirtualMike"),
                  os.path.join(_home, "Desktop"), os.path.join(_home, "Downloads"),
                  os.path.join(_home, "Documents", "VirtualMike")]
        for _d in _cands:          # la prima cartella con una vecchia configurazione vince
            _old = os.path.join(_d, "iz6kcq_config.json")
            if not os.path.exists(CONFIG_PATH) and os.path.exists(_old):
                shutil.copy2(_old, CONFIG_PATH)
                _oldm = os.path.join(_d, "messaggi")
                if not os.path.exists(MSG_DIR) and os.path.isdir(_oldm):
                    shutil.copytree(_oldm, MSG_DIR)
                break
    except Exception:
        pass


def log_error(text):
    """Scrive gli errori hardware in un file di log accanto al programma."""
    try:
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write("%s  %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), text))
    except Exception:
        pass

def is_admin():
    """True se il programma gira con privilegi di amministratore (su altri sistemi True: nessun avviso)."""
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return True


def omnirig_running():
    """True se OmniRig.exe e' gia' in esecuzione."""
    try:
        r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq OmniRig.exe", "/NH"],
                           stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                           text=True, timeout=6, creationflags=0x08000000)
        return "omnirig.exe" in r.stdout.lower()
    except Exception as e:
        log_error("tasklist: %s" % e)
        return False


def find_omnirig_exe():
    """Cerca OmniRig.exe nel registro di Windows e nelle cartelle standard."""
    if winreg is not None:
        roots = ((winreg.HKEY_CLASSES_ROOT, ""),
                 (winreg.HKEY_CURRENT_USER, "SOFTWARE\\Classes\\"),
                 (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\Classes\\"),
                 (winreg.HKEY_LOCAL_MACHINE, "SOFTWARE\\WOW6432Node\\Classes\\"))
        for hive, prefix in roots:
            try:
                with winreg.OpenKey(hive, prefix + "OmniRig.OmniRigX\\CLSID") as k:
                    clsid = winreg.QueryValue(k, "")
                with winreg.OpenKey(hive, prefix + "CLSID\\%s\\LocalServer32" % clsid) as k:
                    path = winreg.QueryValue(k, "").strip().strip('"')
                pos = path.lower().find(".exe")
                if pos > 0:
                    path = path[:pos + 4]
                if os.path.isfile(path):
                    return path
            except OSError:
                continue
    for env in ("ProgramFiles(x86)", "ProgramFiles", "ProgramW6432", "LOCALAPPDATA"):
        base = os.environ.get(env)
        if base:
            for sub in (("Afreet", "OmniRig"), ("Programs", "Afreet", "OmniRig"), ("OmniRig",)):
                p = os.path.join(base, *sub, "OmniRig.exe")
                if os.path.isfile(p):
                    return p
    return None


def start_minimized(exe):
    kw = {}
    if hasattr(subprocess, "STARTUPINFO"):
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        si.wShowWindow = 7  # SW_SHOWMINNOACTIVE
        kw["startupinfo"] = si
    subprocess.Popen([exe], cwd=os.path.dirname(exe), stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kw)


ICON_B64 = "iVBORw0KGgoAAAANSUhEUgAAAEAAAABACAYAAACqaXHeAAAGfklEQVR42u1bf0xVVRz3T/9oBv4ARISwIostWeLAKIWRtFnpZJI0BiWJxE9xgWAhOFz6opZlk1ioazQZoaJSFvJKEAOnDGiYE0dFYraWs1HNmfLj2/1847JzLw94j3e477313vbd7v3e78/PPed7zj3vnBkz3D/rfrerHgxXKFehCoXMCjU6GZlHYkOM4bKSnqlQjkK9CpGLUe9I7DOnmnykQj2i0WvlgXSywI/KNs8nU6K3UxFiQmyIUQcEcoi0NflMhQZUIzC8Lnw2LZh7n0sQYkXMAgjIJdOW5Fnxx7IHKC7CdRLXE2JHDgIQmdY0e37zl/YG0JJFs6QHFRHiT8Xp0VT17kvUWp3BhGvw8Ey2P+SAXISWEDlRwetR37zs5NevCuZk6WopDV7eTYMdeTR4MYNpqDOP6MoefgYZyMoGQWgJPRYL40jFZCGZzT7AexZVvr2BkxvqzKd/6mPoi1xvunlIW6xuVQZR24cRLANZ6EBXZncQ/OVYAqBXLXiynAYtnE0Xj2QSdZvo7tdrRgOoy/EcAwDuwcc1ZKEDXdiQFY9QGHstTXL4ocxqf3L/y0rTfovu1EVokp0MABB0oAsbMkcHwWe4CECuOs7LcpaVsJybcu+nkdS9d4GGarM8qavUV8PDPfgiD7qwAVuy4hLmCbkiABUymz/67u/ni+jGVyl0Zvs8ain21tDRDA86W+il4eEefL3sX81pbEtWPRC6QYUIAObRPJuS4SQtPozfXNOuxdRX5j9mmmpNF1CpvyaUbcGmjNiQ44htswgAPiZ4Simr7w99V0Dm/Ll2AwD9/tY8abXAlOij2m6cNgB6GrbRwLlEaQBcrV7PNl0GADRZDGWyAGgvj2abLgXAtapoTqil2Is69szX0LFMD7q4y0fDwz34elnoX9j3tCsD4E2dSiIiqQCIPBUAvSz0nRaArYlP0qn9SfTcU0Fju8Dp1dK6gCUA4BO+EYPDADB/nEy/Nb1BiwPmGA4AfMI3YnAYAH3mfGqpTLVcBKcZABB8IwaHALDsUV9+A9Wl8Q4DAL4RA2IxHIBVYYvYecXOdRYBuHwgkoval7lzGAiRatI96PQ2LR/34OtloT8eAPCNGBCL4QCsWfnIhADcOh7DwV96x5f6PvLX0PFsT+r5wE/Dwz34elnoTwYAYjEcgIglCycEwIguoAKAWAwHIDhwHjuv25foMADgGzEgFoeMAt2fb2WyCID5BWkAtJVFWQRgPP+GAaBWYX0T/PVcId1rTpAGQHdVLNu01AUtjUKGzgQRRFFqlIZfX/Eq/XE2m6s6ChsSE+mztPvpxBYtD/fg62Whf7Mxi22KPuATvh06E0Tfu/FNAbVVZ5C/sGKTu/G/PtvwZgBXd7xdkZDsdaXCizzcg6+X/eXgY2wLNlX78AWf8G1L/5+Wj6FDJbH8Jl6LW6ZZDf6zvYR+OBJvdxcY+PYVtiWuDsMXfMK3w78G0RfxJjpqMulhP89R/u6cZ2n4ion6jy6fMgC8MtxtYluqXfiAL/i0Zfib1s/h9/JW8xsp37FWszCKdf3h73fSndqlti+LKzrQhQ1xQRQ+4As+nWY9AG8FHyb6ohQS5MNLWUjkdt0Kq2sAZKEDXdjQF134ElubUyyIoDn2nHqdm2bGhjANCM2H07iQ/XwiiRqKgsYdBep3BLEMZKEjJg+bsA0fU2n6hqwIYZHip/o8fkumLTGjIwOacMGmlby+j+T+vrCd7rZupntN8UyD51NpuKuQn0EGsmqzhw3Ygk3Y1i++ON2SWFRoIHUdy+aAzxzcpPlSQ1LJsUv5j8/22my6rsiAcA0enon9HbqwAVuwCdsusSaIsfmw6UUOXJ2txT0TrJkrjEeQgaw6ywTBlq3jvUMBGP1LWkmk+ZOU0UQwb0cyBckrKOn5EEqJDWXCNXh4BhlVHrqwITMmQwEQ1w4waUEBU5MbjyADWVu+8Z0eAH2N2Lj2CU0XwTV4Mvq40wOgn87qp9FuANwAuAFwA+AGwA2AGwDDAbB7kxS+z/HJWpIebRWJc31cW6sHH1NdC5hok5Td2+TUv8qNIFv/Erdmm5xdGyUff8jLsORVgk+ZGyXt2irrKgCMu1VWxmbp2vcTDEsevqRulpaxXR4LGfiuR0WfToIP/ylsm7Vmu/y0HphwJFl1YMKoIzOOSN6qIzPuQ1OTHJuLdaFjc7H2HJuz/uCkj1OR1IOT7qOz7sPT/5/fv+qJS5x6jRVHAAAAAElFTkSuQmCC"

FS = 48000
BLOCK = 512
BLOCK_CHOICES = ["512 (10.7 ms)", "1024 (21 ms)"]
METER_S_CMD = b"SM0;"
EQ_FREQS = [31, 62, 125, 250, 500, 1000, 2000, 4000, 8000, 16000]
EQ_LABELS = ["31", "62", "125", "250", "500", "1k", "2k", "4k", "8k", "16k"]
LIMIT = 10 ** (-0.98 / 20.0)  # -0.98 dBFS

EQ_PRESETS = {
    "FLAT": [0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
    "DX": [-12, -12, -9, -5, -1, 1, 4, 5, 1, -6],
    "RAGCHEW": [0, 2, 4, 4, 1, 0, 1, 2, 1, 0],
    "FM": [-12, -8, -3, 0, 0, 1, 2, 2, 0, -4],
    "CONTEST": [-12, -12, -10, -6, -2, 2, 5, 6, 2, -8],   # pile-up / contest: voce stretta e incisiva
    "WARM": [-8, -4, 2, 4, 4, 1, 0, -1, -3, -6],          # voce calda, per microfoni o voci sottili
    "BRIGHT": [-12, -10, -6, -2, 0, 2, 4, 6, 5, 0],       # voce chiara, per microfoni o voci cupe
    "AM": [-9, -4, 0, 1, 1, 0, 1, 3, 3, 0],               # AM / SSB largo, qualita' da broadcast
    "NET": [-10, -6, -1, 2, 2, 1, 1, 0, -1, -4],          # QSO e nets: voce naturale e morbida
    "LOWCUT": [-12, -12, -12, -8, -3, 0, 0, 0, 0, 0],     # taglia rimbombi, soffi e ronzii bassi
    "DESS": [-12, -8, -3, 0, 0, 0, 1, 0, -4, -10],        # attenua le "S" sibilanti
    "QRM": [-12, -12, -12, -8, -3, 3, 6, 6, 0, -12],      # segnale debole / QRM: massima intelligibilita'
    "VOCEF": [-12, -10, -6, -2, 0, 1, 3, 4, 2, -2],       # voce femminile o acuta
    "ANTIBOOM": [0, -3, -6, -4, 0, 0, 0, 0, 0, 0],        # anti-rimbombo da prossimita' del microfono
}

BG = "#1b140c"
PANEL = "#241f1c"
AMBER = "#f5a623"
DIM = "#8a6a2f"
RED = "#e0401f"
GREEN = "#5ac85a"
FONT = ("Consolas", 10)
FONT_B = ("Consolas", 10, "bold")

# OmniRig
OMNI_PM_RX = 0x00200000
OMNI_PM_TX = 0x00400000
OMNI_MODES = {0x00800000: "CW", 0x01000000: "CW", 0x02000000: "USB",
              0x04000000: "LSB", 0x08000000: "DATA", 0x10000000: "DATA",
              0x20000000: "AM", 0x40000000: "FM"}
KW_MODES = {"1": "LSB", "2": "USB", "3": "CW", "4": "FM", "5": "AM", "6": "DATA",
            "7": "CW", "8": "DATA", "9": "DATA", "A": "DATA", "B": "FM", "C": "DATA",
            "D": "AM", "E": "C4FM"}
ICOM_MODES = {0: "LSB", 1: "USB", 2: "AM", 3: "CW", 4: "DATA", 5: "FM",
              7: "CW", 8: "DATA"}

HOTKEYS = ["space", "f12", "f11", "f10", "f9", "f8"]
BAUDS = ["4800", "9600", "19200", "38400", "115200"]
PROTOCOLS = ["KENWOOD_YAESU", "ICOM CI-V"]
CAT_MODES = ["OFF", "OMNIRIG", "DIRECT"]

I18N = {
    "IT": {
        "audio": " AUDIO / DSP ", "mic": "Microfono IN", "radio_out": "Uscita RADIO",
        "monitor": "Monitor cuffia", "mon_on": "Monitor ON", "refresh": "AGGIORNA",
        "start": "AVVIA AUDIO", "stop": "FERMA AUDIO", "gate": "Noise Gate (dB)",
        "comp": "Compressore", "level": "Livello TX", "bp": "Filtro 80-3200 Hz", "bp2": "Filtro 80-4500 Hz",
        "eq": " EQUALIZZATORE GRAFICO 10 BANDE (dB) ", "presets": "Preset",
        "cat": " CONTROLLO RADIO CAT ", "cat_mode": "Modo CAT", "port": "Porta COM",
        "baud": "Baud", "proto": "Protocollo", "civ": "Indirizzo CI-V", "rig": "Rig OmniRig",
        "connect": "APPLICA / CONNETTI", "ptt_frame": " PTT ", "ptt_idle": "PTT  (RX)",
        "ptt_tx": "TRASMISSIONE (TX)", "latch": "Modo Latch/Lock", "hotkey": "Tasto PTT",
        "tot": "TOT (s)", "keyer": " VOICE KEYER ", "load": "CARICA WAV",
        "joy_dev": "Joystick / gamepad", "joy_btn": "Pulsante joystick", "joy_none": "Nessuno",
        "joy_learn": "RILEVA", "joy_refresh": "AGGIORNA", "joy_learning": "Premi ora il pulsante del joystick...",
        "joy_set": "Pulsante joystick assegnato", "joy_nolearn": "Seleziona prima il joystick",
        "vox_on": "VOX", "vox_thr": "VOX - Soglia (dB)", "vox_hang": "VOX - Rilascio (ms)",
        "vox_delay": "VOX - Ritardo attacco (ms)",
        "vox_hint": "Il VOX usa il livello del microfono mostrato dal VU.\nConsiglio: usa le cuffie, altrimenti il monitor puo' attivarlo.",
        "play": "PLAY M%d", "stop_play": "STOP M%d", "no_file": "(vuoto)",
        "lang": "Lingua", "tx": "TX", "rx": "RX", "vu": "LIVELLO TX",
        "st_ready": "Pronto.", "st_audio_on": "Audio attivo.", "st_audio_off": "Audio fermo.",
        "err_audio": "Errore audio", "err_nosd": "Libreria sounddevice non disponibile",
        "err_wav": "Errore file WAV", "err_nofile": "Nessun file WAV caricato nello slot M%d",
        "tot_warn": "TOT SCADUTO: radio riportata in RX!", "hk_warn": "Hotkey globale non disponibile: uso tasto solo con finestra attiva.",
        "omni_missing": "OmniRig non installato o non avviato", "omni_ok": "OmniRig connesso",
        "com_busy": "Impossibile aprire la porta COM (occupata o assente)",
        "com_ok": "Porta seriale aperta", "no_reply": "La radio non risponde ai CAT: usa la porta ENHANCED, baud = menu CAT RATE della radio, CAT RTS",
        "cat_off": "CAT disattivato", "no_serial": "Libreria pyserial non disponibile",
        "no_port": "Seleziona una porta COM", "cat_err": "Errore CAT",
        "no_default": "(nessuno)", "bad_civ": "Indirizzo CI-V non valido (esadecimale, es. 94)",
    },
    "EN": {
        "audio": " AUDIO / DSP ", "mic": "Microphone IN", "radio_out": "RADIO output",
        "monitor": "Headphone monitor", "mon_on": "Monitor ON", "refresh": "REFRESH",
        "start": "START AUDIO", "stop": "STOP AUDIO", "gate": "Noise Gate (dB)",
        "comp": "Compressor", "level": "TX Level", "bp": "80-3200 Hz filter", "bp2": "80-4500 Hz filter",
        "eq": " 10-BAND GRAPHIC EQUALIZER (dB) ", "presets": "Presets",
        "cat": " CAT RADIO CONTROL ", "cat_mode": "CAT mode", "port": "COM port",
        "baud": "Baud", "proto": "Protocol", "civ": "CI-V address", "rig": "OmniRig Rig",
        "connect": "APPLY / CONNECT", "ptt_frame": " PTT ", "ptt_idle": "PTT  (RX)",
        "ptt_tx": "TRANSMITTING (TX)", "latch": "Latch/Lock mode", "hotkey": "PTT key",
        "tot": "TOT (s)", "keyer": " VOICE KEYER ", "load": "LOAD WAV",
        "joy_dev": "Joystick / gamepad", "joy_btn": "Joystick button", "joy_none": "None",
        "joy_learn": "DETECT", "joy_refresh": "REFRESH", "joy_learning": "Press the joystick button now...",
        "joy_set": "Joystick button assigned", "joy_nolearn": "Select the joystick first",
        "vox_on": "VOX", "vox_thr": "VOX - Threshold (dB)", "vox_hang": "VOX - Hang time (ms)",
        "vox_delay": "VOX - Attack delay (ms)",
        "vox_hint": "VOX uses the mic level shown on the VU meter.\nTip: use headphones, or the monitor audio may trigger it.",
        "play": "PLAY M%d", "stop_play": "STOP M%d", "no_file": "(empty)",
        "lang": "Language", "tx": "TX", "rx": "RX", "vu": "TX LEVEL",
        "st_ready": "Ready.", "st_audio_on": "Audio running.", "st_audio_off": "Audio stopped.",
        "err_audio": "Audio error", "err_nosd": "sounddevice library not available",
        "err_wav": "WAV file error", "err_nofile": "No WAV file loaded in slot M%d",
        "tot_warn": "TOT EXPIRED: radio forced back to RX!", "hk_warn": "Global hotkey unavailable: key works only with window focused.",
        "omni_missing": "OmniRig not installed or not running", "omni_ok": "OmniRig connected",
        "com_busy": "Cannot open COM port (busy or missing)",
        "com_ok": "Serial port opened", "no_reply": "Radio does not answer CAT: use the ENHANCED port, baud = radio menu CAT RATE, CAT RTS",
        "cat_off": "CAT disabled", "no_serial": "pyserial library not available",
        "no_port": "Select a COM port", "cat_err": "CAT error",
        "no_default": "(none)", "bad_civ": "Invalid CI-V address (hex, e.g. 94)",
    },
}


# ------------------------------------------------------------------ utilita
FX_ORDER = ["voice", "deesser", "tube", "limiter", "slap", "room", "plate"]  # il voice changer e' l'ultimo a destra nell'interfaccia
# (id, etichetta IT, etichetta EN, minimo, massimo, default, passo)
FX_PARAMS = {
    "voice": [
        ("pitch", "Tonalita (semitoni)", "Pitch (semitones)", -12, 12, 0, 0.5),
        ("timbre", "Timbro (scuro/chiaro)", "Timbre (dark/bright)", -100, 100, 0, 1),
        ("robot", "Robot / ring mod (%)", "Robot / ring mod (%)", 0, 100, 0, 1),
        ("rfreq", "Freq. ring mod (Hz)", "Ring mod freq (Hz)", 20, 1000, 60, 5),
        ("vib", "Vibrato (%)", "Vibrato (%)", 0, 100, 0, 1),
        ("vrate", "Vel. vibrato (Hz)", "Vibrato rate (Hz)", 1, 12, 5, 0.5),
        ("whisper", "Sussurro (%)", "Whisper (%)", 0, 100, 0, 1),
        ("mix", "Mix (%)", "Mix (%)", 0, 100, 100, 1),
    ],
    "deesser": [
        ("freq", "Frequenza (Hz)", "Frequency (Hz)", 2000, 9000, 5000, 50),
        ("thr", "Soglia (dB)", "Threshold (dB)", -50, -10, -30, 1),
        ("ratio", "Rapporto", "Ratio", 1, 10, 4, 0.5),
        ("maxred", "Max riduzione (dB)", "Max reduction (dB)", 0, 20, 10, 1),
    ],
    "tube": [
        ("drive", "Drive (dB)", "Drive (dB)", 0, 30, 12, 1),
        ("bias", "Asimmetria / bias (%)", "Asymmetry / bias (%)", 0, 60, 25, 1),
        ("warm", "Calore bassi (dB)", "Low warmth (dB)", 0, 9, 3, 0.5),
        ("tone", "Tono / taglio alti (Hz)", "Tone / high cut (Hz)", 2500, 12000, 8000, 100),
        ("out", "Livello uscita (dB)", "Output level (dB)", -12, 6, -4, 0.5),
        ("mix", "Mix (%)", "Mix (%)", 0, 100, 100, 1),
    ],
    "limiter": [
        ("drive", "Drive (dB)", "Drive (dB)", 0, 18, 0, 1),
        ("thr", "Soglia (dB)", "Threshold (dB)", -20, 0, -3, 1),
        ("release", "Rilascio (ms)", "Release (ms)", 10, 500, 100, 5),
    ],
    "slap": [
        ("time", "Tempo (ms)", "Time (ms)", 40, 400, 110, 5),
        ("fb", "Feedback (%)", "Feedback (%)", 0, 70, 15, 1),
        ("tone", "Tono (Hz)", "Tone (Hz)", 1000, 8000, 4000, 100),
        ("mix", "Mix (%)", "Mix (%)", 0, 100, 30, 1),
    ],
    "room": [
        ("predelay", "Pre-delay (ms)", "Pre-delay (ms)", 0, 100, 15, 1),
        ("decay", "Decay (s)", "Decay (s)", 0.2, 3.0, 0.8, 0.1),
        ("damp", "Smorzamento (%)", "Damping (%)", 0, 100, 40, 1),
        ("lowcut", "Taglio bassi (Hz)", "Low cut (Hz)", 20, 800, 150, 10),
        ("mix", "Mix (%)", "Mix (%)", 0, 100, 20, 1),
    ],
    "plate": [
        ("predelay", "Pre-delay (ms)", "Pre-delay (ms)", 0, 100, 0, 1),
        ("decay", "Decay (s)", "Decay (s)", 0.5, 6.0, 2.0, 0.1),
        ("damp", "Smorzamento (%)", "Damping (%)", 0, 100, 20, 1),
        ("diff", "Diffusione (%)", "Diffusion (%)", 0, 100, 70, 1),
        ("lowcut", "Taglio bassi (Hz)", "Low cut (Hz)", 20, 800, 100, 10),
        ("mix", "Mix (%)", "Mix (%)", 0, 100, 25, 1),
    ],
}
for _n in FX_ORDER:
    for _p in FX_PARAMS[_n]:
        I18N["IT"]["fx_%s_%s" % (_n, _p[0])] = _p[1]
        I18N["EN"]["fx_%s_%s" % (_n, _p[0])] = _p[2]
# preset del voice changer: (id, nome IT, nome EN, {parametro: valore})
VOICE_PRESETS = [
    ("custom", "Personalizzato", "Custom", None),
    ("m2f", "Uomo -> Donna", "Male -> Female",
     {"pitch": 4, "timbre": 40, "robot": 0, "vib": 0, "whisper": 0, "mix": 100}),
    ("f2m", "Donna -> Uomo", "Female -> Male",
     {"pitch": -4, "timbre": -40, "robot": 0, "vib": 0, "whisper": 0, "mix": 100}),
    ("child", "Bambino", "Child",
     {"pitch": 7, "timbre": 60, "robot": 0, "vib": 0, "whisper": 0, "mix": 100}),
    ("giant", "Gigante", "Giant",
     {"pitch": -9, "timbre": -60, "robot": 0, "vib": 0, "whisper": 0, "mix": 100}),
    ("monster", "Mostro", "Monster",
     {"pitch": -7, "timbre": -40, "robot": 30, "rfreq": 40, "vib": 15, "vrate": 6,
      "whisper": 0, "mix": 100}),
    ("robot", "Robot", "Robot",
     {"pitch": 0, "timbre": 0, "robot": 90, "rfreq": 60, "vib": 0, "whisper": 0, "mix": 100}),
    ("alien", "Alieno", "Alien",
     {"pitch": 5, "timbre": 30, "robot": 35, "rfreq": 400, "vib": 40, "vrate": 6,
      "whisper": 0, "mix": 100}),
    ("whisper", "Sussurro", "Whisper",
     {"pitch": 0, "timbre": 0, "robot": 0, "vib": 0, "whisper": 100, "mix": 100}),
    ("harmony", "Armonizzatore (+7)", "Harmonizer (+7)",
     {"pitch": 7, "timbre": 0, "robot": 0, "vib": 0, "whisper": 0, "mix": 50}),
]

I18N["IT"].update({
    "eq_tab": "EQUALIZZATORE", "fx_voice": "Voice changer", "voice_preset": "Preset voce", "fx_tab": "EFFETTI", "fx_on": "Attivo", "fx_reset": "RIPRISTINA", "fx_reset_done": "Valori di default ripristinati",
    "fx_deesser": "De-esser", "fx_limiter": "Limiter", "fx_slap": "Slapback delay", "fx_tube": "Tube preamp",
    "fx_room": "Room reverb", "fx_plate": "Plate reverb",
    "rec": "REC", "rec_stop": "STOP REC", "rec_short": "Registrazione troppo breve",
    "rec_saved": "Messaggio salvato", "rec_err": "Errore salvataggio WAV",
    "user_n": "USER %d", "save": "SALVA", "user_hdr": "PRESET UTENTE", "save_n": "SALVA IN %d",
    "user_n_empty": "USER %d (vuoto)", "user_hint": "1) regola i fader\n2) premi SALVA IN", "user_saved": "EQ utente salvato",
    "user_empty": "Slot EQ utente vuoto: premi SALVA per memorizzare",
    "omni_auto": "Avvia OmniRig all'apertura", "omni_admin": "ATTENZIONE: con OmniRig il programma deve essere eseguito come amministratore (clic destro > Esegui come amministratore), e OmniRig con lo stesso livello. Altrimenti OmniRig non parte e il PTT puo' non rispondere.", "omni_notfound": "OmniRig.exe non trovato: avvialo a mano o reinstallalo", "omni_launch_err": "Avvio OmniRig non riuscito", "omni_start": "Avvio di OmniRig...", "buffer": "Buffer audio (campioni)",
})
I18N["EN"].update({
    "eq_tab": "EQUALIZER", "fx_voice": "Voice changer", "voice_preset": "Voice preset", "fx_tab": "EFFECTS", "fx_on": "Enabled", "fx_reset": "RESET", "fx_reset_done": "Default values restored",
    "fx_deesser": "De-esser", "fx_limiter": "Limiter", "fx_slap": "Slapback delay", "fx_tube": "Tube preamp",
    "fx_room": "Room reverb", "fx_plate": "Plate reverb",
    "rec": "REC", "rec_stop": "STOP REC", "rec_short": "Recording too short",
    "rec_saved": "Message saved", "rec_err": "WAV save error",
    "user_n": "USER %d", "save": "SAVE", "user_hdr": "USER PRESETS", "save_n": "SAVE TO %d",
    "user_n_empty": "USER %d (empty)", "user_hint": "1) set the faders\n2) press SAVE TO", "user_saved": "User EQ saved",
    "user_empty": "User EQ slot empty: press SAVE to store",
    "omni_auto": "Start OmniRig at launch", "omni_admin": "WARNING: with OmniRig the program must run as administrator (right-click > Run as administrator), and OmniRig at the same level. Otherwise OmniRig will not start and the PTT may not respond.", "omni_notfound": "OmniRig.exe not found: start it by hand or reinstall it", "omni_launch_err": "Could not start OmniRig", "omni_start": "Starting OmniRig...", "buffer": "Audio buffer (samples)",
})


I18N["IT"].update({
    "mod_display": "DISPLAY / MONITOR", "mod_fx": "EQUALIZZATORE / EFFETTI", "mod_tx": "TRASMISSIONE",
    "settings": "Impostazioni", "set_audio": "Audio...", "set_cat": "Radio / CAT...",
    "set_ptt": "PTT...", "set_general": "Generali...", "set_wizard": "Setup wizard...",
    "manual": "Manuale", "manual_all": "Apri il manuale",
    "rig_offline": "RIG NON CONNESSO", "rig_connecting": "CONNESSIONE", "rig_busy": "Rilascia PTT, registrazione e keyer prima di cambiare rig", "rig_switched": "Impostazioni caricate",
    "rig_new": "Nuovo profilo creato dalle impostazioni attuali", "set_hid": "Diagnostica HID...",
    "tab_audio": "Audio", "tab_cat": "Radio / CAT", "tab_ptt": "PTT", "tab_gen": "Generali",
    "k_gate": "GATE", "k_comp": "COMP", "k_mic": "MIC IN", "k_tx": "TX LEVEL",
    "auto_audio": "Avvia l'audio all'apertura del programma", "save_now": "SALVA IMPOSTAZIONI",
    "close": "CHIUDI", "set_saved": "Impostazioni salvate", "dev_hint": "Le modifiche ai dispositivi riavviano l'audio.",
    "level": "Livello TX (dB)", "mic_level": "Mic input (dB)",
    "alc_cmd": "Comando ALC", "alc_full": "ALC fondo scala",
    "info_ver": "Versione %s by IZ6KCQ" % APP_VERSION, "info_date": "Data: Dicembre 2026",
    "kofi": "Supporta il progetto (Ko-fi)", "kofi_txt": "Ti piace il programma? Offrimi un caffè su Ko-fi:\nè una donazione volontaria, il software resta gratuito.",
    "info_mail": "E-mail: iz6kcq@gmail.com", "info_about": "Informazioni sul programma...",
})
I18N["EN"].update({
    "mod_display": "DISPLAY / MONITOR", "mod_fx": "EQUALIZER / EFFECTS", "mod_tx": "TRANSMIT",
    "settings": "Settings", "set_audio": "Audio...", "set_cat": "Radio / CAT...",
    "set_ptt": "PTT...", "set_general": "General...", "set_wizard": "Setup wizard...",
    "manual": "Manual", "manual_all": "Open the manual",
    "rig_offline": "RIG NOT CONNECTED", "rig_connecting": "CONNECTING", "rig_busy": "Release PTT, recording and keyer before switching rig", "rig_switched": "Settings loaded",
    "rig_new": "New profile created from the current settings", "set_hid": "HID diagnostics...",
    "tab_audio": "Audio", "tab_cat": "Radio / CAT", "tab_ptt": "PTT", "tab_gen": "General",
    "k_gate": "GATE", "k_comp": "COMP", "k_mic": "MIC IN", "k_tx": "TX LEVEL",
    "auto_audio": "Start audio when the program opens", "save_now": "SAVE SETTINGS",
    "close": "CLOSE", "set_saved": "Settings saved", "dev_hint": "Changing devices restarts the audio.",
    "level": "TX Level (dB)", "mic_level": "Mic input (dB)",
    "alc_cmd": "ALC command", "alc_full": "ALC full scale",
    "info_ver": "Version %s by IZ6KCQ" % APP_VERSION, "info_date": "Date: December 2026",
    "kofi": "Support the project (Ko-fi)", "kofi_txt": "Do you like the program? Buy me a coffee on Ko-fi:\na voluntary donation, the software stays free.",
    "info_mail": "E-mail: iz6kcq@gmail.com", "info_about": "About the program...",
})


BEEP_TYPES = ["LAFAYETTE", "SELCALL", "QUINDAR", "DUE", "SEMPLICE", "CUSTOM"]
BEEP_EFFECTS = ["none", "glide_down", "glide_up", "vibrato", "double", "tremolo"]

I18N["IT"].update({
    "fx_roger": "Roger beep", "roger_on": "Attivo (al rilascio del PTT)",
    "beep_type": "Tipo di beep", "beep_effect": "Effetto (personalizzato)",
    "beep_test": "PROVA IN CUFFIA", "beep_freq": "Frequenza (Hz)", "beep_dur": "Durata (ms)",
    "beep_amt": "Intensita effetto (%)", "beep_pause": "Pausa prima (ms)", "beep_level": "Livello (dB)",
    "beep_t_LAFAYETTE": "Old CB", "beep_t_SELCALL": "Chiamata selettiva polizia", "beep_t_QUINDAR": "Quindar (2475 Hz)",
    "beep_t_DUE": "Due note", "beep_t_SEMPLICE": "Semplice (1000 Hz)", "beep_t_CUSTOM": "Personalizzato",
    "beep_e_none": "Nessuno", "beep_e_glide_down": "Glide in discesa", "beep_e_glide_up": "Glide in salita",
    "beep_e_vibrato": "Vibrato", "beep_e_double": "Doppio beep", "beep_e_tremolo": "Tremolo",
    "beep_no_mon": "Per la prova scegli un Monitor cuffia e avvia l'audio",
    "roger_hint": "Il beep parte quando rilasci il PTT (pulsante o tasto) e non con il voice keyer. Se premi di nuovo il PTT durante il beep, si riprende a trasmettere.",
})
I18N["EN"].update({
    "fx_roger": "Roger beep", "roger_on": "Enabled (on PTT release)",
    "beep_type": "Beep type", "beep_effect": "Effect (custom)",
    "beep_test": "TEST IN HEADPHONES", "beep_freq": "Frequency (Hz)", "beep_dur": "Duration (ms)",
    "beep_amt": "Effect amount (%)", "beep_pause": "Pause before (ms)", "beep_level": "Level (dB)",
    "beep_t_LAFAYETTE": "Old CB", "beep_t_SELCALL": "Police selective call", "beep_t_QUINDAR": "Quindar (2475 Hz)",
    "beep_t_DUE": "Two notes", "beep_t_SEMPLICE": "Simple (1000 Hz)", "beep_t_CUSTOM": "Custom",
    "beep_e_none": "None", "beep_e_glide_down": "Glide down", "beep_e_glide_up": "Glide up",
    "beep_e_vibrato": "Vibrato", "beep_e_double": "Double beep", "beep_e_tremolo": "Tremolo",
    "beep_no_mon": "For the test choose a headphone Monitor and start the audio",
    "roger_hint": "The beep plays when you release PTT (button or key), not with the voice keyer. Pressing PTT again during the beep resumes transmitting.",
})


def _beep_env(n, ramp):
    """Inviluppo con attacco e rilascio a coseno rialzato (evita i click)."""
    e = np.ones(n)
    r = min(ramp, n // 2)
    if r > 0:
        w = 0.5 - 0.5 * np.cos(np.linspace(0.0, math.pi, r))
        e[:r] = w
        e[n - r:] = w[::-1]
    return e


def _beep_tone(freq, am=None):
    """Tono a fase continua da un array di frequenze (Hz) campione per campione."""
    s = np.sin(2.0 * math.pi * np.cumsum(freq) / FS)
    if am is not None:
        s = s * am
    return s * _beep_env(len(s), int(0.005 * FS))


def make_beep(kind, freq, dur_ms, effect, amount, pause_ms, level_db):
    """Genera il roger beep: pausa iniziale + nota + coda di silenzio.
    L'ampiezza di picco e' level_db rispetto al fondo scala."""
    a = min(max(float(amount), 0.0), 100.0) / 100.0
    n_tone = max(int(float(dur_ms) * FS / 1000.0), int(0.02 * FS))
    if kind == "LAFAYETTE":
        # nota a 1000 Hz che nell'ultimo terzo scende e "stona", come nel beep dei baracchini CB
        n = int(0.24 * FS)
        t = np.arange(n) / float(n)
        x = np.clip((t - 0.62) / 0.38, 0.0, 1.0)
        body = _beep_tone(1000.0 * (1.0 - 0.24 * x ** 1.4))
    elif kind == "SELCALL":
        # chiamata selettiva a 5 toni brevi (stile ZVEI) usata nelle radio di servizio
        parts = []
        for f in (1060.0, 1160.0, 1270.0, 1400.0, 1530.0):
            parts.append(_beep_tone(np.full(int(0.07 * FS), f)))
        body = np.concatenate(parts)
    elif kind == "QUINDAR":
        body = _beep_tone(np.full(int(0.25 * FS), 2475.0))
    elif kind == "DUE":
        n1 = int(0.09 * FS)
        body = np.concatenate([_beep_tone(np.full(n1, 1000.0)), np.zeros(int(0.02 * FS)),
                               _beep_tone(np.full(n1, 1500.0))])
    elif kind == "SEMPLICE":
        body = _beep_tone(np.full(int(0.12 * FS), 1000.0))
    else:  # CUSTOM
        f = float(freq)
        n = n_tone
        t = np.arange(n) / FS
        frac = np.arange(n) / float(n)
        if effect == "double":
            gap = int(n * 0.15)
            half = max((n - gap) // 2, 8)
            body = np.concatenate([_beep_tone(np.full(half, f)), np.zeros(gap),
                                   _beep_tone(np.full(half, f * (1.0 + 0.5 * a)))])
        else:
            fr = np.full(n, f)
            am = None
            if effect == "glide_down":
                fr = f * (1.0 - 0.5 * a * frac)
            elif effect == "glide_up":
                fr = np.minimum(f * (1.0 + a * frac), 3500.0)
            elif effect == "vibrato":
                fr = f * (1.0 + 0.08 * a * np.sin(2.0 * math.pi * 6.0 * t))
            elif effect == "tremolo":
                am = 1.0 - 0.5 * a * (1.0 - np.cos(2.0 * math.pi * 15.0 * t))
            body = _beep_tone(fr, am)
    amp = 10.0 ** (float(level_db) / 20.0)
    pre = np.zeros(int(max(float(pause_ms), 0.0) * FS / 1000.0))
    tail = np.zeros(int(0.12 * FS))
    return np.concatenate([pre, body * amp, tail])


def peaking(f0, gain_db, q=1.41, fs=FS):
    """Coefficienti biquad peaking (RBJ cookbook)."""
    a_lin = 10 ** (gain_db / 40.0)
    w0 = 2 * math.pi * f0 / fs
    alpha = math.sin(w0) / (2 * q)
    cw = math.cos(w0)
    b = np.array([1 + alpha * a_lin, -2 * cw, 1 - alpha * a_lin])
    a = np.array([1 + alpha / a_lin, -2 * cw, 1 - alpha / a_lin])
    return b / a[0], a / a[0]


def load_wav_48k(path):
    """Carica un WAV, lo porta a mono float32 e lo ricampiona a 48 kHz."""
    sr, d = wavfile.read(path)
    if d.dtype == np.int16:
        d = d.astype(np.float64) / 32768.0
    elif d.dtype == np.int32:
        d = d.astype(np.float64) / 2147483648.0
    elif d.dtype == np.uint8:
        d = (d.astype(np.float64) - 128.0) / 128.0
    else:
        d = d.astype(np.float64)
    if d.ndim > 1:
        d = d.mean(axis=1)
    if sr != FS:
        g = math.gcd(FS, int(sr))
        d = resample_poly(d, FS // g, int(sr) // g)
    peak = float(np.max(np.abs(d))) if len(d) else 0.0
    if peak > 0:
        d = d * (0.9 / peak)
    return d.astype(np.float64)


def list_audio_devices():
    ins, outs = [], []
    if sd is None:
        return ins, outs
    try:
        devs = sd.query_devices()
        apis = sd.query_hostapis()
    except Exception:
        return ins, outs
    for i, d in enumerate(devs):
        label = "%d: %s [%s]" % (i, d["name"], apis[d["hostapi"]]["name"])
        if d["max_input_channels"] > 0:
            ins.append(label)
        if d["max_output_channels"] > 0:
            outs.append(label)
    return ins, outs


def rescan_audio_devices():
    """PortAudio legge l'elenco delle periferiche una volta sola all'avvio: lo reinizializza cosi'
    compaiono anche quelle collegate dopo (da fare con tutti gli stream fermi)."""
    if sd is None:
        return
    try:
        sd._terminate()
        sd._initialize()
    except Exception as e:
        log_error("Rescan audio: %s" % e)


def match_device(label, values):
    """Ritrova una periferica salvata anche se il suo numero e' cambiato (confronta nome e API)."""
    if not label:
        return None
    if label in values:
        return label
    key = label.split(":", 1)[-1].strip()
    for v in values:
        if v.split(":", 1)[-1].strip() == key:
            return v
    return None


def dev_index(label):
    try:
        return int(label.split(":", 1)[0])
    except Exception:
        return None


def fmt_freq(hz):
    if not hz:
        return "--.---.---"
    return ("{:,}".format(int(hz))).replace(",", ".").rjust(10, "0")


class Fifo:
    """Buffer FIFO thread-safe a campioni, con limite di latenza."""

    def __init__(self, max_samples=BLOCK * 8):
        self.chunks = deque()
        self.n = 0
        self.max = max_samples
        self.lock = threading.Lock()

    def clear(self):
        with self.lock:
            self.chunks.clear()
            self.n = 0

    def write(self, arr):
        with self.lock:
            self.chunks.append(arr)
            self.n += len(arr)
            while self.n > self.max and self.chunks:
                self.n -= len(self.chunks.popleft())

    def read(self, count):
        out = np.zeros(count, dtype=np.float32)
        pos = 0
        with self.lock:
            while pos < count and self.chunks:
                c = self.chunks[0]
                take = min(len(c), count - pos)
                out[pos:pos + take] = c[:take]
                pos += take
                if take == len(c):
                    self.chunks.popleft()
                else:
                    self.chunks[0] = c[take:]
                self.n -= take
        return out


# --------------------------------------------------------------- motore DSP
class DelayLine:
    """Linea di ritardo semplice (senza feedback) su buffer circolare."""

    def __init__(self, n=FS // 2):
        self.n = n
        self.buf = np.zeros(n)
        self.pos = 0

    def reset(self):
        self.buf[:] = 0.0

    def process(self, x, d):
        n_s = len(x)
        d = int(min(max(d, 0), self.n - n_s - 1))
        idx = (self.pos + np.arange(n_s)) % self.n
        self.buf[idx] = x
        out = self.buf[(idx - d) % self.n]
        self.pos = (self.pos + n_s) % self.n
        return out


def shelf(f0, gain_db, high, fs=FS, s_=1.0):
    """Coefficienti biquad shelving (RBJ cookbook): high=True passa-alto, False passa-basso."""
    a_ = 10 ** (gain_db / 40.0)
    w0 = 2 * math.pi * f0 / fs
    cw, sw = math.cos(w0), math.sin(w0)
    alpha = sw / 2.0 * math.sqrt((a_ + 1.0 / a_) * (1.0 / s_ - 1.0) + 2.0)
    t = 2.0 * math.sqrt(a_) * alpha
    if high:
        b = [a_ * ((a_ + 1) + (a_ - 1) * cw + t), -2 * a_ * ((a_ - 1) + (a_ + 1) * cw),
             a_ * ((a_ + 1) + (a_ - 1) * cw - t)]
        a = [(a_ + 1) - (a_ - 1) * cw + t, 2 * ((a_ - 1) - (a_ + 1) * cw),
             (a_ + 1) - (a_ - 1) * cw - t]
    else:
        b = [a_ * ((a_ + 1) - (a_ - 1) * cw + t), 2 * a_ * ((a_ - 1) - (a_ + 1) * cw),
             a_ * ((a_ + 1) - (a_ - 1) * cw - t)]
        a = [(a_ + 1) + (a_ - 1) * cw + t, -2 * ((a_ - 1) + (a_ + 1) * cw),
             (a_ + 1) + (a_ - 1) * cw - t]
    b = np.array(b)
    a = np.array(a)
    return b / a[0], a / a[0]


def _interp_read(buf, pos):
    """Lettura con interpolazione lineare da buf alle posizioni frazionarie pos."""
    i0 = np.floor(pos).astype(np.int64)
    fr = pos - i0
    return buf[i0] * (1.0 - fr) + buf[i0 + 1] * fr


class VoiceChanger:
    """Voice changer in tempo reale.

    Catena: pitch shifter (due testine di lettura sfalsate con dissolvenza, latenza ~15 ms)
    -> timbro (shelving basso/alto) -> ring modulator -> vibrato -> sussurro -> mix dry/wet.
    """
    W = int(0.032 * FS)          # finestra del pitch shifter (campioni)
    HN = W + 8                   # storia conservata
    VMAX = int(0.012 * FS)       # escursione massima del vibrato

    def __init__(self):
        self.reset()
        rng = np.random.RandomState(1234)
        self.noise_seed = rng
        self.nb, self.na = butter(2, [700.0 / (FS / 2.0), 5500.0 / (FS / 2.0)], btype="bandpass")
        n = rng.randn(FS)
        nf = lfilter(self.nb, self.na, n)
        self.noise_norm = 1.0 / (float(np.std(nf)) + 1e-9)
        self.env_a = math.exp(-2 * math.pi * 40.0 / FS)

    def reset(self):
        self.hist = np.zeros(self.HN)
        self.phi = 0.0
        self.tzi_lo = np.zeros(2)
        self.tzi_hi = np.zeros(2)
        self._tcoef = (None, None, None)
        self.rphase = 0.0
        self.vhist = np.zeros(2 * self.VMAX + 64)
        self.vphase = 0.0
        self.nzi = np.zeros(max(2 * 2, 4))
        self.nzi = None
        self.env = 0.0
        self.delay_dry = None

    def _pitch(self, x, semis):
        n = len(x)
        r = 2.0 ** (semis / 12.0)
        buf = np.concatenate((self.hist, x))
        i = np.arange(n)
        step = (1.0 - r) / self.W
        ph1 = (self.phi + i * step) % 1.0
        ph2 = (ph1 + 0.5) % 1.0
        base = self.HN + i
        y = np.zeros(n)
        for ph in (ph1, ph2):
            d = ph * self.W + 1.0
            y += _interp_read(buf, base - d) * np.sin(math.pi * ph) ** 2
        self.phi = (self.phi + n * step) % 1.0
        self.hist = buf[-self.HN:]
        return y

    def _timbre(self, x, t):
        key = round(t)
        if key != self._tcoef[0]:
            g = key * 0.09  # +-9 dB
            self._tcoef = (key, shelf(450.0, -g, False), shelf(2600.0, g, True))
        _k, (bl, al), (bh, ah) = self._tcoef
        x, self.tzi_lo = lfilter(bl, al, x, zi=self.tzi_lo)
        x, self.tzi_hi = lfilter(bh, ah, x, zi=self.tzi_hi)
        return x

    def _vibrato(self, x, depth, rate):
        n = len(x)
        amp = depth / 100.0 * 0.004 * FS      # fino a 4 ms di escursione
        buf = np.concatenate((self.vhist, x))
        i = np.arange(n)
        ph = self.vphase + 2 * math.pi * rate * i / FS
        d = amp + 2.0 + amp * np.sin(ph)
        y = _interp_read(buf, len(self.vhist) + i - d)
        self.vphase = (self.vphase + 2 * math.pi * rate * n / FS) % (2 * math.pi)
        self.vhist = buf[-len(self.vhist):]
        return y

    def process(self, x, p):
        dry = x
        y = x
        if abs(p["pitch"]) >= 0.05:
            y = self._pitch(y, p["pitch"])
        else:
            self.hist = np.concatenate((self.hist, y))[-self.HN:]
        if abs(p["timbre"]) >= 1:
            y = self._timbre(y, p["timbre"])
        m = p["robot"] / 100.0
        if m > 0.01:
            n = len(y)
            w = 2 * math.pi * p["rfreq"] / FS
            car = np.sin(self.rphase + w * np.arange(n))
            self.rphase = (self.rphase + w * n) % (2 * math.pi)
            y = y * (1.0 - m) + y * car * m * 1.4
        if p["vib"] > 0.5:
            y = self._vibrato(y, p["vib"], p["vrate"])
        else:
            self.vhist = np.concatenate((self.vhist, y))[-len(self.vhist):]
        wh = p["whisper"] / 100.0
        if wh > 0.01:
            n = len(y)
            env, _ = lfilter([1.0 - self.env_a], [1.0, -self.env_a], np.abs(y),
                             zi=[self.env * self.env_a])
            self.env = float(env[-1])
            nz = self.noise_seed.randn(n)
            if self.nzi is None:
                self.nzi = np.zeros(max(len(self.na), len(self.nb)) - 1)
            nz, self.nzi = lfilter(self.nb, self.na, nz, zi=self.nzi)
            y = y * (1.0 - wh) + nz * self.noise_norm * env * 1.1 * wh
        mix = p["mix"] / 100.0
        if mix >= 0.999:
            return y
        return dry * (1.0 - mix) + y * mix


class DeEsser:
    """De-esser a banda singola: attenua solo la banda delle sibilanti."""

    def __init__(self):
        self.zi = np.zeros(2)
        self.g = 1.0
        self._f = None
        self.b = np.array([1.0, 0.0, 0.0])
        self.a = np.array([1.0, 0.0, 0.0])

    def reset(self):
        self.zi = np.zeros(2)
        self.g = 1.0

    def process(self, x, p):
        f = p["freq"]
        if f != self._f:
            self._f = f
            w = 2 * math.pi * f / FS
            al = math.sin(w) / (2 * 1.5)
            c = math.cos(w)
            a0 = 1 + al
            self.b = np.array([al, 0.0, -al]) / a0
            self.a = np.array([1.0, -2 * c, 1 - al]) / a0
        band, self.zi = lfilter(self.b, self.a, x, zi=self.zi)
        lvl = 10 * math.log10(float(np.mean(band * band)) + 1e-12)
        over = lvl - p["thr"]
        red = 0.0
        if over > 0:
            red = min(over * (1.0 - 1.0 / max(p["ratio"], 1.0)), p["maxred"])
        target = 10 ** (-red / 20.0)
        g_new = target if target < self.g else self.g + (target - self.g) * 0.15
        ramp = np.linspace(self.g, g_new, len(x), endpoint=False)
        self.g = g_new
        return x - band * (1.0 - ramp)


class Limiter:
    """Limiter a picco con drive d'ingresso, soglia e tempo di rilascio."""

    def __init__(self):
        self.g = 1.0

    def reset(self):
        self.g = 1.0

    def process(self, x, p):
        x = x * (10 ** (p["drive"] / 20.0))
        thr = 10 ** (p["thr"] / 20.0)
        peak = float(np.max(np.abs(x))) + 1e-12
        target = min(1.0, thr / peak)
        n = len(x)
        if target < self.g:
            g_new = target
            ramp = np.full(n, g_new)
            k = min(64, n)
            ramp[:k] = np.linspace(self.g, g_new, k, endpoint=False)
        else:
            rel = max(p["release"], 1.0) / 1000.0
            g_new = self.g + (target - self.g) * (1.0 - math.exp(-n / (FS * rel)))
            ramp = np.linspace(self.g, g_new, n, endpoint=False)
        self.g = g_new
        return x * ramp


class Slapback:
    """Delay corto con feedback e filtro passa-basso sulle ripetizioni."""

    def __init__(self):
        self.n = FS
        self.buf = np.zeros(self.n)
        self.pos = 0
        self.zi = np.zeros(1)

    def reset(self):
        self.buf[:] = 0.0
        self.zi = np.zeros(1)

    def process(self, x, p):
        n_s = len(x)
        d = max(int(p["time"] * FS / 1000.0), n_s + 1)
        d = min(d, self.n - n_s - 1)
        idx = (self.pos + np.arange(n_s)) % self.n
        delayed = self.buf[(idx - d) % self.n]
        a = math.exp(-2 * math.pi * p["tone"] / FS)
        f, self.zi = lfilter([1.0 - a], [1.0, -a], delayed, zi=self.zi)
        self.buf[idx] = x + (p["fb"] / 100.0) * f
        self.pos = (self.pos + n_s) % self.n
        return f * (p["mix"] / 100.0)


def lowshelf(f0, gain_db, fs=FS, s_=0.9):
    """Coefficienti biquad low-shelf (RBJ cookbook)."""
    a_ = 10 ** (gain_db / 40.0)
    w0 = 2 * math.pi * f0 / fs
    cw, sw = math.cos(w0), math.sin(w0)
    alpha = sw / 2.0 * math.sqrt((a_ + 1.0 / a_) * (1.0 / s_ - 1.0) + 2.0)
    sq = 2.0 * math.sqrt(a_) * alpha
    b0 = a_ * ((a_ + 1) - (a_ - 1) * cw + sq)
    b1 = 2 * a_ * ((a_ - 1) - (a_ + 1) * cw)
    b2 = a_ * ((a_ + 1) - (a_ - 1) * cw - sq)
    a0 = (a_ + 1) + (a_ - 1) * cw + sq
    a1 = -2 * ((a_ - 1) + (a_ + 1) * cw)
    a2 = (a_ + 1) + (a_ - 1) * cw - sq
    return np.array([b0, b1, b2]) / a0, np.array([1.0, a1 / a0, a2 / a0])


class TubePreamp:
    """Preamplificatore a valvole: saturazione asimmetrica (armoniche pari), calore sui bassi, tono."""

    def __init__(self):
        self.reset()

    def reset(self):
        self.shz = np.zeros(2)
        self.dcz = np.zeros(1)
        self.tz = np.zeros(1)
        self._dc_b, self._dc_a = np.array([1.0, -1.0]), np.array([1.0, -0.9985])

    def process(self, x, p):
        g = 10.0 ** (p["drive"] / 20.0)
        bias = p["bias"] / 100.0 * 0.5
        peak = 0.3
        norm = peak / max(math.tanh(g * (peak + bias)) - math.tanh(g * bias), 1e-6)
        y = (np.tanh(g * (x + bias)) - math.tanh(g * bias)) * norm
        y, self.dcz = lfilter(self._dc_b, self._dc_a, y, zi=self.dcz)   # toglie la componente continua
        if p["warm"] > 0.05:
            b, a = lowshelf(160.0, p["warm"])
            y, self.shz = lfilter(b, a, y, zi=self.shz)
        al = math.exp(-2 * math.pi * p["tone"] / FS)
        y, self.tz = lfilter([1.0 - al], [1.0, -al], y, zi=self.tz)
        y = y * 10.0 ** (p["out"] / 20.0)
        m = p["mix"] / 100.0
        return x * (1.0 - m) + y * m


class Reverb:
    """Riverbero tipo Schroeder/Freeverb: comb filters in parallelo + all-pass in serie."""
    CH = 128  # elaborazione a blocchi: deve essere <= del ritardo piu' corto

    def __init__(self, combs, aps, in_gain, damp_max):
        self.cd = list(combs)
        self.ad = list(aps)
        self.in_gain = in_gain
        self.damp_max = damp_max
        self.pre = DelayLine()
        self._cache = None
        self._lc = None
        self.reset()

    def reset(self):
        self.cbuf = [np.zeros(d) for d in self.cd]
        self.cpos = [0] * len(self.cd)
        self.czi = [np.zeros(1) for _ in self.cd]
        self.abuf = [np.zeros(d) for d in self.ad]
        self.apos = [0] * len(self.ad)
        self.hzi = np.zeros(1)
        self.pre.reset()

    def process(self, x, p):
        rt, dmp = p["decay"], p["damp"]
        if (rt, dmp) != self._cache:
            self._cache = (rt, dmp)
            self.fb = [10 ** (-3.0 * d / (FS * rt)) for d in self.cd]
            self.damp = dmp / 100.0 * self.damp_max
            self.rt_norm = 1.0 / math.sqrt(rt)  # livello simile al variare del decay
        if p["lowcut"] != self._lc:
            self._lc = p["lowcut"]
            self.hb, self.ha = butter(1, self._lc / (FS / 2.0), btype="highpass")
        ag = 0.3 + 0.45 * p.get("diff", 50) / 100.0
        xin = self.pre.process(x, int(p["predelay"] * FS / 1000.0))
        out = np.zeros(len(x))
        for off in range(0, len(x), self.CH):
            seg = xin[off:off + self.CH] * self.in_gain * self.rt_norm
            n = len(seg)
            acc = np.zeros(n)
            for k, d in enumerate(self.cd):
                idx = (self.cpos[k] + np.arange(n)) % d
                dl = self.cbuf[k][idx]
                f, self.czi[k] = lfilter([1.0 - self.damp], [1.0, -self.damp], dl, zi=self.czi[k])
                self.cbuf[k][idx] = seg + self.fb[k] * f
                self.cpos[k] = (self.cpos[k] + n) % d
                acc += dl
            for k, d in enumerate(self.ad):
                idx = (self.apos[k] + np.arange(n)) % d
                bo = self.abuf[k][idx]
                self.abuf[k][idx] = acc + bo * ag
                self.apos[k] = (self.apos[k] + n) % d
                acc = bo - acc
            out[off:off + n] = acc
        wet, self.hzi = lfilter(self.hb, self.ha, out * 3.0, zi=self.hzi)
        return wet * (p["mix"] / 100.0)


def _scaled(lst):
    return [int(d * FS / 44100.0) for d in lst]


ROOM_COMBS = _scaled([1116, 1188, 1277, 1356, 1422, 1491, 1557, 1617])
ROOM_APS = _scaled([556, 441, 341, 225])
PLATE_COMBS = [1307, 1621, 1949, 2203, 2459, 2707]
PLATE_APS = [163, 233, 311, 389, 577, 757]


class AudioDSPEngine:
    def __init__(self):
        self.gate_db = -50.0
        self.comp = 30.0
        self.gain = 1.0
        self.mic_gain = 1.0
        self.bp_on = True
        self.eq_gains = [0.0] * 10
        self.monitor_on = False
        self.tx_enabled = False
        self.level_db = -40.0
        self.recording = False
        self.mic_mute = False
        self.scope = np.zeros(2048, dtype=np.float32)   # ultimi campioni per l'oscilloscopio
        self.block = 512
        self.beep_buf = None
        self.beep_pos = 0
        self.beep_done = False
        self.preview_buf = None
        self.preview_pos = 0
        self.rec_chunks = []
        self.rec_samples = 0
        self.fx = {n: dict({"on": False}, **{q[0]: q[5] for q in FX_PARAMS[n]}) for n in FX_ORDER}
        self.fx_obj = {
            "voice": VoiceChanger(), "deesser": DeEsser(), "tube": TubePreamp(), "limiter": Limiter(), "slap": Slapback(),
            "room": Reverb(ROOM_COMBS, ROOM_APS, 0.0134, 0.7),
            "plate": Reverb(PLATE_COMBS, PLATE_APS, 0.0055, 0.45),
        }

        self.keyer_buf = None
        self.keyer_pos = 0
        self.keyer_done = False

        self._gate_gain = 0.0
        self.out_pk = 0.0      # picco del segnale in uscita dall'ultima lettura (per lo strumento OUT)
        self.vox_lv = -90.0    # picco del livello microfono dall'ultima lettura (per il VOX)
        self.gate_gr = 0.0     # attenuazione del gate (dB, >= 0), per lo strumento a led
        self.comp_gr = 0.0     # riduzione di guadagno del compressore (dB, >= 0)
        self._gate_hold = 0
        hn = 80.0 / (FS / 2.0)
        ln = 3200.0 / (FS / 2.0)
        self.hp_b, self.hp_a = butter(2, hn, btype="highpass")
        self.lp_b, self.lp_a = butter(4, ln, btype="lowpass")
        self.hp_zi = np.zeros(max(len(self.hp_a), len(self.hp_b)) - 1)
        self.lp_zi = np.zeros(max(len(self.lp_a), len(self.lp_b)) - 1)
        self.lp_hz = 3200.0
        self.eq_coef = [peaking(f, 0.0) for f in EQ_FREQS]
        self.eq_zi = [np.zeros(2) for _ in EQ_FREQS]

        self.fifo_out = Fifo()
        self.fifo_mon = Fifo()
        self.in_stream = None
        self.out_stream = None
        self.mon_stream = None
        self.running = False

    # --- parametri
    def set_eq(self, idx, gain_db):
        self.eq_gains[idx] = float(gain_db)
        self.eq_coef[idx] = peaking(EQ_FREQS[idx], float(gain_db))
        if abs(gain_db) < 0.05:
            self.eq_zi[idx] = np.zeros(2)

    def set_fx(self, name, key, value):
        self.fx[name][key] = value
        if key == "on" and value:
            self.fx_obj[name].reset()

    def start_record(self):
        self.rec_chunks = []
        self.rec_samples = 0
        self.recording = True

    def stop_record(self):
        self.recording = False
        chunks, self.rec_chunks = self.rec_chunks, []
        self.rec_samples = 0
        if not chunks:
            return np.zeros(0)
        return np.concatenate(chunks).astype(np.float64)

    def start_beep(self, data):
        self.beep_done = False
        self.beep_pos = 0
        self.beep_buf = data

    def stop_beep(self):
        self.beep_buf = None
        self.beep_done = False

    def start_preview(self, data):
        self.preview_pos = 0
        self.preview_buf = data

    def _emit(self, y32, frames):
        """Scrive il blocco verso la radio (se TX) e verso il monitor, con l'eventuale prova beep."""
        self.scope = np.concatenate((self.scope, y32))[-2048:]
        if self.tx_enabled:
            self.fifo_out.write(y32)
        else:
            self.fifo_out.write(np.zeros(frames, dtype=np.float32))
        mon = y32 if self.monitor_on else None
        pv = self.preview_buf
        if pv is not None:
            chunk = pv[self.preview_pos:self.preview_pos + frames]
            self.preview_pos += frames
            if self.preview_pos >= len(pv):
                self.preview_buf = None
            add = np.zeros(frames, dtype=np.float32)
            add[:len(chunk)] = chunk
            mon = add if mon is None else np.clip(mon + add, -1.0, 1.0)
        if mon is not None and self.mon_stream is not None:
            self.fifo_mon.write(mon)

    def start_keyer(self, data):
        self.keyer_done = False
        self.keyer_pos = 0
        self.keyer_buf = data

    def stop_keyer(self):
        self.keyer_buf = None
        self.keyer_done = False

    # --- DSP
    def set_lowpass(self, hz):
        """Cambia il taglio alto del filtro vocale (mantiene lo stato del filtro)."""
        if abs(hz - self.lp_hz) < 1.0:
            return
        self.lp_hz = float(hz)
        self.lp_b, self.lp_a = butter(4, self.lp_hz / (FS / 2.0), btype="lowpass")

    def process(self, x, use_gate=True):
        if use_gate:
            rms = math.sqrt(float(np.mean(x * x)) + 1e-12)
            level = 20 * math.log10(rms + 1e-12)
            if level > self.gate_db:
                target = 1.0
                self._gate_hold = 8
            elif self._gate_hold > 0:
                target = 1.0
                self._gate_hold -= 1
            else:
                target = 0.0
            ramp = np.linspace(self._gate_gain, target, len(x), endpoint=False)
            self._gate_gain = target
            self.gate_gr = min(-20.0 * math.log10(max(float(ramp.mean()), 1e-3)), 40.0)
            x = x * ramp
        if self.fx["deesser"]["on"]:
            x = self.fx_obj["deesser"].process(x, self.fx["deesser"])
        if self.fx["voice"]["on"]:
            x = self.fx_obj["voice"].process(x, self.fx["voice"])
        if self.fx["tube"]["on"]:
            x = self.fx_obj["tube"].process(x, self.fx["tube"])
        if self.bp_on:
            x, self.hp_zi = lfilter(self.hp_b, self.hp_a, x, zi=self.hp_zi)
            x, self.lp_zi = lfilter(self.lp_b, self.lp_a, x, zi=self.lp_zi)
        for i in range(10):
            if abs(self.eq_gains[i]) >= 0.05:
                b, a = self.eq_coef[i]
                x, self.eq_zi[i] = lfilter(b, a, x, zi=self.eq_zi[i])
        if self.comp > 0:
            drive = 1.0 + self.comp / 100.0 * 3.0
            pk = float(np.max(np.abs(x))) * drive
            self.comp_gr = min(-20.0 * math.log10(math.tanh(pk) / pk), 30.0) if pk > 1e-4 else 0.0
            x = np.tanh(x * drive) / math.tanh(drive)
        else:
            self.comp_gr = 0.0
        dry = x
        fxs, objs = self.fx, self.fx_obj
        if fxs["slap"]["on"]:
            x = x + objs["slap"].process(dry, fxs["slap"])
        if fxs["room"]["on"]:
            x = x + objs["room"].process(dry, fxs["room"])
        if fxs["plate"]["on"]:
            x = x + objs["plate"].process(dry, fxs["plate"])
        x = x * self.gain
        if fxs["limiter"]["on"]:
            x = objs["limiter"].process(x, fxs["limiter"])
        pk_out = float(np.max(np.abs(x))) if len(x) else 0.0
        if pk_out > self.out_pk:
            self.out_pk = pk_out
        return np.clip(x, -LIMIT, LIMIT)

    # --- callback
    def _in_cb(self, indata, frames, tinfo, status):
        try:
            bb = self.beep_buf
            if bb is not None:
                # roger beep: sostituisce il microfono, la catena DSP resta viva ma muta
                chunk = bb[self.beep_pos:self.beep_pos + frames]
                self.beep_pos += frames
                yb = np.zeros(frames)
                yb[:len(chunk)] = chunk
                if self.beep_pos >= len(bb):
                    self.beep_buf = None
                    self.beep_done = True
                self.process(np.zeros(frames), False)
                self.level_db = -40.0
                self._emit(np.clip(yb, -LIMIT, LIMIT).astype(np.float32), frames)
                return
            use_gate = True
            buf = self.keyer_buf
            if buf is not None:
                chunk = buf[self.keyer_pos:self.keyer_pos + frames]
                self.keyer_pos += frames
                x = np.zeros(frames)
                x[:len(chunk)] = chunk
                use_gate = False
                if self.keyer_pos >= len(buf):
                    self.keyer_buf = None
                    self.keyer_done = True
            else:
                x = (np.zeros(frames) if self.mic_mute
                     else indata[:, 0].astype(np.float64) * self.mic_gain)
                if self.recording:
                    self.rec_chunks.append(indata[:, 0].copy())
                    self.rec_samples += frames
            # livello del segnale di ingresso (dopo il mic input level, prima della catena DSP)
            rms = math.sqrt(float(np.mean(x * x)) + 1e-12)
            self.level_db = 20 * math.log10(rms + 1e-12) + 3.0  # sinusoide FS = 0 dB
            if self.level_db > self.vox_lv:
                self.vox_lv = self.level_db
            y = self.process(x, use_gate)
            self._emit(y.astype(np.float32), frames)
        except Exception:
            pass

    def _out_cb(self, outdata, frames, tinfo, status):
        outdata[:, 0] = self.fifo_out.read(frames)

    def _mon_cb(self, outdata, frames, tinfo, status):
        outdata[:, 0] = self.fifo_mon.read(frames)

    # --- gestione stream
    def _open_stream(self, kind, idx, cb):
        """Apre uno stream; su WASAPI abilita la conversione automatica del sample rate."""
        cls = sd.InputStream if kind == "in" else sd.OutputStream
        kw = dict(device=idx, samplerate=FS, channels=1, dtype="float32",
                  blocksize=self.block, latency="low", callback=cb)
        try:
            api = sd.query_hostapis(sd.query_devices(idx)["hostapi"])["name"]
            if "WASAPI" in api:
                try:
                    return cls(extra_settings=sd.WasapiSettings(auto_convert=True), **kw)
                except Exception:
                    pass
        except Exception:
            pass
        return cls(**kw)

    def start(self, in_label, out_label, mon_label=""):
        if sd is None:
            raise RuntimeError("sounddevice: " + SD_ERROR)
        self.stop()
        self.fifo_out = Fifo(self.block * 4)
        self.fifo_mon = Fifo(self.block * 4)
        i_in, i_out = dev_index(in_label), dev_index(out_label)
        i_mon = dev_index(mon_label) if mon_label else None
        if i_in is None or i_out is None:
            raise RuntimeError("Dispositivi audio non selezionati / audio devices not selected")
        try:
            self.in_stream = self._open_stream("in", i_in, self._in_cb)
            self.out_stream = self._open_stream("out", i_out, self._out_cb)
            if i_mon is not None:
                self.mon_stream = self._open_stream("out", i_mon, self._mon_cb)
            self.in_stream.start()
            self.out_stream.start()
            if self.mon_stream is not None:
                self.mon_stream.start()
        except Exception as e:
            self.stop()
            raise RuntimeError(str(e))
        self.running = True

    def stop(self):
        for name in ("in_stream", "out_stream", "mon_stream"):
            s = getattr(self, name)
            if s is not None:
                try:
                    s.stop()
                    s.close()
                except Exception:
                    pass
                setattr(self, name, None)
        self.running = False
        self.keyer_buf = None
        self.beep_buf = None
        self.preview_buf = None


# --------------------------------------------------------------- controllo CAT
def _to_bytes(v):
    """Converte una risposta COM (str, bytes o sequenza di interi) in bytes."""
    if v is None:
        return b""
    if isinstance(v, str):
        return v.encode("latin-1", errors="ignore")
    if isinstance(v, (bytes, bytearray)):
        return bytes(v)
    try:
        return bytes(int(a) & 0xFF for a in v)
    except Exception:
        return b""


class _OmniEvents:
    """Gestore degli eventi di OmniRig (risposta ai comandi personalizzati)."""
    owner = None

    def OnCustomReply(self, RigNumber, Command, Reply):
        try:
            if self.owner is not None:
                self.owner._on_custom_reply(RigNumber, Command, Reply)
        except Exception:
            pass


class JoyPad:
    """Lettura di joystick/gamepad/HID con pulsanti tramite winmm (solo Windows, nessuna libreria extra)."""

    class _INFOEX(ctypes.Structure):
        _fields_ = [(n, ctypes.c_uint32) for n in (
            "dwSize", "dwFlags", "dwXpos", "dwYpos", "dwZpos", "dwRpos", "dwUpos", "dwVpos",
            "dwButtons", "dwButtonNumber", "dwPOV", "dwReserved1", "dwReserved2")]

    class _CAPS(ctypes.Structure):
        _fields_ = ([("wMid", ctypes.c_uint16), ("wPid", ctypes.c_uint16), ("szPname", ctypes.c_wchar * 32)]
                    + [(n, ctypes.c_uint32) for n in (
                        "wXmin", "wXmax", "wYmin", "wYmax", "wZmin", "wZmax", "wNumButtons", "wPeriodMin",
                        "wPeriodMax", "wRmin", "wRmax", "wUmin", "wUmax", "wVmin", "wVmax", "wCaps",
                        "wMaxAxes", "wNumAxes", "wMaxButtons")]
                    + [("szRegKey", ctypes.c_wchar * 32), ("szOEMVxD", ctypes.c_wchar * 260)])

    @staticmethod
    def _winmm():
        try:
            return ctypes.windll.winmm
        except Exception:
            return None

    @classmethod
    def buttons(cls, dev):
        """Maschera dei pulsanti premuti del dispositivo (bit 0 = pulsante 1), None se non disponibile."""
        w = cls._winmm()
        if w is None:
            return None
        try:
            info = cls._INFOEX()
            info.dwSize = ctypes.sizeof(info)
            info.dwFlags = 0x80   # JOY_RETURNBUTTONS
            if w.joyGetPosEx(int(dev), ctypes.byref(info)) != 0:
                return None
            return int(info.dwButtons)
        except Exception:
            return None

    @classmethod
    def devices(cls):
        """Elenco (id, nome) dei joystick collegati."""
        w = cls._winmm()
        out = []
        if w is None:
            return out
        for i in range(16):
            if cls.buttons(i) is None:
                continue
            name = "Joystick %d" % (i + 1)
            try:
                caps = cls._CAPS()
                if w.joyGetDevCapsW(i, ctypes.byref(caps), ctypes.sizeof(caps)) == 0 and caps.szPname:
                    name = caps.szPname
            except Exception:
                pass
            out.append((i, name))
        return out


WIZ_TXT = {
    "IT": {
        "title": "Setup wizard", "step": "Passo %d di %d", "back": "< Indietro", "next": "Avanti >",
        "finish": "Salva e chiudi", "cancel": "Annulla",
        "h0": "Benvenuto in HAM RADIO VIRTUAL MIKE",
        "t0": "Questa procedura guidata imposta in pochi passi:\n\n  1. audio (microfono, uscita verso la radio, cuffia)\n"
              "  2. collegamento alla radio (CAT)\n  3. tasto PTT e VOX\n  4. livello del microfono\n\n"
              "Puoi rifare il wizard quando vuoi dal menu Impostazioni.",
        "lang": "Lingua",
        "h1": "Audio", "mic": "Microfono (ingresso)", "radio_out": "Uscita verso la radio",
        "monitor": "Cuffia / monitor (facoltativo)", "refresh": "AGGIORNA ELENCO",
        "t1": "Scegli il microfono e la scheda audio USB della radio (es. \"USB Audio CODEC\").\n"
              "Consiglio: usa le voci WASAPI e una cuffia per il monitor.",
        "h2": "Collegamento radio (CAT)", "cat_mode": "Modo", "rig": "Rig OmniRig", "port": "Porta COM",
        "baud": "Baud", "proto": "Protocollo", "civ": "Indirizzo CI-V", "test": "CONNETTI / PROVA",
        "t2": "OFF = nessun CAT. OMNIRIG = usa OmniRig gia' configurato. DIRECT = porta seriale diretta.",
        "st_off": "CAT disattivato", "st_wait": "Connessione in corso...", "st_ok": "Connesso: %s  %s",
        "st_no": "Non connesso (controlla porta, baud e cavo)",
        "h3": "PTT", "hotkey": "Tasto PTT", "latch": "Modo Latch/Lock (un tocco accende, uno spegne)",
        "vox": "Attiva il PTT VOX",
        "t3": "Joystick/gamepad, soglia VOX e TOT si regolano in Impostazioni > PTT.\n"
              "Il wizard non fa trasmettere: la prova del PTT va fatta con antenna o carico fittizio.",
        "h4": "Livello del microfono", "miclvl": "Guadagno microfono (dB)", "level": "Livello",
        "t4": "Parla normalmente a distanza di lavoro. La barra deve arrivare spesso\nvicino a -12 / -6 dB senza toccare 0 dB.",
        "h5": "Fatto!",
        "t5": "Le impostazioni verranno salvate. Il programma ripartira' con i nuovi dispositivi audio.\n\n"
              "Regolazioni fini (EQ, effetti, filtro, beep) restano disponibili nel pannello principale.",
    },
    "EN": {
        "title": "Setup wizard", "step": "Step %d of %d", "back": "< Back", "next": "Next >",
        "finish": "Save and close", "cancel": "Cancel",
        "h0": "Welcome to HAM RADIO VIRTUAL MIKE",
        "t0": "This guided setup configures, in a few steps:\n\n  1. audio (microphone, output to the radio, headphones)\n"
              "  2. radio connection (CAT)\n  3. PTT key and VOX\n  4. microphone level\n\n"
              "You can run the wizard again any time from the Settings menu.",
        "lang": "Language",
        "h1": "Audio", "mic": "Microphone (input)", "radio_out": "Output to the radio",
        "monitor": "Headphones / monitor (optional)", "refresh": "REFRESH LIST",
        "t1": "Choose the microphone and the radio's USB sound card (e.g. \"USB Audio CODEC\").\n"
              "Tip: use the WASAPI entries and headphones for the monitor.",
        "h2": "Radio connection (CAT)", "cat_mode": "Mode", "rig": "OmniRig rig", "port": "COM port",
        "baud": "Baud", "proto": "Protocol", "civ": "CI-V address", "test": "CONNECT / TEST",
        "t2": "OFF = no CAT. OMNIRIG = use the OmniRig you already configured. DIRECT = serial port.",
        "st_off": "CAT disabled", "st_wait": "Connecting...", "st_ok": "Connected: %s  %s",
        "st_no": "Not connected (check port, baud and cable)",
        "h3": "PTT", "hotkey": "PTT key", "latch": "Latch/Lock mode (one tap on, one tap off)",
        "vox": "Enable VOX PTT",
        "t3": "Joystick/gamepad, VOX threshold and TOT are in Settings > PTT.\n"
              "The wizard never transmits: test the PTT with an antenna or a dummy load.",
        "h4": "Microphone level", "miclvl": "Microphone gain (dB)", "level": "Level",
        "t4": "Speak normally at your working distance. The bar should often reach\nabout -12 / -6 dB without hitting 0 dB.",
        "h5": "Done!",
        "t5": "Settings will be saved. The program will restart audio with the new devices.\n\n"
              "Fine tuning (EQ, effects, filter, beeps) stays available in the main panel.",
    },
}


MANUAL = {
    "IT": [
        ("Introduzione", """HAM RADIO VIRTUAL MIKE by IZ6KCQ e' un processore audio in tempo reale per il microfono della stazione radioamatoriale.

Il suono del microfono passa attraverso questa catena:
  gate > de-esser > voice changer > tube preamp > filtro vocale > equalizzatore a 10 bande > compressore > effetti (slapback, room, plate) > livello TX > limiter
e poi va alla scheda audio USB della radio. Lo stesso programma comanda il PTT e legge frequenza, modo, S-meter e ALC dalla radio (CAT).

L'audio parte da solo all'avvio del programma. Il pannello e' formato da quattro moduli rack:
  VM-1  strumenti: VU meter, display della frequenza, S-meter a barre, ALC, tasti RIG 1 / RIG 2
  VM-2  Audio/DSP: manopole, barre a led, filtri, riquadro effetti
  VM-3  equalizzatore ed effetti, con lo spettro della trasmissione
  VM-4  PTT, voice keyer e oscilloscopio"""),
        ("Primo avvio e Setup wizard", """Al primo avvio usa Impostazioni > Setup wizard. La procedura guidata imposta in sei passi:
  1. lingua
  2. audio (microfono, uscita verso la radio, cuffia)
  3. collegamento CAT alla radio
  4. tasto PTT e VOX
  5. livello del microfono
  6. salvataggio

Il wizard non fa mai trasmettere. Per provare il PTT usa un'antenna o un carico fittizio.
Puoi rifarlo in qualsiasi momento: tutte le scelte si possono cambiare anche dalle singole pagine delle Impostazioni."""),
        ("Audio", """Impostazioni > Audio:
  Microfono (ingresso): il microfono che vuoi elaborare.
  Uscita verso la radio: la scheda audio USB della radio (es. USB Audio CODEC).
  Monitor: cuffia o altoparlante per ascoltarti (facoltativo).
  Buffer: blocchi piu' piccoli = meno ritardo ma piu' carico; se senti scatti, aumentalo.

Consiglio: usa le voci WASAPI e ascolta il monitor con la cuffia. Con l'altoparlante il microfono puo' captare il monitor, e con il VOX acceso questo puo' farlo scattare.

Se colleghi una periferica USB dopo aver avviato il programma (per esempio la scheda audio della seconda radio) premi AGGIORNA ELENCO: il programma rilegge le periferiche di Windows e le mostra nelle liste.

Il pulsante Start/Stop audio e' nel modulo VM-2. L'audio parte da solo all'avvio (opzione in Impostazioni > Generali)."""),
        ("Radio / CAT", """Impostazioni > Radio / CAT. Modi:
  OFF       nessun collegamento alla radio
  OMNIRIG   usa OmniRig gia' configurato (scegli Rig 1 o Rig 2)
  DIRECT    porta seriale diretta (porta COM, baud, protocollo)

Protocolli: KENWOOD_YAESU (Yaesu FTDX101, FT-991A, Kenwood...) e ICOM CI-V (con l'indirizzo CI-V della radio, es. 94 esadecimale).

Il display mostra la frequenza del VFO A, quella del VFO B, il modo e RX/TX. Lo S-meter a barre (stile TS-990) funziona in ricezione e l'ALC in trasmissione.

Stato del collegamento, scritto sul display al posto della frequenza:
  CONNESSIONE (arancione)       il programma sta cercando di collegarsi alla radio
  RIG NON CONNESSO (rosso)      la radio non risponde o e' spenta
  trattini                      CAT impostato su OFF
Se la radio viene spenta e riaccesa, il programma riprova da solo a ricollegarsi ogni pochi secondi. Con OmniRig, se OmniRig non riapre la porta della radio riaccesa, premi RIG 1 e poi RIG 2 (o viceversa): al cambio rig il programma riavvia OmniRig e ricollega la radio. OmniRig non viene mai riavviato in altri momenti, per non disturbare gli altri programmi che lo usano. Per l'ALC puoi cambiare il comando (predefinito RM4;) e il valore di fondo scala.

FT-991A e Yaesu in generale: usa la porta "Enhanced COM port" della radio e imposta nel menu della radio la velocita' CAT e il CAT RTS in modo coerente con il programma. In modo DIRECT il programma prova da solo baud e RTS."""),
        ("PTT, VOX e joystick", """Il PTT si puo' comandare in questi modi:
  - pulsante PTT del programma (premuto = trasmette, rilasciato = RX)
  - tasto della tastiera, scelto in Impostazioni > PTT (funziona anche con la finestra in secondo piano)
  - pulsante di un joystick/gamepad: scegli il dispositivo e premi RILEVA, poi il pulsante
  - VOX: il PTT scatta quando parli

Modo Latch/Lock: un tocco accende il PTT, un secondo tocco lo spegne.
TOT: tempo massimo di trasmissione in secondi; allo scadere il PTT viene rilasciato.

VOX (Impostazioni > PTT):
  Soglia: livello in dB oltre il quale scatta il PTT (guarda il VU meter per regolarla).
  Rilascio: quanto resta in trasmissione dopo che smetti di parlare.
  Ritardo di attacco: evita che rumori brevi facciano scattare il PTT.
Con il VOX acceso il VU meter si muove anche in ricezione per poter regolare la soglia. Usa le cuffie per evitare che il monitor attivi il VOX."""),
        ("Modulo Audio/DSP (VM-2)", """Manopole (hanno un anello di led che segue la regolazione; doppio clic = valore predefinito):
  GATE      sotto questa soglia il microfono viene silenziato
  COMP      quantita' di compressione (saturazione morbida)
  MIC       guadagno del microfono
  TX LEVEL  livello finale verso la radio

Barre a led (attive solo in trasmissione):
  GATE     quanto il gate sta abbassando il segnale
  COMP GR  riduzione di guadagno del compressore
  OUT      livello in uscita verso la radio, con spia CLIP

Regola TX LEVEL guardando OUT: i picchi devono arrivare vicino all'ambra alta senza accendere CLIP.

Interruttori:
  Filtro 80-3200 Hz / 80-4500 Hz (sono alternativi): limitano la banda della voce come in SSB
  Monitor: ascolta la voce elaborata in cuffia
  Start/Stop audio

Opzioni del PTT VOX e del tasto PTT sono in Impostazioni > PTT."""),
        ("Equalizzatore (VM-3)", """Dieci fader da 31 Hz a 16 kHz, +/-12 dB.

Preset (il led verde indica quello attivo):
  FLAT, DX, RAGCHEW, FM/VHF
  CONTEST (pile-up, voce incisiva), WARM (voce calda), BRIGHT (voce chiara), AM/HI-FI
  NET/QSO (voce naturale), LOW CUT (taglia i bassi), DE-ESS (riduce le S), QRM POWER (segnali deboli)
  VOCE F (voce acuta), ANTI-BOOM (riduce il rimbombo)

Preset utente: regola i fader come vuoi, poi premi SALVA IN 1 o SALVA IN 2. Per richiamare la tua curva premi USER 1 o USER 2. Uno slot non ancora salvato mostra (vuoto).
Se muovi un fader a mano, il led del preset si spegne."""),
        ("Effetti", """La barra degli effetti ha una scheda per ogni effetto, con un led verde quando e' attivo. Il riquadro riassuntivo mostra a colpo d'occhio tutti gli effetti e i loro valori.

  De-esser      riduce le sibilanti
  Tube preamp   preamplificatore a valvole: drive, asimmetria (bias), calore sui bassi, tono, livello e mix
  Limiter       evita i picchi
  Slapback      eco breve
  Room / Plate  riverbero (ambiente e piatto)
  Voice changer effetto voce in tempo reale (a destra): tono, timbro, modulazione, sussurro, mix

Ogni effetto ha i suoi cursori e si accende o spegne con la sua casella.
Il pulsante RIPRISTINA dentro ogni effetto riporta i suoi cursori ai valori di default, senza cambiare gli altri effetti."""),
        ("Roger beep", """Il roger beep e' un breve suono che viene trasmesso quando rilasci il PTT. Si attiva e si regola nel pannello dedicato.

Tipi: Old CB, Chiamata selettiva polizia (cinque toni brevi), Quindar, Due toni, Semplice e Custom.
Custom permette di scegliere frequenza, durata, effetto, pausa e livello.
Con un modo di PTT automatico (VOX, joystick) il beep funziona allo stesso modo."""),
        ("Voice keyer", """Il voice keyer ha 4 slot per messaggi registrati (CQ, nominativo, ecc.).
  CARICA WAV  carica un file audio nello slot
  REC         registra dal microfono
  PLAY        trasmette il messaggio (comanda il PTT da solo)

Durante la registrazione il VU meter mostra il livello del microfono e nel riquadro del keyer lampeggia la scritta rossa REC: regola la voce in modo che i picchi non accendano il led PEAK.
Durante la riproduzione puoi fermare il messaggio premendo di nuovo PLAY o il PTT."""),
        ("Strumenti", """  VU meter      livello del microfono; il led rosso PEAK segnala i picchi vicino a 0 dB
  ALC           livello ALC letto dalla radio in trasmissione
  S-meter       livello di ricezione a barre segmentate, in stile TS-990
  Display       frequenza VFO A e B, modo, RX/TX in stile FTDX101; mostra CONNESSIONE o RIG NON CONNESSO
  Orologio      ora locale e UTC, accanto all'oscilloscopio
  Oscilloscopio forma d'onda della voce (solo in trasmissione)
  Spettro TX    spettro dell'audio trasmesso, 24 bande da 120 Hz a 5 kHz (solo in trasmissione)

Oscilloscopio, spettro e barre di gate/compressore/OUT si animano solo con il PTT premuto."""),
        ("Due rig: RIG 1 / RIG 2", """Il programma puo' lavorare con due radio (o due configurazioni) completamente diverse. I tasti RIG 1 e RIG 2 sono sotto il display della frequenza, accanto all'S-meter; il led indica il rig attivo.

Ogni rig ha le sue impostazioni:
  audio (microfono, uscita, monitor), collegamento CAT (OmniRig o seriale, porta, baud, protocollo, CI-V, ALC),
  PTT (tasto, VOX, joystick, TOT), manopole e filtri, equalizzatore e preset utente, effetti, roger beep, voice keyer.
Resta uguale per entrambi solo la lingua.

Come si usa:
  1. Imposta tutto per il primo rig (RIG 1).
  2. Premi RIG 2: la prima volta parte da una copia delle impostazioni attuali. Modificale per la seconda radio (per esempio un'altra porta COM o l'altro Rig di OmniRig).
  3. Da quel momento i due tasti cambiano profilo con un tocco. Il programma salva il rig che lasci, carica l'altro, ricollega il CAT e riavvia l'audio con i dispositivi di quel rig.

Non si puo' cambiare rig mentre trasmetti, registri o riproduci un messaggio del keyer: prima rilascia il PTT.
All'avvio il programma riparte dall'ultimo rig usato.

Se usi OmniRig, al cambio rig il programma riavvia OmniRig (e solo in quel momento) per riaprire le porte delle radio: puo' servire qualche secondo. Altri programmi che usano OmniRig perdono il collegamento per un istante."""),
        ("Risoluzione dei problemi", """Non si sente audio / nessuno strumento si muove
  Controlla Impostazioni > Audio e premi Start audio.

La radio non risponde (CAT)
  Controlla modo, porta COM, baud e protocollo; prova CONNETTI nel Setup wizard.
  Con OmniRig verifica che sia in esecuzione e che il Rig sia quello giusto.

Ho spento e riacceso la radio e il display resta su RIG NON CONNESSO
  Aspetta qualche secondo: il programma riprova da solo. Se usi OmniRig e non succede nulla, OmniRig non ha riaperto la porta: premi RIG 1 e poi RIG 2 (o viceversa) per riavviarlo, oppure riavvia OmniRig a mano.

Una periferica audio collegata dopo l'avvio non compare
  Premi AGGIORNA ELENCO in Impostazioni > Audio.

Il tasto di un microfono USB non funziona come PTT
  Impostazioni > Diagnostica HID mostra cosa invia il dispositivo (serve la libreria hidapi). Se non invia nulla, il tasto e' gestito dal firmware del microfono: usa un pulsante USB a parte o la tastiera.

Il PTT non trasmette
  Controlla il tasto o il pulsante scelto e che il TOT non sia scaduto. Su Yaesu verifica il CAT RTS.

Il VOX scatta da solo
  Alza la soglia, usa le cuffie, abbassa il guadagno del monitor.

Il suono e' distorto o CLIP si accende
  Abbassa TX LEVEL o il guadagno MIC.

Dove sono le impostazioni
  Con la versione installata: nella cartella C:\\Users\\<utente>\\AppData\\Roaming\\VirtualMike_IZ6KCQ (file iz6kcq_config.json, il log iz6kcq_error.log e la cartella messaggi). Reinstallando o aggiornando il programma restano al loro posto.
  Versione portatile (file portable.txt accanto al programma): tutto resta accanto al programma."""),
        ("Informazioni", """HAM RADIO VIRTUAL MIKE by IZ6KCQ
Processore audio, PTT e CAT per radioamatori.
Per suggerimenti e segnalazioni vedi il menu Info.

Il programma e' gratuito. Se ti piace e vuoi sostenere lo sviluppo, nel menu Info trovi "Supporta il progetto (Ko-fi)": e' una donazione volontaria, mai richiesta dal programma. Pagina: ko-fi.com/iz6kcq"""),
    ],
    "EN": [
        ("Introduction", """HAM RADIO VIRTUAL MIKE by IZ6KCQ is a real-time audio processor for the amateur radio station microphone.

The microphone goes through this chain:
  gate > de-esser > voice changer > tube preamp > voice filter > 10-band equalizer > compressor > effects (slapback, room, plate) > TX level > limiter
and then to the radio's USB sound card. The same program drives the PTT and reads frequency, mode, S-meter and ALC from the radio (CAT).

Audio starts automatically when the program starts. The panel has four rack modules:
  VM-1  meters: VU meter, frequency display, bar S-meter, ALC, RIG 1 / RIG 2 buttons
  VM-2  Audio/DSP: knobs, LED bars, filters, effects summary
  VM-3  equalizer and effects, with the transmit spectrum
  VM-4  PTT, voice keyer and oscilloscope"""),
        ("First run and Setup wizard", """On first run use Settings > Setup wizard. The guided procedure sets up, in six steps:
  1. language
  2. audio (microphone, output to the radio, headphones)
  3. CAT connection to the radio
  4. PTT key and VOX
  5. microphone level
  6. saving

The wizard never transmits. Test the PTT with an antenna or a dummy load.
You can run it again at any time: every choice can also be changed from the Settings pages."""),
        ("Audio", """Settings > Audio:
  Microphone (input): the microphone you want to process.
  Output to the radio: the radio's USB sound card (e.g. USB Audio CODEC).
  Monitor: headphones or speaker to hear yourself (optional).
  Buffer: smaller blocks = less delay but more load; if you hear glitches, increase it.

Tip: use the WASAPI entries and listen to the monitor with headphones. With a speaker the microphone may pick up the monitor, and with VOX on this can trigger it.

If you plug in a USB device after starting the program (for example the second radio's sound card) press REFRESH LIST: the program re-reads the Windows devices and shows them in the lists.

The Start/Stop audio button is in module VM-2. Audio starts automatically at launch (option in Settings > General)."""),
        ("Radio / CAT", """Settings > Radio / CAT. Modes:
  OFF       no connection to the radio
  OMNIRIG   use the OmniRig you already configured (choose Rig 1 or Rig 2)
  DIRECT    direct serial port (COM port, baud, protocol)

Protocols: KENWOOD_YAESU (Yaesu FTDX101, FT-991A, Kenwood...) and ICOM CI-V (with the radio's CI-V address, e.g. 94 hex).

The display shows the VFO A frequency, the VFO B frequency, mode and RX/TX. The bar S-meter (TS-990 style) works on receive and the ALC on transmit.

Link status, written on the display in place of the frequency:
  CONNECTING (orange)           the program is trying to reach the radio
  RIG NOT CONNECTED (red)       the radio does not answer or is switched off
  dashes                        CAT set to OFF
If the radio is switched off and on again, the program keeps retrying by itself every few seconds. With OmniRig, if OmniRig does not reopen the port of the radio you switched back on, press RIG 1 then RIG 2 (or the reverse): when you change rig the program restarts OmniRig and reconnects the radio. OmniRig is never restarted at any other time, so as not to disturb other programs that use it. For the ALC you can change the command (default RM4;) and the full-scale value.

FT-991A and Yaesu in general: use the radio's "Enhanced COM port" and set the CAT rate and CAT RTS in the radio menu consistently with the program. In DIRECT mode the program tries baud and RTS by itself."""),
        ("PTT, VOX and joystick", """The PTT can be driven in these ways:
  - the program's PTT button (pressed = transmit, released = RX)
  - a keyboard key, chosen in Settings > PTT (works with the window in the background)
  - a joystick/gamepad button: choose the device and press DETECT, then the button
  - VOX: the PTT is triggered when you speak

Latch/Lock mode: one tap turns the PTT on, a second tap turns it off.
TOT: maximum transmit time in seconds; when it expires the PTT is released.

VOX (Settings > PTT):
  Threshold: level in dB above which the PTT is triggered (watch the VU meter to set it).
  Hang time: how long it stays on transmit after you stop speaking.
  Attack delay: prevents short noises from triggering the PTT.
With VOX on the VU meter moves on receive too so you can set the threshold. Use headphones to avoid the monitor triggering the VOX."""),
        ("Audio/DSP module (VM-2)", """Knobs (they have an LED ring that follows the setting; double click = default value):
  GATE      below this threshold the microphone is muted
  COMP      amount of compression (soft saturation)
  MIC       microphone gain
  TX LEVEL  final level to the radio

LED bars (active only on transmit):
  GATE     how much the gate is lowering the signal
  COMP GR  compressor gain reduction
  OUT      output level to the radio, with CLIP lamp

Set TX LEVEL while watching OUT: peaks should reach the upper amber area without lighting CLIP.

Switches:
  80-3200 Hz / 80-4500 Hz filter (mutually exclusive): limit the voice bandwidth as in SSB
  Monitor: hear the processed voice in headphones
  Start/Stop audio

VOX and PTT key options are in Settings > PTT."""),
        ("Equalizer (VM-3)", """Ten faders from 31 Hz to 16 kHz, +/-12 dB.

Presets (the green LED shows the active one):
  FLAT, DX, RAGCHEW, FM/VHF
  CONTEST (pile-ups, punchy voice), WARM, BRIGHT, AM/HI-FI
  NET/QSO (natural voice), LOW CUT, DE-ESS (reduces S sounds), QRM POWER (weak signals)
  VOCE F (high voice), ANTI-BOOM (reduces boominess)

User presets: set the faders as you like, then press SAVE TO 1 or SAVE TO 2. To recall your curve press USER 1 or USER 2. A slot not yet saved shows (empty).
If you move a fader by hand, the preset LED turns off."""),
        ("Effects", """The effects bar has a tab for each effect, with a green LED when it is active. The summary panel shows all effects and their values at a glance.

  De-esser      reduces sibilance
  Tube preamp   tube preamplifier: drive, asymmetry (bias), low warmth, tone, output level and mix
  Limiter       prevents peaks
  Slapback      short echo
  Room / Plate  reverb (room and plate)
  Voice changer real-time voice effect (rightmost): pitch, timbre, modulation, whisper, mix

Each effect has its own sliders and is switched on or off with its checkbox.
The RESET button inside each effect returns its sliders to the default values, without changing the other effects."""),
        ("Roger beep", """The roger beep is a short sound sent when you release the PTT. It is switched on and adjusted in its own panel.

Types: Old CB, Police selective call (five short tones), Quindar, Two tones, Simple and Custom.
Custom lets you choose frequency, duration, effect, pause and level.
With an automatic PTT mode (VOX, joystick) the beep works in the same way."""),
        ("Voice keyer", """The voice keyer has 4 slots for recorded messages (CQ, callsign, etc.).
  LOAD WAV  loads an audio file into the slot
  REC       records from the microphone
  PLAY      transmits the message (it drives the PTT by itself)

While recording, the VU meter shows the microphone level and a red REC label blinks in the keyer box: set your voice so the peaks do not light the PEAK LED.
During playback you can stop the message by pressing PLAY again or the PTT."""),
        ("Meters", """  VU meter      microphone level; the red PEAK LED signals peaks near 0 dB
  ALC           ALC level read from the radio on transmit
  S-meter       receive level as a segmented bar, TS-990 style
  Display       VFO A and B frequency, mode, RX/TX in FTDX101 style; shows CONNECTING or RIG NOT CONNECTED
  Clock         local time and UTC, next to the oscilloscope
  Oscilloscope  voice waveform (transmit only)
  TX spectrum   spectrum of the transmitted audio, 24 bands from 120 Hz to 5 kHz (transmit only)

Oscilloscope, spectrum and gate/compressor/OUT bars only move while the PTT is pressed."""),
        ("Two rigs: RIG 1 / RIG 2", """The program can work with two completely different radios (or configurations). The RIG 1 and RIG 2 buttons are below the frequency display, next to the S-meter; the LED shows the active rig.

Each rig has its own settings:
  audio (microphone, output, monitor), CAT connection (OmniRig or serial, port, baud, protocol, CI-V, ALC),
  PTT (key, VOX, joystick, TOT), knobs and filters, equalizer and user presets, effects, roger beep, voice keyer.
Only the language is shared.

How to use:
  1. Set everything up for the first rig (RIG 1).
  2. Press RIG 2: the first time it starts from a copy of the current settings. Change them for the second radio (for example another COM port or the other OmniRig Rig).
  3. From then on the two buttons switch profile with one touch. The program saves the rig you leave, loads the other one, reconnects CAT and restarts audio with that rig's devices.

You cannot switch rig while transmitting, recording or playing a keyer message: release the PTT first.
At startup the program resumes with the last rig used.

If you use OmniRig, when you change rig the program restarts OmniRig (only then) to reopen the radios' ports: it may take a few seconds. Other programs that use OmniRig lose their connection for a moment."""),
        ("Troubleshooting", """No audio / no meter moves
  Check Settings > Audio and press Start audio.

The radio does not answer (CAT)
  Check mode, COM port, baud and protocol; try CONNECT in the Setup wizard.
  With OmniRig make sure it is running and that the Rig is the right one.

I switched the radio off and on and the display stays on RIG NOT CONNECTED
  Wait a few seconds: the program retries by itself. With OmniRig, if nothing happens OmniRig did not reopen the port: press RIG 1 then RIG 2 (or the reverse) to restart it, or restart OmniRig by hand.

An audio device plugged in after startup does not appear
  Press REFRESH LIST in Settings > Audio.

A USB microphone button does not work as PTT
  Settings > HID diagnostics shows what the device sends (needs the hidapi library). If it sends nothing, the button is handled by the microphone firmware: use a separate USB button or the keyboard.

The PTT does not transmit
  Check the chosen key or button and that the TOT has not expired. On Yaesu check CAT RTS.

The VOX triggers by itself
  Raise the threshold, use headphones, lower the monitor gain.

The sound is distorted or CLIP lights up
  Lower TX LEVEL or the MIC gain.

Where the settings are
  Installed version: in C:\\Users\\<user>\\AppData\\Roaming\\VirtualMike_IZ6KCQ (iz6kcq_config.json, the iz6kcq_error.log log and the messaggi folder). Reinstalling or updating the program leaves them in place.
  Portable version (portable.txt file next to the program): everything stays next to the program."""),
        ("About", """HAM RADIO VIRTUAL MIKE by IZ6KCQ
Audio processor, PTT and CAT for radio amateurs.
For suggestions and reports see the Info menu.

The program is free. If you like it and want to support development, the Info menu has "Support the project (Ko-fi)": a voluntary donation, never requested by the program. Page: ko-fi.com/iz6kcq"""),
    ],
}


class ManualWindow(tk.Toplevel):
    """Manuale del programma: elenco dei capitoli a sinistra, testo a destra."""

    def __init__(self, app, section=0):
        super().__init__(app.root)
        self.app = app
        self.lang = app.lang if app.lang in MANUAL else "IT"
        self.configure(bg=BG)
        self.title(app.tr("manual"))
        self.geometry("820x560+%d+%d" % (app.root.winfo_rootx() + 50, app.root.winfo_rooty() + 30))
        self.transient(app.root)
        self.secs = MANUAL[self.lang]
        left = tk.Frame(self, bg=BG)
        left.pack(side="left", fill="y", padx=(10, 4), pady=10)
        self.lb = tk.Listbox(left, width=28, bg=PANEL, fg=AMBER, selectbackground=DIM, selectforeground="#000",
                             font=FONT, activestyle="none", exportselection=False, highlightthickness=0)
        self.lb.pack(fill="y", expand=True)
        for i, (title, _t) in enumerate(self.secs):
            self.lb.insert("end", "%d. %s" % (i + 1, title))
        right = tk.Frame(self, bg=BG)
        right.pack(side="left", fill="both", expand=True, padx=(4, 10), pady=10)
        sb = tk.Scrollbar(right)
        sb.pack(side="right", fill="y")
        self.txt = tk.Text(right, bg=PANEL, fg="#e8d9b0", font=("Consolas", 10), wrap="word", padx=12, pady=10,
                           yscrollcommand=sb.set, relief="flat", highlightthickness=0, spacing3=2)
        self.txt.pack(side="left", fill="both", expand=True)
        sb.configure(command=self.txt.yview)
        self.txt.tag_configure("h", foreground=AMBER, font=("Consolas", 14, "bold"), spacing3=8)
        self.lb.bind("<<ListboxSelect>>", lambda e: self._show(self.lb.curselection()))
        self.select(section)

    def _show(self, sel):
        if not sel:
            return
        title, body = self.secs[sel[0]]
        self.txt.configure(state="normal")
        self.txt.delete("1.0", "end")
        self.txt.insert("end", title + "\n", "h")
        self.txt.insert("end", body)
        self.txt.configure(state="disabled")
        self.txt.yview_moveto(0)

    def select(self, i):
        i = max(0, min(i, len(self.secs) - 1))
        self.lb.selection_clear(0, "end")
        self.lb.selection_set(i)
        self.lb.see(i)
        self._show((i,))


HID_TXT = {
    "IT": {"title": "Diagnostica HID", "dev": "Dispositivo", "refresh": "AGGIORNA", "start": "AVVIA", "stop": "STOP",
           "copy": "COPIA LOG", "clear": "PULISCI", "only": "Mostra solo le variazioni",
           "help": "Scegli il microfono (o il pulsante), premi AVVIA, poi tocca/premi i suoi comandi uno alla volta.\n"
                   "Ogni riga e' un rapporto HID ricevuto. Alla fine premi COPIA LOG e incolla il testo in chat.",
           "nolib": "Libreria HID non installata. Dal prompt dei comandi:  python -m pip install hidapi",
           "none": "Nessun dispositivo HID trovato.", "run": "In ascolto su %d interfacce...", "off": "Fermo",
           "fail": "Impossibile aprire", "copied": "Log copiato negli appunti"},
    "EN": {"title": "HID diagnostics", "dev": "Device", "refresh": "REFRESH", "start": "START", "stop": "STOP",
           "copy": "COPY LOG", "clear": "CLEAR", "only": "Show changes only",
           "help": "Choose the microphone (or button), press START, then touch/press its controls one at a time.\n"
                   "Each line is a received HID report. At the end press COPY LOG and paste the text in the chat.",
           "nolib": "HID library not installed. From the command prompt:  python -m pip install hidapi",
           "none": "No HID device found.", "run": "Listening on %d interfaces...", "off": "Stopped",
           "fail": "Cannot open", "copied": "Log copied to clipboard"},
}


class HidDiagWindow(tk.Toplevel):
    """Finestra di diagnostica: mostra i rapporti HID grezzi di un dispositivo (es. il tocco del microfono)."""

    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.t = HID_TXT.get(app.lang, HID_TXT["IT"])
        self.configure(bg=BG)
        self.title(self.t["title"])
        self.geometry("760x500+%d+%d" % (app.root.winfo_rootx() + 60, app.root.winfo_rooty() + 40))
        self.transient(app.root)
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.q = queue.Queue()
        self.threads = []
        self.stop_ev = threading.Event()
        self.last = {}
        self.t0 = time.time()
        self.devs = {}
        tk.Label(self, text=self.t["help"], bg=BG, fg="#9a8458", font=FONT, justify="left", anchor="w").pack(
            fill="x", padx=12, pady=(10, 4))
        top = tk.Frame(self, bg=BG)
        top.pack(fill="x", padx=12, pady=4)
        tk.Label(top, text=self.t["dev"], bg=BG, fg=AMBER, font=FONT).pack(side="left")
        self.cb = ttk.Combobox(top, state="readonly", width=58)
        self.cb.pack(side="left", padx=6)
        self._btn(top, "refresh", self._refresh).pack(side="left", padx=2)
        bar = tk.Frame(self, bg=BG)
        bar.pack(fill="x", padx=12, pady=4)
        self.b_run = self._btn(bar, "start", self._toggle)
        self.b_run.pack(side="left")
        self._btn(bar, "copy", self._copy).pack(side="left", padx=6)
        self._btn(bar, "clear", self._clear).pack(side="left")
        self.var_only = tk.IntVar(value=1)
        tk.Checkbutton(bar, text=self.t["only"], variable=self.var_only, bg=BG, fg=AMBER, selectcolor=PANEL,
                       activebackground=BG, activeforeground=AMBER, font=FONT).pack(side="left", padx=14)
        self.lbl = tk.Label(self, text=self.t["off"], bg=BG, fg="#9a8458", font=FONT_B, anchor="w")
        self.lbl.pack(fill="x", padx=12)
        fr = tk.Frame(self, bg=BG)
        fr.pack(fill="both", expand=True, padx=12, pady=(4, 12))
        sb = tk.Scrollbar(fr)
        sb.pack(side="right", fill="y")
        self.txt = tk.Text(fr, bg=PANEL, fg="#e8d9b0", font=("Consolas", 9), wrap="none", yscrollcommand=sb.set,
                           relief="flat", highlightthickness=0)
        self.txt.pack(side="left", fill="both", expand=True)
        sb.configure(command=self.txt.yview)
        self._refresh()
        self._pump()

    def _btn(self, parent, key, cmd):
        return tk.Button(parent, text=self.t[key], command=cmd, bg="#3a2e1c", fg=AMBER, activebackground=DIM,
                         activeforeground="#000", font=FONT_B, relief="raised", bd=2)

    def _log(self, text):
        self.txt.insert("end", text + "\n")
        self.txt.see("end")

    def _refresh(self):
        self.devs = {}
        try:
            import hid
            infos = hid.enumerate()
        except Exception as e:
            self._log(self.t["nolib"] + "  (%s)" % e)
            self.cb["values"] = []
            return
        for d in infos:
            key = (d.get("vendor_id", 0), d.get("product_id", 0))
            name = "%04X:%04X  %s %s" % (key[0], key[1], d.get("manufacturer_string") or "",
                                       d.get("product_string") or "")
            self.devs.setdefault(name.strip(), []).append(d)
        names = sorted(self.devs, key=lambda n: (0 if ("hyper" in n.lower() or "quadcast" in n.lower()) else 1, n))
        self.cb["values"] = names
        if names:
            self.cb.set(names[0])
        else:
            self._log(self.t["none"])

    def _toggle(self):
        if self.threads:
            self._stop()
        else:
            self._start()

    def _start(self):
        infos = self.devs.get(self.cb.get(), [])
        if not infos:
            return
        import hid
        self.stop_ev.clear()
        self.last = {}
        self.t0 = time.time()
        opened = 0
        for d in infos:
            tag = "if%s up=%04X u=%04X" % (d.get("interface_number"), d.get("usage_page", 0), d.get("usage", 0))
            try:
                dev = hid.device()
                dev.open_path(d["path"])
                dev.set_nonblocking(1)
            except Exception as e:
                self._log("%s: %s  [%s]" % (self.t["fail"], tag, e))
                continue
            opened += 1
            self._log("OK  " + tag)
            th = threading.Thread(target=self._reader, args=(dev, tag), daemon=True)
            th.start()
            self.threads.append(th)
        if opened:
            self.b_run.configure(text=self.t["stop"])
            self.lbl.configure(text=self.t["run"] % opened, fg="#5cff5c")

    def _reader(self, dev, tag):
        try:
            while not self.stop_ev.is_set():
                data = dev.read(64)
                if data:
                    self.q.put((time.time() - self.t0, tag, bytes(data)))
                else:
                    time.sleep(0.005)
        except Exception as e:
            self.q.put((time.time() - self.t0, tag, "errore: %s" % e))
        finally:
            try:
                dev.close()
            except Exception:
                pass

    def _stop(self):
        self.stop_ev.set()
        self.threads = []
        self.b_run.configure(text=self.t["start"])
        self.lbl.configure(text=self.t["off"], fg="#9a8458")

    def _pump(self):
        try:
            for _ in range(200):
                ts, tag, data = self.q.get_nowait()
                if isinstance(data, str):
                    self._log("%8.3f  %s  %s" % (ts, tag, data))
                    continue
                if self.var_only.get() and self.last.get(tag) == data:
                    continue
                self.last[tag] = data
                self._log("%8.3f  %s  len=%d  %s" % (ts, tag, len(data), " ".join("%02X" % b for b in data)))
        except queue.Empty:
            pass
        except tk.TclError:
            return
        self.after(50, self._pump)

    def _copy(self):
        self.clipboard_clear()
        self.clipboard_append(self.txt.get("1.0", "end"))
        self.lbl.configure(text=self.t["copied"], fg=AMBER)

    def _clear(self):
        self.txt.delete("1.0", "end")

    def _close(self):
        self.stop_ev.set()
        self.destroy()


class SetupWizard(tk.Toplevel):
    """Procedura guidata: audio, CAT, PTT, livello microfono. Lavora sui controlli dell'app."""
    N = 6

    def __init__(self, app):
        super().__init__(app.root)
        self.app = app
        self.configure(bg=BG)
        self.resizable(False, False)
        self.transient(app.root)
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.step = 0
        self.t = WIZ_TXT.get(app.lang, WIZ_TXT["IT"])
        self.title(self.t["title"])
        self.head = tk.Label(self, bg=BG, fg=AMBER, font=("Consolas", 13, "bold"), anchor="w")
        self.head.pack(fill="x", padx=14, pady=(12, 0))
        self.sub = tk.Label(self, bg=BG, fg="#9a8458", font=FONT, anchor="w")
        self.sub.pack(fill="x", padx=14)
        self.body = tk.Frame(self, bg=PANEL, width=560, height=300)
        self.body.pack(fill="both", expand=True, padx=14, pady=10)
        self.body.pack_propagate(False)
        bf = tk.Frame(self, bg=BG)
        bf.pack(fill="x", padx=14, pady=(0, 12))
        self.b_cancel = self._btn(bf, "cancel", self.destroy)
        self.b_cancel.pack(side="left")
        self.b_next = self._btn(bf, "next", self._next)
        self.b_next.pack(side="right")
        self.b_back = self._btn(bf, "back", self._back)
        self.b_back.pack(side="right", padx=6)
        self._job = None
        self.vars = {}
        self._show()
        self.geometry("+%d+%d" % (app.root.winfo_rootx() + 60, app.root.winfo_rooty() + 40))
        self.lift()
        self.focus_force()

    def _btn(self, parent, key, cmd, width=16):
        return tk.Button(parent, text=self.t[key], command=cmd, width=width, bg="#3a2e1c", fg=AMBER,
                         activebackground=DIM, activeforeground="#000", font=FONT_B, relief="raised", bd=2)

    def _lbl(self, parent, text, **kw):
        return tk.Label(parent, text=text, bg=PANEL, fg=AMBER, font=FONT, anchor="w", **kw)

    def _combo(self, parent, values, current, width=46):
        cb = ttk.Combobox(parent, values=list(values), state="readonly", width=width)
        cb.set(current)
        return cb

    # --- navigazione
    def _clear(self):
        if self._job is not None:
            self.after_cancel(self._job)
            self._job = None
        for w in self.body.winfo_children():
            w.destroy()

    def _show(self):
        self._clear()
        t, a = self.t, self.app
        self.head.configure(text=t["h%d" % self.step])
        self.sub.configure(text=t["step"] % (self.step + 1, self.N))
        self.b_back.configure(state="normal" if self.step > 0 else "disabled")
        self.b_next.configure(text=t["finish"] if self.step == self.N - 1 else t["next"])
        b = self.body
        b.columnconfigure(1, weight=1)
        txt = lambda key, r: self._lbl(b, t[key], justify="left", wraplength=520).grid(
            row=r, column=0, columnspan=3, sticky="w", padx=12, pady=(10, 4))
        if self.step == 0:
            txt("t0", 0)
            self._lbl(b, t["lang"]).grid(row=1, column=0, sticky="w", padx=12, pady=10)
            cb = self._combo(b, ["IT", "EN"], a.lang, 8)
            cb.grid(row=1, column=1, sticky="w")
            cb.bind("<<ComboboxSelected>>", lambda e: self._set_lang(cb.get()))
        elif self.step == 1:
            txt("t1", 0)
            self.wcb = {}
            for r, (key, src) in enumerate((("mic", a.cb_in), ("radio_out", a.cb_out), ("monitor", a.cb_mon))):
                self._lbl(b, t[key]).grid(row=1 + r, column=0, sticky="w", padx=12, pady=6)
                cb = self._combo(b, src["values"], src.get())
                cb.grid(row=1 + r, column=1, sticky="ew", padx=4)
                self.wcb[key] = (cb, src)
            tk.Button(b, text=t["refresh"], command=self._refresh_dev, bg="#3a2e1c", fg=AMBER, font=FONT_B,
                      relief="raised", bd=2).grid(row=4, column=0, columnspan=2, pady=12)
        elif self.step == 2:
            txt("t2", 0)
            self.wcat = {}
            rows = (("cat_mode", a.cb_catmode), ("rig", a.cb_rig), ("port", a.cb_port), ("baud", a.cb_baud),
                    ("proto", a.cb_proto))
            for r, (key, src) in enumerate(rows):
                self._lbl(b, t[key]).grid(row=1 + r, column=0, sticky="w", padx=12, pady=3)
                cb = self._combo(b, src["values"], src.get(), 22)
                cb.grid(row=1 + r, column=1, sticky="w", padx=4)
                self.wcat[key] = (cb, src)
            self._lbl(b, t["civ"]).grid(row=6, column=0, sticky="w", padx=12, pady=3)
            self.var_civ = tk.StringVar(value=a.var_civ.get())
            tk.Entry(b, textvariable=self.var_civ, width=10, bg=BG, fg=AMBER, insertbackground=AMBER,
                     font=FONT).grid(row=6, column=1, sticky="w", padx=4)
            tk.Button(b, text=t["test"], command=self._test_cat, bg="#3a2e1c", fg=AMBER, font=FONT_B,
                      relief="raised", bd=2).grid(row=1, column=2, rowspan=2, padx=12)
            self.cat_st = tk.Label(b, bg=PANEL, fg="#9a8458", font=FONT_B, anchor="w")
            self.cat_st.grid(row=7, column=0, columnspan=3, sticky="w", padx=12, pady=8)
            self._poll_cat()
        elif self.step == 3:
            txt("t3", 0)
            self._lbl(b, t["hotkey"]).grid(row=1, column=0, sticky="w", padx=12, pady=8)
            self.cb_hk = self._combo(b, HOTKEYS, a.cb_hk.get(), 10)
            self.cb_hk.grid(row=1, column=1, sticky="w")
            self.vars["latch"] = tk.IntVar(value=a.var_latch.get())
            self.vars["vox"] = tk.IntVar(value=a.var_vox.get())
            for r, k in ((2, "latch"), (3, "vox")):
                tk.Checkbutton(b, text=t[k], variable=self.vars[k], bg=PANEL, fg=AMBER, selectcolor=BG,
                               activebackground=PANEL, activeforeground=AMBER, font=FONT).grid(
                    row=r, column=0, columnspan=3, sticky="w", padx=12, pady=4)
        elif self.step == 4:
            txt("t4", 0)
            self._lbl(b, t["miclvl"]).grid(row=1, column=0, sticky="w", padx=12, pady=8)
            k = a.sc_mic
            self.sc = tk.Scale(b, from_=k.lo, to=k.hi, orient="horizontal", length=280, resolution=1,
                               bg=PANEL, fg=AMBER, troughcolor=BG, highlightthickness=0,
                               command=self._mic_changed)
            self.sc.set(k.get())
            self.sc.grid(row=1, column=1, sticky="w")
            self._lbl(b, t["level"]).grid(row=2, column=0, sticky="w", padx=12, pady=10)
            self.pb = ttk.Progressbar(b, length=280, maximum=60, mode="determinate")
            self.pb.grid(row=2, column=1, sticky="w")
            self.lv = tk.Label(b, bg=PANEL, fg=AMBER, font=FONT_B, width=10)
            self.lv.grid(row=2, column=2)
            self._poll_level()
        else:
            txt("t5", 0)

    def _set_lang(self, lang):
        self.app.cb_lang.set(lang)
        self.app.on_lang()
        self.t = WIZ_TXT.get(lang, WIZ_TXT["IT"])
        self.title(self.t["title"])
        self.b_cancel.configure(text=self.t["cancel"])
        self.b_back.configure(text=self.t["back"])
        self._show()

    def _refresh_dev(self):
        self.app._rescan_devices()
        self._show()

    def _mic_changed(self, v):
        self.app.sc_mic.set(float(v))
        self.app.on_params()

    def _poll_level(self):
        try:
            lv = self.app.engine.level_db if self.app.engine.running else -60.0
            self.pb["value"] = max(0.0, min(60.0, lv + 60.0))
            self.lv.configure(text="%.0f dB" % lv)
            self._job = self.after(60, self._poll_level)
        except tk.TclError:
            pass

    def _apply_cat_widgets(self):
        for cb, src in self.wcat.values():
            src.set(cb.get())
        self.app.var_civ.set(self.var_civ.get())
        self.app._update_cat_widgets()

    def _test_cat(self):
        self._apply_cat_widgets()
        self.app.apply_cat()
        self.cat_st.configure(text=self.t["st_wait"], fg="#9a8458")

    def _poll_cat(self):
        try:
            r = self.app.radio
            if self.app.cb_catmode.get() == "OFF":
                self.cat_st.configure(text=self.t["st_off"], fg="#9a8458")
            elif r.connected and r.freq:
                hz = r.freq
                self.cat_st.configure(text=self.t["st_ok"] % ("%d.%03d.%03d" % (hz // 1000000, (hz // 1000) % 1000, hz % 1000), r.mode),
                                      fg="#5cff5c")
            elif self.cat_st.cget("text") != self.t["st_wait"]:
                self.cat_st.configure(text=self.t["st_no"], fg="#ff7a5c")
            self._job = self.after(400, self._poll_cat)
        except tk.TclError:
            pass

    def _commit(self):
        a = self.app
        if self.step == 1:
            for cb, src in self.wcb.values():
                src.set(cb.get())
            a.on_audio_change()
        elif self.step == 2:
            self._apply_cat_widgets()
            a.apply_cat()
        elif self.step == 3:
            a.cb_hk.set(self.cb_hk.get())
            a._bind_hotkey()
            a.var_latch.set(self.vars["latch"].get())
            a.on_latch()
            a.var_vox.set(self.vars["vox"].get())
            a.on_vox()

    def _back(self):
        if self.step > 0:
            self._commit()
            self.step -= 1
            self._show()

    def _next(self):
        self._commit()
        if self.step < self.N - 1:
            self.step += 1
            self._show()
        else:
            self.app._save_config()
            self.app.set_status("set_saved")
            self.destroy()


class RadioCATController(threading.Thread):
    def __init__(self):
        super().__init__(daemon=True)
        self.cmd_q = queue.Queue()
        self.msg_q = queue.Queue()
        self.freq = 0
        self.freq_b = 0     # frequenza del VFO B (0 = non disponibile)
        self._pollcount = 0
        self.mode = "---"
        self.connected = False
        self.online = False       # la radio risponde davvero (non basta la porta aperta)
        self.link = "off"         # off | connecting | online | offline  (per il display)
        self._conn_t = 0.0
        self._seen = False
        self.cfg = {"mode": "OFF"}
        self._ser = None
        self._rig = None
        self._omni = None
        self._miss = 0
        self._warned = False
        self.s_level = None      # S-meter normalizzato 0..1
        self.alc_level = None    # ALC normalizzato 0..1
        self._tx = False
        self.raw = {"s": "-", "a": "-"}   # ultima lettura grezza (diagnostica)
        self._pending = None
        self._pending_t = 0.0
        self._meter_miss = 0
        self._meter_fail = 0
        self._ev_ok = False
        self._yaesu = None       # True se la radio parla il dialetto Yaesu (TX0; e FA a 9 cifre)

    # --- API chiamata dalla GUI
    CONNECT_GRACE = 8.0      # secondi di tolleranza dopo l'apertura prima di dichiarare "non connesso"

    def configure(self, cfg, restart_omnirig=False):
        if cfg.get("mode") in ("OMNIRIG", "DIRECT"):
            self.link = "connecting"
            self._conn_t = time.time()
        else:
            self.link = "off"
        self.cmd_q.put(("cfgr" if restart_omnirig else "cfg", dict(cfg)))

    def set_ptt(self, state):
        self.cmd_q.put(("ptt", bool(state)))

    def shutdown(self):
        self.cmd_q.put(("quit", None))

    def _msg(self, kind, key, detail=""):
        if getattr(self, "_quiet", False):
            return
        self.msg_q.put((kind, key, detail))

    # --- thread
    def run(self):
        com_init = False
        if pythoncom is not None:
            try:
                pythoncom.CoInitialize()
                com_init = True
            except Exception:
                com_init = False
        next_poll = 0.0
        next_meter = 0.0
        try:
            while True:
                if pythoncom is not None and self.cfg.get("mode") == "OMNIRIG":
                    try:
                        pythoncom.PumpWaitingMessages()
                    except Exception:
                        pass
                try:
                    cmd, arg = self.cmd_q.get(timeout=0.1)
                except queue.Empty:
                    cmd, arg = None, None
                if cmd == "quit":
                    break
                if cmd in ("cfg", "cfgr"):
                    self._close()
                    self.cfg = arg
                    if cmd == "cfgr" and arg.get("mode") == "OMNIRIG":
                        self._restart_omnirig()
                    self._open()
                elif cmd == "ptt":
                    self._ptt(arg)
                if self.cfg.get("mode") in ("OMNIRIG", "DIRECT") and self.link == "offline":
                    self._auto_reconnect()
                elif self.link == "online":
                    self._off_since = 0.0
                if self.connected and time.time() >= next_poll:
                    next_poll = time.time() + 0.3
                    self._poll()
                if self.connected and time.time() >= next_meter:
                    next_meter = time.time() + 0.2
                    self._poll_meters()
        finally:
            try:
                self._ptt(False)
            except Exception:
                pass
            self._close()
            if com_init:
                try:
                    pythoncom.CoUninitialize()
                except Exception:
                    pass

    # --- apertura / chiusura
    def _open(self):
        mode = self.cfg.get("mode", "OFF")
        self._miss = 0
        self._warned = False
        self._last_status = None
        self._pending = None
        self._meter_miss = 0
        self._meter_fail = 0
        self.s_level = None
        self.alc_level = None
        if mode in ("OMNIRIG", "DIRECT"):
            self.link = "connecting"
            self._conn_t = time.time()
        else:
            self.link = "off"
        if mode == "OFF":
            self._msg("info", "cat_off")
            return
        if mode == "OMNIRIG":
            if win32com is None:
                self._msg("error", "omni_missing", globals().get("PYWIN_ERROR", "pywin32"))
                self.link = "offline"
                return
            try:
                self._omni = self._omni_connect()
                num = 2 if int(self.cfg.get("rig", 1)) == 2 else 1
                self._rig = self._omni.Rig2 if num == 2 else self._omni.Rig1
                self.connected = True
                self._conn_t = time.time()
                try:
                    st = str(self._rig.StatusStr)
                except Exception:
                    st = ""
                self._msg("info", "omni_ok", ("Rig %d - %s" % (num, st)).strip(" -"))
            except Exception as e:
                self._omni = None
                self._rig = None
                log_error("OmniRig: %s" % e)
                self._msg("error", "omni_missing", str(e)[:400])
                self.link = "offline"
            return
        if mode == "DIRECT":
            if serial is None:
                self._msg("error", "no_serial")
                self.link = "offline"
                return
            port = self.cfg.get("port", "")
            if not port:
                self._msg("error", "no_port")
                self.link = "offline"
                return
            try:
                s = serial.Serial()
                s.port = port
                s.baudrate = int(self.cfg.get("baud", 9600))
                s.timeout = 0.25
                s.write_timeout = 1.0
                s.dtr = False
                s.rts = False
                s.open()
                self._ser = s
                self._yaesu = None
                if not self._is_icom():
                    self._kw_probe(s)
                self.connected = True
                self._conn_t = time.time()      # la tolleranza riparte dopo la ricerca di baud e RTS
                self._msg("info", "com_ok", "%s @ %s%s" % (port, s.baudrate,
                                                           " RTS" if s.rts else ""))
            except Exception as e:
                self._ser = None
                self._msg("error", "com_busy", "%s: %s" % (port, str(e)[:80]))
                self.link = "offline"

    def _kw_probe(self, s):
        """Trova baud e RTS con cui la radio (Kenwood/Yaesu) risponde a FA; e ne riconosce il tipo.

        Prima prova senza RTS su tutte le velocita', poi con RTS attivo (l'FT-991A con menu
        CAT RTS = ENABLE, di fabbrica, risponde solo con RTS alto). Se nulla risponde, lascia
        le impostazioni scelte dall'utente."""
        try:
            base = int(self.cfg.get("baud", 9600))
        except Exception:
            base = 9600
        order = [base] + [b for b in (38400, 9600, 4800, 19200, 115200) if b != base]
        for rts in (False, True):
            for baud in order:
                try:
                    s.baudrate = baud
                    s.rts = rts
                    s.dtr = False
                    time.sleep(0.04)
                    s.reset_input_buffer()
                    s.write(b"FA;")
                    r = s.read_until(b";")
                except Exception:
                    continue
                if r.endswith(b";") and (r.startswith(b"FA") or r.startswith(b"?")):
                    self._detect_style(s)
                    return True
        try:
            s.baudrate = base
            s.rts = False
        except Exception:
            pass
        return False

    def _detect_style(self, s):
        """ID; risponde con 4 cifre sulle Yaesu (es. ID0670;) e con 3 sulle Kenwood."""
        try:
            s.reset_input_buffer()
            s.write(b"ID;")
            r = s.read_until(b";").decode("ascii", errors="ignore").strip()
            if r.startswith("ID") and r[2:-1].isdigit():
                self._yaesu = (len(r[2:-1]) == 4)
        except Exception:
            pass

    def _omni_connect(self):
        """Prova piu metodi COM; se falliscono tutti, riporta ogni errore."""
        _OmniEvents.owner = self
        self._ev_ok = False
        attempts = (
            ("events", lambda: win32com.client.DispatchWithEvents("OmniRig.OmniRigX", _OmniEvents)),
            ("Dispatch", lambda: win32com.client.Dispatch("OmniRig.OmniRigX")),
            ("dynamic", lambda: win32com.client.dynamic.Dispatch("OmniRig.OmniRigX")),
            ("gencache", lambda: win32com.client.gencache.EnsureDispatch("OmniRig.OmniRigX")),
            ("DispatchEx", lambda: win32com.client.DispatchEx("OmniRig.OmniRigX")),
        )
        errors = []
        for name, fn in attempts:
            try:
                obj = fn()
                self._ev_ok = (name == "events")
                return obj
            except Exception as e:
                errors.append("%s: %s" % (name, e))
        bits = 64 if sys.maxsize > 2 ** 32 else 32
        raise RuntimeError("Python %d-bit | %s" % (bits, " | ".join(errors)))

    def _ok(self):
        self.online = True
        self.link = "online"

    def _restart_omnirig(self):
        """Chiude OmniRig.exe: al prossimo collegamento COM riparte da solo e riapre le porte."""
        if not sys.platform.startswith("win"):
            return
        try:
            subprocess.run(["taskkill", "/F", "/IM", "OmniRig.exe"], capture_output=True,
                           timeout=5, creationflags=0x08000000)
            time.sleep(1.5)
        except Exception:
            pass

    def _auto_reconnect(self):
        """Radio spenta/riaccesa: ogni 4 s riapre il collegamento (porta COM o OmniRig).
        Non riavvia mai OmniRig da solo: succede solo al cambio RIG 1/RIG 2."""
        now = time.time()
        if not getattr(self, "_off_since", 0.0):
            self._off_since = now
            self._next_retry = now + 4.0
            return
        if now < getattr(self, "_next_retry", 0.0):
            return
        self._next_retry = now + 4.0
        mode = self.cfg.get("mode")
        self._quiet = True
        try:
            self._close()
            self._open()
        finally:
            self._quiet = False
        if self.link != "online":
            self.link = "offline"      # niente CONNESSIONE lampeggiante a ogni tentativo

    def _lose(self):
        """Nessuna risposta: se era collegata, o la tolleranza di connessione e' finita, diventa NON CONNESSO."""
        if self.link == "online" or time.time() - self._conn_t > self.CONNECT_GRACE:
            self._go_offline()
            self.link = "offline"

    def _go_offline(self):
        """Radio non raggiungibile: azzera frequenze, modo e meter cosi' il display non mostra dati vecchi."""
        self.online = False
        self.freq = 0
        self.freq_b = 0
        self.mode = "---"
        self.s_level = None
        self.alc_level = None

    def _close(self):
        self.connected = False
        self.online = False
        self._seen = False
        self.freq = 0
        self.freq_b = 0
        self.mode = "---"
        self.s_level = None
        self.alc_level = None
        self._pending = None
        if self._ser is not None:
            try:
                self._ser.close()
            except Exception:
                pass
            self._ser = None
        self._rig = None
        self._omni = None

    # --- helper protocolli
    def _is_icom(self):
        return self.cfg.get("protocol", "KENWOOD_YAESU") == "ICOM CI-V"

    def _civ_addr(self):
        try:
            return int(str(self.cfg.get("civ", "94")), 16) & 0xFF
        except Exception:
            return 0x94

    def _kw_query(self, cmd):
        self._ser.reset_input_buffer()
        self._ser.write(cmd.encode("ascii"))
        return self._ser.read_until(b";").decode("ascii", errors="ignore").strip()

    def _civ_query(self, cmd_bytes, expect):
        addr = self._civ_addr()
        frame = bytes([0xFE, 0xFE, addr, 0xE0]) + bytes(cmd_bytes) + bytes([0xFD])
        self._ser.reset_input_buffer()
        self._ser.write(frame)
        for _ in range(4):
            r = self._ser.read_until(b"\xfd")
            if len(r) >= 6 and r[0] == 0xFE and r[1] == 0xFE and r[2] == 0xE0 \
                    and r[3] == addr and r[4] == expect:
                return r[5:-1]
            if not r:
                break
        return None

    # --- polling
    def _poll(self):
        mode = self.cfg.get("mode")
        self._pollcount += 1
        try:
            if mode == "OMNIRIG" and self._rig is not None:
                st = str(self._rig.StatusStr)
                online = st.strip().lower() == "on-line"
                if st != getattr(self, "_last_status", None):
                    self._last_status = st
                    num = 2 if int(self.cfg.get("rig", 1)) == 2 else 1
                    self._msg("info" if online else "error", "omni_ok",
                              "Rig %d - %s" % (num, st))
                if not online:
                    self._lose()
                    return
                self._ok()
                f = int(self._rig.Freq)
                m = int(self._rig.Mode)
                self.freq = f
                self.mode = OMNI_MODES.get(m, "---")
                try:
                    self.freq_b = int(self._rig.FreqB)
                except Exception:
                    self.freq_b = 0
            elif mode == "DIRECT" and self._ser is not None:
                got = False
                if self._is_icom():
                    d = self._civ_query([0x03], 0x03)
                    if d and len(d) >= 5:
                        hz = 0
                        for i, b in enumerate(d[:5]):
                            hz += ((b >> 4) * 10 + (b & 0x0F)) * (100 ** i)
                        self.freq = hz
                        got = True
                    d = self._civ_query([0x04], 0x04)
                    if d:
                        self.mode = ICOM_MODES.get(d[0], "---")
                        got = True
                    if self._pollcount % 3 == 0:   # VFO B (comando 25 01): letto ogni tanto per non appesantire il bus
                        d = self._civ_query([0x25, 0x01], 0x25)
                        if d and len(d) >= 6:
                            self.freq_b = sum(((b >> 4) * 10 + (b & 0x0F)) * (100 ** i)
                                              for i, b in enumerate(d[1:6]))
                else:
                    r = self._kw_query("FA;")
                    if r.startswith("FA") and r.endswith(";") and r[2:-1].isdigit():
                        self.freq = int(r[2:-1])
                        if self._yaesu is None and len(r[2:-1]) in (9, 11):
                            self._yaesu = (len(r[2:-1]) == 9)
                        got = True
                    r = self._kw_query("MD;")
                    if r.startswith("MD") and r.endswith(";") and len(r) >= 4:
                        self.mode = KW_MODES.get(r[-2].upper(), "---")
                        got = True
                    if self._pollcount % 3 == 0:   # VFO B (FB;): letto ogni tanto per non appesantire la seriale
                        r = self._kw_query("FB;")
                        if r.startswith("FB") and r.endswith(";") and r[2:-1].isdigit():
                            self.freq_b = int(r[2:-1])
                if got:
                    self._miss = 0
                    self._seen = True
                    self._ok()
                    self._warned = False
                else:
                    self._miss += 1
                    if self._miss >= 3:
                        self._lose()
                    if self._miss >= 10 and not self._warned:
                        self._warned = True
                        self._msg("error", "no_reply")
        except Exception as e:
            self._miss += 1
            if mode == "OMNIRIG" or self._miss >= 3:
                self._lose()
            if not self._warned:
                self._warned = True
                self._msg("error", "cat_err", str(e)[:80])

    # --- lettura meter (S-meter in RX, ALC in TX)
    def _full_scale(self, kind, default):
        """Valore grezzo corrispondente al fondo scala (per l'ALC e' regolabile)."""
        if kind == "a":
            try:
                v = float(str(self.cfg.get("alc_full", "")).strip())
                if v > 0:
                    return v
            except ValueError:
                pass
        return default

    def _alc_bytes(self):
        c = str(self.cfg.get("alc_cmd") or "RM4;").strip()
        if not c.endswith(";"):
            c += ";"
        return c.encode("ascii", errors="ignore")

    def _meter_cmd(self, kind):
        if self._is_icom():
            sub = 0x02 if kind == "s" else 0x13
            return bytes([0xFE, 0xFE, self._civ_addr(), 0xE0, 0x15, sub, 0xFD])
        return METER_S_CMD if kind == "s" else self._alc_bytes()

    def _parse_meter(self, kind, raw):
        """Restituisce il livello normalizzato 0..1 oppure None."""
        if not raw:
            return None
        if self._is_icom():
            sub = 0x02 if kind == "s" else 0x13
            pat = bytes([0xFE, 0xFE, 0xE0, self._civ_addr(), 0x15, sub])
            i = raw.find(pat)
            if i < 0 or len(raw) < i + 8:
                return None
            d1, d2 = raw[i + 6], raw[i + 7]
            v = ((d1 >> 4) * 10 + (d1 & 15)) * 100 + (d2 >> 4) * 10 + (d2 & 15)
            self.raw[kind] = str(v)
            return min(max(v / self._full_scale(kind, 255.0), 0.0), 1.0)
        text = raw.decode("ascii", errors="ignore")
        head = (METER_S_CMD if kind == "s" else self._alc_bytes())[:3].decode("ascii", errors="ignore")
        i = text.find(head)
        if i < 0:
            return None
        digits = text[i + 3:].split(";")[0].strip()
        if not digits.isdigit():
            return None
        if len(digits) >= 6:
            digits = digits[:3]  # Yaesu FTDX101/FT-991: valore a 3 cifre + campo fisso 000
        self.raw[kind] = "%s=%d" % (text[i:i + 3], int(digits))
        auto = 30.0 if len(digits) >= 4 else 255.0  # Kenwood: 4 cifre (0-30), Yaesu: 3 cifre (0-255)
        return min(max(int(digits) / self._full_scale(kind, auto), 0.0), 1.0)

    def _store_meter(self, kind, val):
        if val is None:
            self._meter_miss += 1
            if self._meter_miss >= 8:
                if kind == "s":
                    self.s_level = None
                else:
                    self.alc_level = None
            return
        self._meter_miss = 0
        self._meter_fail = 0
        if kind == "s":
            self.s_level = val
        else:
            self.alc_level = val

    def _poll_meters(self):
        mode = self.cfg.get("mode")
        kind = "a" if self._tx else "s"
        try:
            if mode == "DIRECT" and self._ser is not None:
                self._ser.reset_input_buffer()
                self._ser.write(self._meter_cmd(kind))
                raw = b""
                if self._is_icom():
                    for _ in range(3):
                        raw += self._ser.read_until(b"\xfd")
                        if self._parse_meter(kind, raw) is not None:
                            break
                else:
                    raw = self._ser.read_until(b";")
                self._store_meter(kind, self._parse_meter(kind, raw))
            elif mode == "OMNIRIG" and self._rig is not None and self._ev_ok and self.online:
                now = time.time()
                if self._pending is not None:
                    if now - self._pending_t < 0.8:
                        return
                    self._store_meter(self._pending, None)
                self._pending = kind
                self._pending_t = now
                cmd = self._meter_cmd(kind)
                if self._is_icom():
                    self._rig.SendCustomCommand(cmd, 0, b"\xfd")
                else:
                    self._rig.SendCustomCommand(cmd.decode("ascii"), 0, ";")
        except Exception as e:
            self._pending = None
            self._meter_fail += 1
            if self._meter_fail == 5:
                log_error("Meter CAT: %s" % e)
                if mode == "OMNIRIG":
                    self._ev_ok = False

    def _on_custom_reply(self, rig_no, command, reply):
        """Chiamata dall'evento CustomReply di OmniRig."""
        if int(rig_no) != (2 if int(self.cfg.get("rig", 1)) == 2 else 1):
            return
        kind, self._pending = self._pending, None
        if kind is None:
            return
        self._store_meter(kind, self._parse_meter(kind, _to_bytes(reply)))

    # --- PTT
    def _ptt(self, state):
        self._tx = bool(state)
        mode = self.cfg.get("mode")
        if not self.connected:
            return
        try:
            if mode == "OMNIRIG" and self._rig is not None:
                self._rig.Tx = OMNI_PM_TX if state else OMNI_PM_RX
            elif mode == "DIRECT" and self._ser is not None:
                if self._is_icom():
                    frame = bytes([0xFE, 0xFE, self._civ_addr(), 0xE0, 0x1C, 0x00,
                                   0x01 if state else 0x00, 0xFD])
                    self._ser.write(frame)
                    self._ser.read_until(b"\xfd")
                    self._ser.read_until(b"\xfd")
                else:
                    self._ser.write(b"TX1;" if state else (b"TX0;" if self._yaesu else b"RX;"))
        except Exception as e:
            self._msg("error", "cat_err", str(e)[:80])


# ------------------------------------------------------------------ grafica vintage (rack hi-fi)
SIDE_H = 140
SIDE_W = 190           # larghezza della colonna destra (spettro e voice scope allineati)
FACE = "#cdc7b6"       # frontale in alluminio champagne
FACE_HI = "#e8e3d5"
FACE_LO = "#9d9786"
INK = "#26221d"        # serigrafia scura
INK_DIM = "#5b564b"
EAR = "#8a8576"        # staffe rack
EAR_HI = "#b3aea0"
RACK_BG = "#0f0d0b"
BTN_BG = "#2b2723"
BTN_FG = "#f0e4c4"
NIXIE = "#ff8c2e"
NIXIE_GLOW = "#8f3a0b"
NIXIE_OFF = "#2a140a"
WOOD_A = "#6a3d1b"
WOOD_B = "#3b200d"


def _mix(c0, c1, t):
    """Miscela due colori #rrggbb (t=0 -> c0, t=1 -> c1)."""
    a = [int(c0[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    return "#%02x%02x%02x" % tuple(int(a[k] + (b[k] - a[k]) * t) for k in range(3))


def _rpoly(x0, y0, x1, y1, r, n=6):
    """Punti di un rettangolo ad angoli arrotondati (per create_polygon)."""
    pts = []
    for cx, cy, a0 in ((x1 - r, y0 + r, -90), (x1 - r, y1 - r, 0),
                       (x0 + r, y1 - r, 90), (x0 + r, y0 + r, 180)):
        for k in range(n + 1):
            a = math.radians(a0 + 90.0 * k / n)
            pts += [cx + r * math.cos(a), cy + r * math.sin(a)]
    return pts


def _tube_poly(x0, y0, x1, y1, rb=4, n=8):
    """Sagoma di una valvola nixie: cupola in alto, base quasi squadrata."""
    r = (x1 - x0) / 2.0
    pts = []
    for k in range(n * 2 + 1):
        a = math.radians(180 + 180.0 * k / (n * 2))
        pts += [x0 + r + r * math.cos(a), y0 + r + r * math.sin(a)]
    for cx, cy, a0 in ((x1 - rb, y1 - rb, 0), (x0 + rb, y1 - rb, 90)):
        for k in range(4):
            a = math.radians(a0 + 90.0 * k / 3)
            pts += [cx + rb * math.cos(a), cy + rb * math.sin(a)]
    return pts


class WoodPanel(tk.Canvas):
    """Fianco in legno del mobile (venatura generata una volta sola)."""

    def __init__(self, master, w=20):
        super().__init__(master, width=w, height=10, bg=WOOD_B, highlightthickness=0)
        self.w = w
        self._h = 0
        rnd = random.Random(7)
        self._grain = [(rnd.random(), rnd.random(), rnd.random()) for _ in range(40)]
        self.bind("<Configure>", self._draw)

    def _draw(self, e=None):
        h = max(self.winfo_height(), 10)
        if h == self._h:
            return
        self._h = h
        self.delete("all")
        for x in range(0, self.w, 2):
            t = 0.5 + 0.5 * math.sin(x * 0.55)
            self.create_rectangle(x, 0, x + 2, h, fill=_mix(WOOD_B, WOOD_A, 0.25 + 0.55 * t), outline="")
        for gx, gy, gl in self._grain:
            x = 1 + gx * (self.w - 2)
            y = gy * h
            self.create_line(x, y, x + (gl - 0.5) * 3, y + 30 + gl * 160,
                             fill=_mix(WOOD_B, "#1c0e05", 0.6), width=1)
        self.create_line(0, 0, 0, h, fill="#8c5a2c")
        self.create_line(self.w - 1, 0, self.w - 1, h, fill="#1a0d05")


class RackEar(tk.Canvas):
    """Staffa laterale del modulo rack in alluminio spazzolato con due viti."""

    def __init__(self, master, w=24):
        super().__init__(master, width=w, height=10, bg=EAR, highlightthickness=0)
        self.w = w
        self._h = 0
        self.bind("<Configure>", self._draw)

    def _draw(self, e=None):
        h = max(self.winfo_height(), 10)
        if h == self._h:
            return
        self._h = h
        self.delete("all")
        rnd = random.Random(h)
        for y in range(0, h, 2):
            self.create_line(0, y, self.w, y, fill=_mix(EAR, EAR_HI, rnd.random() * 0.55))
        self.create_line(0, 0, 0, h, fill=EAR_HI)
        self.create_line(self.w - 1, 0, self.w - 1, h, fill="#4d493f")
        for y in (max(12, h * 0.2), min(h - 12, h * 0.8)):
            cx = self.w / 2.0
            # vite a brugola (testa cilindrica con esagono incassato)
            self.create_oval(cx - 8, y - 7, cx + 8, y + 9, fill="#35332c", outline="")           # ombra sul pannello
            self.create_oval(cx - 7, y - 7, cx + 7, y + 7, fill="#1d1c19", outline="#0a0908")    # bordo scuro
            self.create_oval(cx - 6, y - 6, cx + 6, y + 6, fill="#4a4843", outline="#2a2926")    # testa brunita
            self.create_oval(cx - 5, y - 5, cx + 4, y + 4, fill="#5b5953", outline="")           # cupola
            self.create_arc(cx - 6, y - 6, cx + 6, y + 6, start=40, extent=100, style="arc",
                            outline="#9a978d", width=1)                                            # riflesso sul bordo
            rot = math.radians((y * 11) % 60)
            hexp = []
            for k in range(6):
                t = rot + k * math.pi / 3.0
                hexp += [cx + 3.4 * math.cos(t), y + 3.4 * math.sin(t)]
            self.create_polygon(hexp, fill="#0b0a09", outline="#26241f")
            self.create_line(hexp[0], hexp[1], hexp[2], hexp[3], fill="#6f6c64")                  # smusso illuminato


class Knob(tk.Canvas):
    """Manopola rotante in alluminio zigrinato (trascina in verticale, rotella, doppio clic = default)."""
    SWEEP = 270.0
    A0 = 225.0

    LED_OFF = "#2b2a22"

    def __init__(self, master, lo, hi, command=None, fmt=None, default=None, size=58, step=1, face=FACE):
        w, h = size + 36, size + 40
        super().__init__(master, width=w, height=h, bg=face, highlightthickness=0, cursor="hand2")
        self.lo, self.hi, self.step = float(lo), float(hi), step
        self.command = command
        self.fmt = fmt or (lambda v: "%g" % v)
        self.default = float(default if default is not None else lo)
        self.value = self.default
        self.cx, self.cy, self.r = w / 2.0, size / 2.0 + 16, size / 2.0
        cx, cy, r = self.cx, self.cy, self.r
        # corona di LED attorno alla manopola: si accendono fino al valore impostato
        self.NL = 21
        self.leds = []
        for i in range(self.NL):
            a = math.radians(self.A0 - self.SWEEP * i / (self.NL - 1.0))
            lx, ly = cx + (r + 9) * math.cos(a), cy - (r + 9) * math.sin(a)
            self.create_oval(lx - 3.6, ly - 3.6, lx + 3.6, ly + 3.6, fill="#6c685d", outline="#3a372f")
            self.leds.append(self.create_oval(lx - 2.4, ly - 2.4, lx + 2.4, ly + 2.4,
                                              fill=self.LED_OFF, outline=""))
        # corpo
        self.create_oval(cx - r + 3, cy - r + 5, cx + r + 3, cy + r + 5, fill=_mix(face, "#000000", 0.35), outline="")
        self.create_oval(cx - r, cy - r, cx + r, cy + r, fill="#8d897e", outline="#3a372f", width=2)
        for i in range(48):
            a = math.radians(i * 7.5)
            self.create_line(cx + (r - 1) * math.cos(a), cy + (r - 1) * math.sin(a),
                             cx + (r - 5) * math.cos(a), cy + (r - 5) * math.sin(a),
                             fill="#5e5a50" if i % 2 else "#cfcbbf", width=1)
        rr = r - 7
        self.create_oval(cx - rr, cy - rr, cx + rr, cy + rr, fill="#d8d4c8", outline="#7a766b")
        self.create_oval(cx - rr + 4, cy - rr + 4, cx + rr - 4, cy + rr - 4, fill="#e6e3d9", outline="")
        self.create_oval(cx - rr * 0.55, cy - rr * 0.8, cx + rr * 0.1, cy - rr * 0.25, fill="#f6f4ee", outline="")
        self.pointer = self.create_line(cx, cy, cx, cy - rr, fill=INK, width=3, capstyle="round")
        self.create_oval(cx - 3, cy - 3, cx + 3, cy + 3, fill=INK, outline="")
        self.txt = self.create_text(cx, h - 8, text="", fill=INK, font=("Consolas", 9, "bold"))
        self._draw()
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<B1-Motion>", self._drag)
        self.bind("<MouseWheel>", self._wheel)
        self.bind("<Button-4>", lambda e: self._bump(1))
        self.bind("<Button-5>", lambda e: self._bump(-1))
        self.bind("<Double-Button-1>", lambda e: self._set(self.default, True))

    def _draw(self):
        f = (self.value - self.lo) / (self.hi - self.lo)
        a = math.radians(self.A0 - self.SWEEP * f)
        L = self.r - 7
        self.coords(self.pointer, self.cx + L * 0.28 * math.cos(a), self.cy - L * 0.28 * math.sin(a),
                    self.cx + L * math.cos(a), self.cy - L * math.sin(a))
        self.itemconfigure(self.txt, text=self.fmt(self.value))
        n_on = int(round(f * (self.NL - 1))) + 1
        for i, led in enumerate(self.leds):
            if i < n_on:
                col = "#ff4a2a" if i >= self.NL - 3 else ("#ffb02e" if i >= self.NL - 8 else "#7dff4a")
            else:
                col = self.LED_OFF
            self.itemconfigure(led, fill=col)

    def _quant(self, v):
        v = min(max(v, self.lo), self.hi)
        if self.step:
            v = self.lo + round((v - self.lo) / self.step) * self.step
        return min(max(v, self.lo), self.hi)

    def _set(self, v, notify):
        v = self._quant(v)
        if v == self.value:
            return
        self.value = v
        self._draw()
        if notify and self.command:
            self.command(str(v))

    def _press(self, e):
        self._p0 = (e.x, e.y, self.value)

    def _drag(self, e):
        x0, y0, v0 = self._p0
        self._set(v0 + ((y0 - e.y) + (e.x - x0)) * (self.hi - self.lo) / 170.0, True)

    def _wheel(self, e):
        self._bump(1 if e.delta > 0 else -1)

    def _bump(self, d):
        self._set(self.value + d * max(self.step, (self.hi - self.lo) / 50.0), True)

    # compatibile con tk.Scale
    def get(self):
        return self.value

    def set(self, v):
        self._set(float(v), False)


class VintageMeter(tk.Canvas):
    """Strumento a bobina mobile d'epoca: cornice nera, vetro, quadrante crema retroilluminato."""

    def __init__(self, master, vmin, vmax, ticks, red_from, title, sub="", w=190, h=120,
                 flat=False, minors=4, face=FACE, peak=False):
        super().__init__(master, width=w, height=h, bg=face, highlightthickness=0)
        self._peak = None
        self.vmin, self.vmax, self.red_from = float(vmin), float(vmax), float(red_from)
        self.value = self.vmin
        self.flat = flat
        fx0, fy0, fx1, fy1 = 7, 7, w - 7, h - 7
        self.fx0, self.fy0, self.fx1, self.fy1 = fx0, fy0, fx1, fy1
        # cornice
        self.create_polygon(_rpoly(2, 4, w - 1, h, 9), fill=_mix(face, "#000000", 0.45), outline="")
        self.create_polygon(_rpoly(0, 0, w - 3, h - 4, 9), fill="#141210", outline="#050403")
        self.create_polygon(_rpoly(3, 3, w - 6, h - 7, 7), fill="", outline="#a8a396", width=2)
        # quadrante con alone di retroilluminazione
        steps = 16
        for i in range(steps):
            t = i / float(steps - 1)
            inset = i * 2
            x0, y0, x1, y1 = fx0 + inset, fy0 + inset * 0.7, fx1 - inset, fy1 - inset * 0.7
            if x1 - x0 < 6 or y1 - y0 < 6:
                break
            self.create_rectangle(x0, y0, x1, y1, fill=_mix("#c9b06c", "#f8edc6", t), outline="")
        cx = w / 2.0
        if flat:
            self.half = 34.0
            self.r = min(w * 0.55, 160.0)
            self.cy = 12 + self.r
            self.cx = cx
        else:
            self.half = 54.0
            self.r = min(h * 0.60, w * 0.40)
            self.cy = fy1 - 24
            self.cx = cx
        self.A_L, self.A_R = 90.0 + self.half, 90.0 - self.half
        r = self.r
        box = (self.cx - r, self.cy - r, self.cx + r, self.cy + r)
        d_red = self._deg(self.red_from)
        self.create_arc(box, start=self.A_R, extent=self.A_L - self.A_R, style="arc", outline="#1d1a15", width=1)
        if self.red_from < self.vmax:
            self.create_arc(box, start=self.A_R, extent=d_red - self.A_R, style="arc", outline="#b3201a", width=5)
        majors = [t[0] for t in ticks]
        for v, label in ticks:
            deg = self._deg(v)
            red = v >= self.red_from
            x1, y1 = self._pt(deg, r - 9)
            x2, y2 = self._pt(deg, r + 3)
            self.create_line(x1, y1, x2, y2, fill="#b3201a" if red else "#1d1a15", width=2)
            tx, ty = self._pt(deg, r - 19)
            self.create_text(tx, ty, text=label, fill="#8f1914" if red else "#1d1a15",
                             font=("Georgia", 8, "bold"))
        for a, b in zip(majors, majors[1:]):
            for k in range(1, minors + 1):
                v = a + (b - a) * k / float(minors + 1)
                deg = self._deg(v)
                x1, y1 = self._pt(deg, r - 4)
                x2, y2 = self._pt(deg, r + 3)
                self.create_line(x1, y1, x2, y2, fill="#b3201a" if v >= self.red_from else "#3a352c", width=1)
        if flat:
            self.create_text(fx0 + 20, fy1 - 14, text=title, fill="#1d1a15", font=("Georgia", 15, "bold italic"))
            self.create_text(fx1 - 22, fy1 - 14, text=sub, fill="#4a4436", font=("Georgia", 8, "bold"))
        else:
            self.create_text(cx, self.cy - r * 0.34, text=title, fill="#1d1a15", font=("Georgia", 15, "bold italic"))
            self.create_text(cx, fy1 - 9, text=sub, fill="#4a4436", font=("Georgia", 7, "bold"))
        # lancetta con ombra
        self.shadow = self.create_line(0, 0, 0, 0, fill="#a28e55", width=2)
        self.needle = self.create_line(0, 0, 0, 0, fill="#121010", width=2)
        if flat:
            # il perno sta sotto il quadrante: lo si copre con la cornice
            self.create_line(fx0, fy1, fx1, fy1, fill="#a8a396", width=2)
        else:
            self.create_oval(self.cx - 8, self.cy - 8, self.cx + 8, self.cy + 8, fill="#2a2723", outline="#080706")
            self.create_oval(self.cx - 5, self.cy - 6, self.cx + 1, self.cy - 2, fill="#77716a", outline="")
        if peak:
            px, py = fx1 - 16, fy0 + 14
            self.create_oval(px - 8, py - 8, px + 8, py + 8, fill="#3a3830", outline="#9a9588", width=2)
            self._peak = self.create_oval(px - 5, py - 5, px + 5, py + 5, fill="#4a0d0a", outline="#2a0605")
            self.create_text(px, py + 15, text="PEAK", fill="#8f1914", font=("Arial", 7, "bold"))
        # riflesso del vetro
        self.create_polygon(fx0, fy0, fx0 + (fx1 - fx0) * 0.62, fy0, fx0, fy0 + (fy1 - fy0) * 0.50,
                            fill="#ffffff", stipple="gray12", outline="")
        self.update_value(self.vmin, smooth=False)

    def set_peak(self, on):
        if self._peak is not None:
            self.itemconfigure(self._peak, fill="#ff2a1a" if on else "#4a0d0a",
                               outline="#ff9a8a" if on else "#2a0605")

    def _deg(self, v):
        f = (min(max(v, self.vmin), self.vmax) - self.vmin) / (self.vmax - self.vmin)
        return self.A_L - (self.A_L - self.A_R) * f

    def _pt(self, deg, rad):
        a = math.radians(deg)
        return self.cx + rad * math.cos(a), self.cy - rad * math.sin(a)

    def update_value(self, v, smooth=True):
        if smooth:
            k = 0.45 if v > self.value else 0.14
            self.value += (v - self.value) * k
        else:
            self.value = v
        deg = self._deg(self.value)
        tx, ty = self._pt(deg, self.r - 4)
        if self.flat:   # il perno e' sotto il quadrante: la lancetta parte dal bordo inferiore
            rb = (self.cy - self.fy1 - 1) / max(math.sin(math.radians(deg)), 0.2)
            bx, by = self._pt(deg, rb)
        else:
            bx, by = self._pt(deg + 180.0, 12)
        self.coords(self.needle, bx, by, tx, ty)
        self.coords(self.shadow, bx + 2, by + 1, tx + 2, ty + 1)


class SpectrumDisplay(tk.Canvas):
    """Schermo a fosfori verdi con lo spettro (24 bande logaritmiche) dell'audio trasmesso."""
    NB = 24
    F_LO, F_HI = 120.0, 5000.0
    DB_LO = -70.0

    def __init__(self, master, w=176, h=118, face=FACE):
        super().__init__(master, width=w, height=h, bg=face, highlightthickness=0)
        self.w, self.h = w, h
        self.create_polygon(_rpoly(3, 5, w - 1, h, 10), fill=_mix(face, "#000000", 0.4), outline="")
        self.create_polygon(_rpoly(1, 1, w - 3, h - 4, 10), fill="#141210", outline="#050403", width=2)
        self.create_polygon(_rpoly(5, 5, w - 7, h - 8, 7), fill="#7d786b", outline="#e0dccf")
        self.x0, self.y0, self.x1, self.y1 = 10, 10, w - 12, h - 20
        self.create_rectangle(self.x0, self.y0, self.x1, self.y1 + 12, fill="#031008", outline="#050403")
        # griglia: linee di livello e di frequenza
        for k in range(1, 5):
            y = self.y0 + (self.y1 - self.y0) * k / 5.0
            self.create_line(self.x0, y, self.x1, y, fill="#0e3a1b")
        self.edges = np.geomspace(self.F_LO, self.F_HI, self.NB + 1)
        self.bw = (self.x1 - self.x0) / float(self.NB)
        for f, lab in ((200, "0.2"), (500, "0.5"), (1000, "1k"), (2000, "2k"), (4000, "4k")):
            x = self.x0 + (self.x1 - self.x0) * math.log(f / self.F_LO) / math.log(self.F_HI / self.F_LO)
            self.create_line(x, self.y0, x, self.y1, fill="#0e3a1b")
            self.create_text(x, self.y1 + 6, text=lab, fill="#4fbf72", font=("Arial", 7, "bold"))
        self.bars = []
        self.peaks = []
        for i in range(self.NB):
            xa = self.x0 + i * self.bw + 1
            self.bars.append(self.create_rectangle(xa, self.y1, xa + self.bw - 2, self.y1,
                                                   fill="#4dff7a", outline=""))
            self.peaks.append(self.create_line(xa, self.y1, xa + self.bw - 2, self.y1, fill="#d8ffe2"))
        # tacche orizzontali che danno l'aspetto a segmenti
        for k in range(1, 14):
            y = self.y1 - (self.y1 - self.y0) * k / 14.0
            self.create_line(self.x0, y, self.x1, y, fill="#031008")
        self.vals = np.zeros(self.NB)
        self.pk = np.zeros(self.NB)
        self._win = np.hanning(2048)
        self._idle = True

    def _levels(self, buf):
        x = np.asarray(buf[-2048:], dtype=np.float64)
        if len(x) < 2048:
            x = np.concatenate((np.zeros(2048 - len(x)), x))
        mag = np.abs(np.fft.rfft(x * self._win)) / (self._win.sum() / 2.0)
        binw = FS / 2048.0
        out = np.empty(self.NB)
        for i in range(self.NB):
            a = int(self.edges[i] / binw)
            b = max(a + 1, int(math.ceil(self.edges[i + 1] / binw)))
            m = mag[a:b].max()
            out[i] = (20.0 * math.log10(m + 1e-9) - self.DB_LO) / -self.DB_LO
        return np.clip(out, 0.0, 1.0)

    def update_spectrum(self, buf):
        if buf is None or len(buf) < 1100:
            if self._idle:
                return
            tgt = np.zeros(self.NB)
        else:
            tgt = self._levels(buf)
        k = np.where(tgt > self.vals, 0.6, 0.18)
        self.vals += (tgt - self.vals) * k
        self.pk = np.maximum(self.vals, self.pk - 0.025)
        hh = self.y1 - self.y0
        for i in range(self.NB):
            v = float(self.vals[i])
            xa = self.x0 + i * self.bw + 1
            col = "#4dff7a" if v < 0.65 else ("#ffb02e" if v < 0.85 else "#ff4a2a")
            self.coords(self.bars[i], xa, self.y1 - hh * v, xa + self.bw - 2, self.y1)
            self.itemconfigure(self.bars[i], fill=col)
            yp = self.y1 - hh * float(self.pk[i])
            self.coords(self.peaks[i], xa, yp, xa + self.bw - 2, yp)
        self._idle = buf is None and float(self.vals.max()) < 0.01 and float(self.pk.max()) < 0.01


class LedBar(tk.Canvas):
    """Strumento verticale a barra di led.
    rev=False: riduzione in dB (0 in alto, fondo scala in basso).
    rev=True: livello (si riempie dal basso verso l'alto), con spia CLIP opzionale."""
    N = 14

    def __init__(self, master, vmax, ticks, w=76, h=92, face=FACE, rev=False, clip=False):
        super().__init__(master, width=w, height=h, bg=face, highlightthickness=0)
        self.vmax = float(vmax)
        self.rev = rev
        self.value = 0.0
        ox = 24     # la barra sta al centro del canvas: la scritta sopra risulta centrata sulla barra
        self.create_polygon(_rpoly(ox + 3, 4, ox + 30, h, 5), fill=_mix(face, "#000000", 0.4), outline="")
        self.create_polygon(_rpoly(ox + 1, 1, ox + 27, h - 3, 5), fill="#0b0705", outline="#b0904f", width=2)
        top, bot = 8, h - 9
        self.top, self.bot = top, bot
        self.seg_h = (bot - top) / float(self.N)
        self.segs = []
        self.on, self.off = [], []
        for i in range(self.N):
            y = top + i * self.seg_h
            lvl = (self.N - 1 - i) if rev else i       # 0 = zona verde ... alto = zona rossa
            zone = 0 if lvl < 7 else (1 if lvl < 11 else 2)
            self.on.append(("#5cff5c", "#ffb02e", "#ff4a2a")[zone])
            self.off.append(("#2b6a2b", "#6a5a1c", "#6a2018")[zone])
            self.segs.append(self.create_rectangle(ox + 6, y + 1, ox + 22, y + self.seg_h - 1,
                                                   fill=self.off[-1], outline=""))
        for t in ticks:
            v, lab = (t if isinstance(t, tuple) else (t, "0" if t == 0 else "-%d" % t))
            f = (self.vmax - v) / self.vmax if rev else v / self.vmax
            y = top + (bot - top) * f
            self.create_line(ox + 31, y, ox + 35, y, fill="#4a4436")
            self.create_text(ox + 37, y, text=lab, anchor="w", fill="#2a251c", font=("Arial", 7, "bold"))
        self._clip = None
        if clip:
            self.create_oval(5, 6, 19, 20, fill="#3a3830", outline="#9a9588", width=2)
            self._clip = self.create_oval(8, 9, 16, 17, fill="#4a0d0a", outline="#2a0605")
            self.create_text(12, 27, text="CLIP", fill="#8f1914", font=("Arial", 6, "bold"))
        self._lit = -1
        self.update_value(0.0, smooth=False)

    def set_clip(self, on):
        if self._clip is not None:
            self.itemconfigure(self._clip, fill="#ff2a1a" if on else "#4a0d0a",
                               outline="#ff9a8a" if on else "#2a0605")

    def update_value(self, v, smooth=True):
        v = min(max(float(v), 0.0), self.vmax)
        if smooth:
            self.value += (v - self.value) * (0.6 if v > self.value else 0.15)
        else:
            self.value = v
        n = int(math.ceil(self.value / self.vmax * self.N - 0.15)) if self.value > 0.05 else 0
        if n == self._lit:
            return
        self._lit = n
        for i in range(self.N):
            lit = (i >= self.N - n) if self.rev else (i < n)
            self.itemconfigure(self.segs[i], fill=self.on[i] if lit else self.off[i])


class NixieDisplay(tk.Canvas):
    """Display a valvole nixie per la frequenza, con modo operativo e spie RX/TX."""
    TW, TH, GAP, SEP = 30, 58, 3, 15

    def __init__(self, master, w=480, h=84, face=FACE):
        super().__init__(master, width=w, height=h, bg=face, highlightthickness=0)
        self.create_polygon(_rpoly(3, 5, w - 1, h, 11), fill=_mix(face, "#000000", 0.4), outline="")
        self.create_polygon(_rpoly(1, 1, w - 3, h - 4, 11), fill="#0b0705", outline="#b0904f", width=3)
        self.create_polygon(_rpoly(7, 7, w - 9, h - 10, 8), fill="", outline="#2b1a0d", width=1)
        TW, TH, GAP, SEP = self.TW, self.TH, self.GAP, self.SEP
        y0 = (h - 4 - TH) / 2.0 - 2
        x = 16
        self.tubes = []
        self.dots = []
        for g in range(3):
            for k in range(3):
                self.tubes.append(self._tube(x, y0))
                x += TW + GAP
            x += SEP - GAP
            if g < 2:
                dx = x - SEP / 2.0 - GAP / 2.0
                self.dots.append(self.create_oval(dx - 3, y0 + TH - 14, dx + 3, y0 + TH - 8,
                                                  fill=NIXIE_OFF, outline=""))
        x_end = x - SEP + GAP
        # finestra del modo operativo
        mx0, mx1 = x_end + 14, w - 16
        self.create_polygon(_rpoly(mx0, y0, mx1, y0 + 34, 7), fill="#120a06", outline="#4b3520")
        self.mode_glow = [self.create_text((mx0 + mx1) / 2.0 + dx, y0 + 17 + dy, text="---",
                                           fill=NIXIE_GLOW, font=("Consolas", 19, "bold"))
                          for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1))]
        self.mode = self.create_text((mx0 + mx1) / 2.0, y0 + 17, text="---", fill=NIXIE_OFF,
                                     font=("Consolas", 19, "bold"))
        # spie RX / TX
        ly = y0 + TH - 8
        self.lamps = {}
        for name, lx, on, off, halo in (("RX", mx0 + 12, "#52ff72", "#0f2f17", "#1f8a36"),
                                        ("TX", mx0 + 62, "#ff5238", "#3a0f0a", "#9a2414")):
            halo_id = self.create_oval(lx - 12, ly - 12, lx + 12, ly + 12, fill="", outline="#2a2118", width=3)
            lamp = self.create_oval(lx - 8, ly - 8, lx + 8, ly + 8, fill=off, outline="#0a0605", width=1)
            self.create_oval(lx - 5, ly - 6, lx - 1, ly - 2, fill="#ffffff", stipple="gray50", outline="")
            self.create_text(lx + 15, ly, text=name, anchor="w", fill="#c9b78a", font=("Arial", 8, "bold"))
            self.lamps[name] = (lamp, halo_id, on, off, halo)
        self._f = None
        self._m = None
        self.set_freq(0)
        self.set_mode("---")
        self.set_tx(False)

    def _tube(self, x, y):
        TW, TH = self.TW, self.TH
        self.create_polygon(_tube_poly(x, y, x + TW, y + TH), fill="#150c07", outline="#52402e", width=2)
        self.create_line(x + 4, y + 14, x + 4, y + TH - 10, fill="#4a3a2b")
        self.create_rectangle(x + 5, y + TH - 7, x + TW - 5, y + TH - 3, fill="#9a8458", outline="#4a3d22")
        cx, cy = x + TW / 2.0, y + TH * 0.47
        font = ("Consolas", 28)
        ghost = self.create_text(cx, cy, text="8", fill=NIXIE_OFF, font=font)
        glow = [self.create_text(cx + dx, cy + dy, text="", fill=NIXIE_GLOW, font=font)
                for dx, dy in ((-1, 0), (1, 0), (0, -1), (0, 1))]
        main = self.create_text(cx, cy, text="", fill=NIXIE, font=font)
        return ghost, glow, main

    def set_freq(self, hz):
        hz = int(hz or 0)
        if hz == self._f:
            return
        self._f = hz
        s = (str(hz) if hz > 0 else "").rjust(9)[-9:]
        for (ghost, glow, main), ch in zip(self.tubes, s):
            t = "" if ch == " " else ch
            for gl in glow:
                self.itemconfigure(gl, text=t)
            self.itemconfigure(main, text=t)
        for d in self.dots:
            self.itemconfigure(d, fill=NIXIE if hz > 0 else NIXIE_OFF)

    def set_mode(self, mode):
        mode = (mode or "---").strip() or "---"
        if mode == self._m:
            return
        self._m = mode
        lit = mode != "---"
        for g in self.mode_glow:
            self.itemconfigure(g, text=mode, fill=NIXIE_GLOW if lit else "#150b06")
        self.itemconfigure(self.mode, text=mode, fill=NIXIE if lit else NIXIE_OFF)

    def set_tx(self, tx):
        for name, lit in (("RX", not tx), ("TX", bool(tx))):
            lamp, halo_id, on, off, halo = self.lamps[name]
            self.itemconfigure(lamp, fill=on if lit else off)
            self.itemconfigure(halo_id, outline=halo if lit else "#2a2118")


class FTDXDisplay(tk.Canvas):
    """Display TFT in stile Yaesu FTDX101: frequenza arancione su fondo nero, modo, VFO e indicatori RX/TX.
    Stessa interfaccia di NixieDisplay: set_freq(), set_mode(), set_tx()."""
    ORANGE, ORANGE_DIM = "#ffa21a", "#3b2508"
    DW, SW = 29, 20           # larghezza delle cifre grandi (MHz e kHz) e piccole (Hz)

    def __init__(self, master, w=480, h=84, face=FACE):
        super().__init__(master, width=w, height=h, bg=face, highlightthickness=0)
        self.create_polygon(_rpoly(3, 5, w - 1, h, 9), fill=_mix(face, "#000000", 0.4), outline="")
        self.create_polygon(_rpoly(1, 1, w - 3, h - 4, 9), fill="#2b2e33", outline="#0a0b0d", width=2)
        self.create_polygon(_rpoly(6, 6, w - 8, h - 9, 6), fill="#05070a", outline="#1b2a3c", width=1)
        # barra superiore: MAIN / VFO-A
        for x0, x1, txt in ((16, 62, "MAIN"), (68, 108, "VFO-A")):
            self.create_polygon(_rpoly(x0, 12, x1, 26, 3), fill="#27384f", outline="#4a6a92")
            self.create_text((x0 + x1) / 2.0, 19, text=txt, fill="#e6edf7", font=("Arial", 8, "bold"))
        # frequenza del VFO B, piccola, accanto alle etichette
        self.fb_lbl = self.create_text(118, 19, text="VFO-B", anchor="w", fill="#7f9bc2", font=("Arial", 8, "bold"))
        self.fb_txt = self.create_text(160, 19, text="", anchor="w", fill="#d6dde8", font=("Consolas", 12, "bold"))
        self._fb = None
        # cifre della frequenza: 9 posizioni (3 + 3 + 3), il gruppo degli Hz e' piu' piccolo
        self.digits = []
        self.dots = []
        x = 16
        y = 55
        for g in range(3):
            small = g == 2
            cw = self.SW if small else self.DW
            font = ("Consolas", 25 if small else 36, "bold")
            for _ in range(3):
                txt = self.create_text(x + cw, y + (4 if small else 0), text="", anchor="e",
                                       fill=self.ORANGE, font=font)
                self.digits.append(txt)
                x += cw
            if g < 2:
                self.dots.append(self.create_oval(x + 3, y + 12, x + 9, y + 18, fill=self.ORANGE, outline=""))
                x += 12
        # finestra del modo operativo
        mx0, mx1 = 300, 392
        self.create_polygon(_rpoly(mx0, 36, mx1, 72, 6), fill="#0d1520", outline="#6d7f98", width=1)
        self.mode = self.create_text((mx0 + mx1) / 2.0, 54, text="---", fill="#f2f6fb",
                                     font=("Arial", 20, "bold"))
        # indicatori RX / TX
        self.lamps = {}
        for name, y0, on, off, ink in (("RX", 36, "#23c45a", "#0e2a18", "#04140a"),
                                       ("TX", 56, "#ee3b2a", "#35100c", "#140503")):
            r = self.create_polygon(_rpoly(406, y0, 462, y0 + 16, 3), fill=off, outline="#3a4658")
            t = self.create_text(434, y0 + 8, text=name, fill="#6b7686", font=("Arial", 9, "bold"))
            self.lamps[name] = (r, t, on, off)
        # messaggio "radio non connessa", al posto delle cifre
        self.off_txt = self.create_text(150, 55, text="", fill="#ff4a2a", font=("Arial", 22, "bold"), state="hidden")
        self._off = False
        # scala decorativa in basso
        self.create_line(300, 78, 462, 78, fill="#1d3552")
        self._f = None
        self._m = None
        self.set_freq(0)
        self.set_freq_b(0)
        self.set_mode("---")
        self.set_tx(False)

    def set_freq(self, hz):
        hz = int(hz or 0)
        if hz == self._f:
            return
        self._f = hz
        s = (str(hz) if hz > 0 else "").rjust(9)[-9:]
        for item, ch in zip(self.digits, s):
            self.itemconfigure(item, text="" if ch == " " else ch)
        for d in self.dots:
            self.itemconfigure(d, fill=self.ORANGE if hz > 0 else self.ORANGE_DIM)

    def set_offline(self, off, text="RIG NON CONNESSO", blink=True, color="#ff4a2a"):
        """Radio non raggiungibile: nasconde frequenze e modo e mostra il messaggio (lampeggiante)."""
        show = bool(off)
        vis = show and (not blink or int(time.time() * 1.6) % 2 == 0)
        if show:
            self.itemconfigure(self.off_txt, text=text, fill=color, state="normal" if vis else "hidden")
        else:
            self.itemconfigure(self.off_txt, state="hidden")
        if show != self._off:
            self._off = show
            st = "hidden" if show else "normal"
            for it in self.digits + self.dots + [self.fb_txt, self.fb_lbl]:
                self.itemconfigure(it, state=st)

    def set_freq_b(self, hz):
        hz = int(hz or 0)
        if hz == self._fb:
            return
        self._fb = hz
        txt = "%d.%03d.%03d" % (hz // 1000000, (hz // 1000) % 1000, hz % 1000) if hz > 0 else "---.---.---"
        self.itemconfigure(self.fb_txt, text=txt, fill="#d6dde8" if hz > 0 else "#3d4757")

    def set_mode(self, mode):
        mode = (mode or "---").strip() or "---"
        if mode == self._m:
            return
        self._m = mode
        self.itemconfigure(self.mode, text=mode, fill="#f2f6fb" if mode != "---" else "#3d4757")

    def set_tx(self, tx):
        for name, lit in (("RX", not tx), ("TX", bool(tx))):
            r, t, on, off = self.lamps[name]
            self.itemconfigure(r, fill=on if lit else off)
            self.itemconfigure(t, fill="#ffffff" if lit else "#6b7686")


class ClockDisplay(tk.Canvas):
    """Orologio digitale a due righe: ora locale e UTC, nello stile del display della frequenza."""
    ORANGE, CYAN = "#ffa21a", "#35d6ff"

    def __init__(self, master, w=156, h=118, face=FACE):
        super().__init__(master, width=w, height=h, bg=face, highlightthickness=0)
        self.create_polygon(_rpoly(3, 5, w - 1, h, 9), fill=_mix(face, "#000000", 0.4), outline="")
        self.create_polygon(_rpoly(1, 1, w - 3, h - 4, 9), fill="#2b2e33", outline="#0a0b0d", width=2)
        self.create_polygon(_rpoly(6, 6, w - 8, h - 9, 6), fill="#05070a", outline="#1b2a3c")
        self._rows = []
        for y0, tag, col in ((12, "LOCAL", self.ORANGE), (63, "UTC", self.CYAN)):
            self.create_text(14, y0 + 7, text=tag, anchor="w", fill="#9db3cc", font=("Arial", 8, "bold"))
            date = self.create_text(w - 16, y0 + 7, text="", anchor="e", fill="#7f93aa", font=("Consolas", 9, "bold"))
            tm = self.create_text(w / 2.0 - 1, y0 + 30, text="--:--:--", fill=col, font=("Consolas", 25, "bold"))
            self._rows.append((date, tm))
        self.create_line(12, 57, w - 14, 57, fill="#1d3552")
        self._last = None
        self.tick()

    def tick(self):
        now = int(time.time())
        if now == self._last:
            return
        self._last = now
        for (date, tm), st in zip(self._rows, (time.localtime(now), time.gmtime(now))):
            self.itemconfigure(date, text=time.strftime("%d/%m/%Y", st))
            self.itemconfigure(tm, text=time.strftime("%H:%M:%S", st))


class FxPanel(tk.Canvas):
    """Riquadro riassuntivo degli effetti: spia LED verde per quelli attivi, valore chiave e barra."""
    ROWS = 8
    LED_ON, LED_ON_EDGE = "#5cff5c", "#c4ffc4"
    LED_OFF, LED_OFF_EDGE = "#12301a", "#2a4a2f"

    def __init__(self, master, w=250, h=138, face=FACE):
        super().__init__(master, width=w, height=h, bg=face, highlightthickness=0)
        self._cache = None
        self.create_polygon(_rpoly(3, 5, w - 1, h, 9), fill=_mix(face, "#000000", 0.4), outline="")
        self.create_polygon(_rpoly(1, 1, w - 3, h - 4, 9), fill="#0b0705", outline="#b0904f", width=3)
        self.head = self.create_text(14, 13, text="", anchor="w", fill="#c9b78a", font=("Georgia", 9, "bold italic"))
        self.create_line(12, 23, w - 14, 23, fill="#4b3520")
        self.row_h, self.y0 = 13, 35
        self.bar_x = 196
        self.bar_w = (w - 16) - (self.bar_x + 1)
        self.leds, self.names, self.dets, self.bars = [], [], [], []
        for i in range(self.ROWS):
            y = self.y0 + i * self.row_h
            self.leds.append(self.create_oval(14, y - 4, 22, y + 4, fill=self.LED_OFF,
                                              outline=self.LED_OFF_EDGE, width=1))
            self.names.append(self.create_text(32, y, text="", anchor="w", fill="#6d5a38", font=("Consolas", 9, "bold")))
            self.dets.append(self.create_text(136, y, text="", anchor="w", fill="#6d5a38", font=("Consolas", 8)))
            self.create_rectangle(self.bar_x, y - 3, w - 16, y + 3, outline="#4b3520", fill="#120a06")
            self.bars.append(self.create_rectangle(self.bar_x + 1, y - 2, self.bar_x + 1, y + 2,
                                                   outline="", fill="#f5a623"))

    def update_rows(self, head, rows):
        key = (head, tuple(rows))
        if key == self._cache:
            return
        self._cache = key
        self.itemconfigure(self.head, text=head)
        for i, (name, on, detail, frac) in enumerate(rows[:self.ROWS]):
            self.itemconfigure(self.leds[i], fill=self.LED_ON if on else self.LED_OFF,
                               outline=self.LED_ON_EDGE if on else self.LED_OFF_EDGE)
            self.itemconfigure(self.names[i], text=name, fill="#f5a623" if on else "#6d5a38")
            self.itemconfigure(self.dets[i], text=detail, fill="#f0e4c4" if on else "#6d5a38")
            f = min(max(float(frac), 0.0), 1.0) if on else 0.0
            y = self.y0 + i * self.row_h
            self.coords(self.bars[i], self.bar_x + 1, y - 2, self.bar_x + 1 + self.bar_w * f, y + 2)



class Led(tk.Canvas):
    """Piccolo LED verde da pannello: acceso = funzione attiva."""
    ON, OFF = "#58ff58", "#143019"

    def __init__(self, master, size=14, face=FACE):
        super().__init__(master, width=size, height=size, bg=face, highlightthickness=0)
        self.create_oval(0, 0, size - 1, size - 1, fill="#6c685d", outline="#3a372f")
        self.halo = self.create_oval(2, 2, size - 3, size - 3, fill="#0a0f0b", outline="")
        self.lamp = self.create_oval(3, 3, size - 4, size - 4, fill=self.OFF, outline="")
        self.create_oval(4, 4, 7, 7, fill="#ffffff", stipple="gray50", outline="")
        self.on = None
        self.set(False)

    def set(self, on):
        on = bool(on)
        if on == self.on:
            return
        self.on = on
        self.itemconfigure(self.lamp, fill=self.ON if on else self.OFF)
        self.itemconfigure(self.halo, fill="#2fae3a" if on else "#0a0f0b")


class RetroScope(tk.Canvas):
    """Oscilloscopio tondo retro' a fosfori verdi che mostra la forma d'onda della voce."""
    N = 160
    WIN = 960
    GAIN = 3.0

    def __init__(self, master, size=132, face=FACE):
        super().__init__(master, width=size, height=size, bg=face, highlightthickness=0)
        c = size / 2.0
        self.c = c
        self.create_oval(5, 8, size, size + 2, fill=_mix(face, "#000000", 0.4), outline="")
        self.create_oval(1, 1, size - 3, size - 3, fill="#141210", outline="#050403", width=2)
        self.create_oval(5, 5, size - 7, size - 7, fill="#7d786b", outline="#e0dccf")
        self.create_oval(9, 9, size - 11, size - 11, fill="#262320", outline="#0a0908", width=2)
        sr = c - 16
        self.sr = sr
        for i in range(9):
            r = sr * (1.0 - i * 0.09)
            self.create_oval(c - r, c - r, c + r, c + r,
                             fill=_mix("#031008", "#0e3a1b", i / 8.0), outline="")
        for k in range(-3, 4):
            off = k * sr / 4.0
            half = math.sqrt(max(sr * sr - off * off, 0.0)) - 1
            col = "#2a9a4c" if k == 0 else "#145a2b"
            self.create_line(c + off, c - half, c + off, c + half, fill=col)
            self.create_line(c - half, c + off, c + half, c + off, fill=col)
        for k in range(-16, 17):
            x = c + k * sr / 16.0
            if abs(k * sr / 16.0) < sr - 2:
                self.create_line(x, c - 2, x, c + 2, fill="#2a9a4c")
        self.glow = self.create_line(c - sr + 4, c, c + sr - 4, c, fill="#1e8a44", width=4)
        self.trace = self.create_line(c - sr + 4, c, c + sr - 4, c, fill="#b6ffc8", width=1)
        self.create_arc(c - sr + 3, c - sr + 3, c + sr - 3, c + sr - 3, start=105, extent=55,
                        style="arc", outline="#ffffff", width=3, stipple="gray25")
        self._idle = True

    def update_wave(self, buf):
        n, c, sr = self.N, self.c, self.sr
        if buf is None or len(buf) < 1100:
            if self._idle:
                return
            self._idle = True
            v = np.zeros(n)
        else:
            seg = np.asarray(buf, dtype=np.float64)[-2048:]
            head = seg[:900]
            idx = np.nonzero((head[:-1] < 0) & (head[1:] >= 0))[0]
            s0 = int(idx[0]) if len(idx) else 0
            win = seg[s0:s0 + self.WIN]
            if len(win) < self.WIN:
                win = np.pad(win, (0, self.WIN - len(win)))
            g = win.reshape(n, -1)
            v = g[np.arange(n), np.abs(g).argmax(axis=1)]
            v = np.tanh(v * self.GAIN)
            self._idle = bool(np.max(np.abs(win)) < 1e-4)
        pts = []
        for i in range(n):
            x = c - sr + 4 + (2 * sr - 8) * i / float(n - 1)
            half = math.sqrt(max(sr * sr - (x - c) ** 2, 0.0)) * 0.92
            pts += [x, c - float(v[i]) * min(half, sr * 0.85)]
        self.coords(self.glow, *pts)
        self.coords(self.trace, *pts)


class LedSMeter(tk.Canvas):
    """S-meter a LED: S1...S9 (verde/ambra) e +10...+60 dB (rosso), con memoria del picco."""
    N = 15
    S9 = 0.47   # posizione di S9 sulla scala 0..1 (stessa dell'S-meter analogico)

    def __init__(self, master, w=340, h=50, face=FACE):
        super().__init__(master, width=w, height=h, bg=face, highlightthickness=0)
        self.value = 0.0
        self.peak = 0.0
        self._lit = -1
        self._pk = -1
        self.create_text(14, 17, text="S", fill=INK, font=("Georgia", 17, "bold italic"))
        x0, step = 36, (w - 36 - 12) / float(self.N)
        self.leds = []
        # colori: acceso / spento
        for i in range(self.N):
            if i < 5:
                on, off = "#4dff5a", "#143019"
            elif i < 9:
                on, off = "#ffc23a", "#3a2f12"
            else:
                on, off = "#ff4a3a", "#3a1511"
            cx = x0 + step * (i + 0.5)
            self.create_oval(cx - 8, 8, cx + 8, 24, fill="#6c685d", outline="#3a372f")
            halo = self.create_oval(cx - 7, 9, cx + 7, 23, fill="#0a0806", outline="")
            lamp = self.create_oval(cx - 5.5, 10.5, cx + 5.5, 21.5, fill=off, outline="")
            self.create_oval(cx - 4, 11.5, cx - 1, 14.5, fill="#ffffff", stipple="gray50", outline="")
            self.leds.append((halo, lamp, on, off))
        marks = {0: "1", 2: "3", 4: "5", 6: "7", 8: "9", 10: "+20", 12: "+40", 14: "+60"}
        for i, label in marks.items():
            cx = x0 + step * (i + 0.5)
            red = i >= 9
            self.create_line(cx, 27, cx, 31, fill="#8f1914" if red else INK)
            self.create_text(cx, 39, text=label, fill="#8f1914" if red else INK, font=("Arial", 7, "bold"))
        self.create_text(w - 4, 45, text="dB", anchor="e", fill=INK_DIM, font=("Arial", 6, "bold"))
        self.update_value(0.0, smooth=False)

    def _count(self, v):
        """Numero di LED accesi per il livello v (0..1): i primi 9 coprono 0..S9."""
        v = min(max(v, 0.0), 1.0)
        if v <= self.S9:
            return int(round(v / self.S9 * 9))
        return 9 + int(round((v - self.S9) / (1.0 - self.S9) * 6))

    def update_value(self, v, smooth=True):
        v = min(max(float(v), 0.0), 1.0)
        if smooth:
            self.value += (v - self.value) * (0.55 if v > self.value else 0.25)
        else:
            self.value = v
        if self.value >= self.peak:
            self.peak = self.value
        else:
            self.peak = max(self.value, self.peak - 0.012)
        lit = self._count(self.value)
        pk = self._count(self.peak) - 1
        if lit == self._lit and pk == self._pk:
            return
        self._lit, self._pk = lit, pk
        for i, (halo, lamp, on, off) in enumerate(self.leds):
            if i < lit:
                self.itemconfigure(lamp, fill=on)
                self.itemconfigure(halo, fill=_mix(on, "#000000", 0.55))
            elif i == pk and pk >= lit:
                self.itemconfigure(lamp, fill=_mix(on, off, 0.35))
                self.itemconfigure(halo, fill=_mix(on, "#000000", 0.75))
            else:
                self.itemconfigure(lamp, fill=off)
                self.itemconfigure(halo, fill="#0a0806")


class BarSMeter(tk.Canvas):
    """S-meter a barra segmentata su schermo scuro, in stile Kenwood TS-990S: scala S1...S9, +20...+60 dB."""
    N = 51
    S9 = 0.47   # posizione di S9 sulla scala 0..1

    def __init__(self, master, w=340, h=50, face=FACE):
        super().__init__(master, width=w, height=h, bg=face, highlightthickness=0)
        self.value = 0.0
        self.peak = 0.0
        self._lit = -1
        self._pk = -1
        self.create_polygon(_rpoly(3, 5, w - 1, h, 7), fill=_mix(face, "#000000", 0.4), outline="")
        self.create_polygon(_rpoly(1, 1, w - 3, h - 4, 7), fill="#2b2e33", outline="#0a0b0d", width=2)
        self.create_polygon(_rpoly(5, 5, w - 7, h - 8, 5), fill="#06090d", outline="#1b2a3c")
        self.create_text(17, 25, text="S", fill="#e8f2fb", font=("Arial", 17, "bold"))
        self.x0, self.x1 = 34, w - 14
        self.y0, self.y1 = 25, 38
        sw = (self.x1 - self.x0) / float(self.N)
        self.segs = []
        for i in range(self.N):
            xa = self.x0 + i * sw
            red = i >= int(round(self.S9 * self.N))
            on = "#ff5a3c" if red else "#35d6ff"
            off = "#2a1411" if red else "#0f2530"
            self.segs.append((self.create_rectangle(xa + 0.6, self.y0, xa + sw - 0.6, self.y1, fill=off, outline=""),
                              on, off))
        # scala sopra la barra
        for f, label in S_TICKS:
            x = self.x0 + (self.x1 - self.x0) * f
            red = f > self.S9 + 1e-6
            col = "#ff6a4c" if red else "#dfe9f2"
            self.create_line(x, 17, x, 22, fill=col)
            self.create_text(x, 11, text=label, fill=col, font=("Arial", 7, "bold"))
        self.create_line(self.x0, 22, self.x1, 22, fill="#4d5d70")
        self.create_text(self.x1, h - 9, text="dB", anchor="e", fill="#6b7d93", font=("Arial", 6, "bold"))
        self.update_value(0.0, smooth=False)

    def update_value(self, v, smooth=True):
        v = min(max(float(v), 0.0), 1.0)
        if smooth:
            self.value += (v - self.value) * (0.55 if v > self.value else 0.25)
        else:
            self.value = v
        if self.value >= self.peak:
            self.peak = self.value
        else:
            self.peak = max(self.value, self.peak - 0.01)
        lit = int(round(self.value * self.N))
        pk = int(round(self.peak * self.N)) - 1
        if lit == self._lit and pk == self._pk:
            return
        self._lit, self._pk = lit, pk
        for i, (item, on, off) in enumerate(self.segs):
            if i < lit:
                self.itemconfigure(item, fill=on)
            elif i == pk and pk >= lit and pk > 0:
                self.itemconfigure(item, fill="#ffffff")   # tenuta del picco
            else:
                self.itemconfigure(item, fill=off)


VU_TICKS = [(-40, "-40"), (-20, "-20"), (-10, "-10"), (-5, "-5"), (0, "0"), (3, "+3")]
ALC_TICKS = [(0, "0"), (20, "20"), (40, "40"), (60, "60"), (80, "80"), (100, "100")]
S_TICKS = ([(0.47 * n / 9.0, str(n)) for n in (1, 3, 5, 7, 9)] +
           [(0.47 + 0.53 * k / 3.0, "+%d" % (20 * k)) for k in (1, 2, 3)])


# ------------------------------------------------------------------ applicazione
class App:
    def __init__(self, root):
        self.root = root
        self.engine = AudioDSPEngine()
        self.radio = RadioCATController()
        self.radio.start()
        raw = self._load_config()
        self._win_pos = raw.get("win_pos") if isinstance(raw.get("win_pos"), list) else None
        if isinstance(raw.get("profiles"), dict):
            self._profiles = {str(k): v for k, v in raw["profiles"].items() if isinstance(v, dict)}
            self.active_rig = 2 if int(raw.get("active_rig", 1) or 1) == 2 else 1
            self.cfg = dict(self._profiles.get(str(self.active_rig), {}))
            self.cfg["lang"] = raw.get("lang", "IT")
        else:                                  # vecchio formato: tutto il file e' il RIG 1
            self._profiles = {"1": raw}
            self.active_rig = 1
            self.cfg = raw
        self.lang = self.cfg.get("lang", "IT")
        self.tx_on = False
        self.tx_start = 0.0
        self.tot_alarm_until = 0.0
        self._joy_down = False
        self._joy_learn_until = 0.0
        self._joy_base = 0
        self._vox_active = False       # il TX in corso e' stato avviato dal VOX
        self._vox_above = None
        self._vox_hang_until = 0.0
        self.keyer_active = None
        self.keyer_paths = list(self.cfg.get("keyer", [""] * 4)) + [""] * 4
        self.keyer_paths = self.keyer_paths[:4]
        self._regs = []          # (widget, key, option)
        self._key_down = False
        self._hk_handles = []
        self._global_hk = False
        self._status_key = ("st_ready", "")
        self._restart_job = None
        self.rec_slot = None
        self._tabs = []
        self.fx_vars = {}
        self.fx_scales = {}
        self.eq_user = [self._valid_eq(v) for v in (list(self.cfg.get("eq_user", [])) + [None, None])[:2]]
        self._omni_pending = False
        self._omni_event = threading.Event()
        self.beep_active = False
        self.eq_active = None
        self._eq_busy = False
        self.eq_leds = {}

        root.title(APP_NAME)
        root.configure(bg=BG)
        root.minsize(940, 560)
        self._set_icon()
        self._style()
        self._build()
        self._build_menu()
        self._refresh_devices()
        self._apply_cfg_to_ui()
        self.apply_language()
        self._bind_hotkey()
        root.protocol("WM_DELETE_WINDOW", self.on_close)
        if sd is None:
            self.set_status("err_nosd", SD_ERROR, error=True)
        self._tick_fast()
        self._tick_slow()
        if self.var_omni_auto.get() and self.cb_catmode.get() == "OMNIRIG":
            self._launch_omnirig()
        else:
            self.apply_cat()
        # finestra in alto, centrata: la barra delle applicazioni di Windows resta libera
        try:
            root.update_idletasks()
            if self._pos_visible(self._win_pos):          # ultima posizione usata (anche su un altro monitor)
                root.geometry("+%d+%d" % (int(self._win_pos[0]), int(self._win_pos[1])))
            else:
                root.geometry("+%d+0" % max(0, (root.winfo_screenwidth() - root.winfo_reqwidth()) // 2))
        except Exception:
            pass
        # avvio automatico dell'audio, come premendo AVVIA AUDIO
        if self.var_autoaudio.get():
            root.after(700, self._auto_start_audio)

    def _auto_start_audio(self):
        if not self.engine.running:
            self.start_audio(auto=True)
        self._refresh_audio_btn()

    # --- config
    def _load_config(self):
        try:
            with open(CONFIG_PATH, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}

    def _virtual_screen(self):
        """(x, y, larghezza, altezza) dell'insieme di tutti i monitor."""
        try:
            gm = ctypes.windll.user32.GetSystemMetrics
            w, h = gm(78), gm(79)
            if w > 0 and h > 0:
                return gm(76), gm(77), w, h
        except Exception:
            pass
        return 0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight()

    def _pos_visible(self, pos):
        """True se la posizione salvata e' ancora su un monitor presente (es. il secondo monitor e' collegato)."""
        try:
            x, y = int(pos[0]), int(pos[1])
            vx, vy, vw, vh = self._virtual_screen()
            return vx - 200 < x < vx + vw - 150 and vy - 10 <= y < vy + vh - 80
        except Exception:
            return False

    def _remember_pos(self):
        try:
            if self.root.state() == "normal":
                pos = [self.root.winfo_x(), self.root.winfo_y()]
                if self._pos_visible(pos):
                    self._win_pos = pos
        except Exception:
            pass

    def _save_config(self):
        self._profiles[str(self.active_rig)] = self._collect_cfg()
        self._remember_pos()
        out = {"lang": self.lang, "active_rig": self.active_rig, "profiles": self._profiles}
        if self._win_pos:
            out["win_pos"] = self._win_pos
        try:
            with open(CONFIG_PATH, "w", encoding="utf-8") as f:
                json.dump(out, f, indent=2, ensure_ascii=False)
        except Exception:
            pass

    def _collect_cfg(self):
        """Tutte le impostazioni del RIG attivo (audio, CAT, PTT, DSP, EQ, effetti, beep, keyer)."""
        c = {
            "lang": self.lang,
            "input": self.cb_in.get(), "output": self.cb_out.get(),
            "monitor": self.cb_mon.get(), "monitor_on": bool(self.var_mon.get()),
            "gate": self.sc_gate.get(), "comp": self.sc_comp.get(),
            "tx_db": self.sc_level.get(), "mic_db": self.sc_mic.get(),
            "alc_cmd": self.var_alc.get(), "alc_full": self.var_alcfull.get(), "bp": bool(self.var_bp.get()), "bp2": bool(self.var_bp2.get()),
            "eq": [s.get() for s in self.eq_scales],
            "cat_mode": self.cb_catmode.get(), "port": self.cb_port.get(),
            "rig": 2 if self.cb_rig.get() == "Rig 2" else 1,
            "baud": self.cb_baud.get(), "protocol": self.cb_proto.get(),
            "civ": self.var_civ.get(), "latch": bool(self.var_latch.get()),
            "joy_dev": self._joy_sel_id(), "joy_btn": self.cb_joybtn.get(),
            "vox": bool(self.var_vox.get()), "vox_thr": self.sc_vox_thr.get(),
            "vox_hang": self.sc_vox_hang.get(), "vox_delay": self.sc_vox_delay.get(),
            "hotkey": self.cb_hk.get(), "tot": self.var_tot.get(),
            "keyer": self.keyer_paths,
            "omni_auto": bool(self.var_omni_auto.get()),
            "auto_audio": bool(self.var_autoaudio.get()),
            "block": self._block_value(),
            "eq_user": self.eq_user,
            "eq_active": self.eq_active,
            "roger": {"on": bool(self.var_roger_on.get()), "type": self._beep_kind(),
                      "effect": self._beep_effect(), "freq": self.sc_bfreq.get(),
                      "dur": self.sc_bdur.get(), "amt": self.sc_bamt.get(),
                      "pause": self.sc_bpause.get(), "level": self.sc_blevel.get()},
            "fx": {n: dict({"on": bool(self.fx_vars[n].get())},
                           **{q[0]: float(self.fx_scales[(n, q[0])].get()) for q in FX_PARAMS[n]})
                   for n in FX_ORDER},
        }
        return c

    # --- due rig con impostazioni diverse
    def switch_rig(self, n):
        n = 2 if int(n) == 2 else 1
        if n == self.active_rig:
            self.var_rig.set(n)
            return
        if (self.tx_on or self.rec_slot is not None or self.keyer_active is not None or self.beep_active):
            self.var_rig.set(self.active_rig)
            self.set_status("rig_busy", error=True)
            return
        self._profiles[str(self.active_rig)] = self._collect_cfg()
        new = self._profiles.get(str(n))
        fresh = new is None
        if fresh:                                # primo uso: parte dalle impostazioni attuali
            new = json.loads(json.dumps(self._profiles[str(self.active_rig)]))
        self.active_rig = n
        self.cfg = dict(new)
        self.cfg["lang"] = self.lang
        self.keyer_paths = (list(self.cfg.get("keyer", [""] * 4)) + [""] * 4)[:4]
        for i in range(4):
            p = self.keyer_paths[i]
            self.keyer_lbl[i].configure(text=os.path.basename(p) if p else self.tr("no_file"))
        self.eq_user = [self._valid_eq(v) for v in (list(self.cfg.get("eq_user", [])) + [None, None])[:2]]
        was = self._rescan_devices(restart=False)     # rilegge anche le periferiche collegate dopo l'avvio
        self._apply_cfg_to_ui()
        self._refresh_user_btns()
        self._bind_hotkey()
        self.apply_cat(restart_omnirig=True)
        if was:
            self.start_audio(auto=True)
        self.var_rig.set(n)
        self._save_config()
        self.set_status("rig_new" if fresh else "rig_switched", "RIG %d" % n)

    # --- traduzioni
    def tr(self, key, *args):
        s = I18N[self.lang].get(key, key)
        return s % args if args else s

    def reg(self, widget, key, option="text"):
        self._regs.append((widget, key, option))
        return widget

    def apply_language(self):
        for w, key, opt in self._regs:
            try:
                w.configure(**{opt: self.tr(key)})
            except Exception:
                pass
        for i in range(4):
            self._refresh_keyer_row(i)
        self._refresh_audio_btn()
        self._refresh_ptt_ui()
        self._refresh_user_btns()
        try:
            self._refresh_joys()   # aggiorna anche la voce "Nessuno" nella lingua scelta
        except AttributeError:
            pass
        self._refresh_beep_labels()
        self._refresh_voice_presets()
        self._refresh_tabs()
        self._refresh_menu()
        try:
            self._set_win.title(self.tr("settings"))
        except Exception:
            pass
        self._update_fx_panel()
        self.set_status(*self._status_key)

    def on_lang(self, _e=None):
        self.lang = self.cb_lang.get()
        self.apply_language()

    # --- stile
    def _style(self):
        st = ttk.Style()
        try:
            st.theme_use("clam")
        except Exception:
            pass
        st.configure("TCombobox", fieldbackground=PANEL, background=PANEL,
                     foreground=AMBER, arrowcolor=AMBER, bordercolor=DIM,
                     lightcolor=PANEL, darkcolor=PANEL, selectbackground=PANEL,
                     selectforeground=AMBER)
        st.map("TCombobox", fieldbackground=[("readonly", PANEL)],
               foreground=[("readonly", AMBER)], selectbackground=[("readonly", PANEL)],
               selectforeground=[("readonly", AMBER)])
        st.configure("TNotebook", background=FACE, borderwidth=0, tabmargins=(2, 3, 2, 0))
        st.configure("TNotebook.Tab", background=BTN_BG, foreground=BTN_FG,
                     padding=(8, 3), font=("Arial", 8, "bold"))
        st.map("TNotebook.Tab", background=[("selected", FACE_HI)], foreground=[("selected", INK)])
        self.root.option_add("*TCombobox*Listbox.background", PANEL)
        self.root.option_add("*TCombobox*Listbox.foreground", AMBER)
        self.root.option_add("*TCombobox*Listbox.selectBackground", DIM)

    # --- widget helper: finestre di dialogo (tema scuro)
    def _frame(self, parent, key, **grid):
        f = tk.LabelFrame(parent, bg=PANEL, fg=AMBER, font=FONT_B, bd=2,
                          relief="groove", labelanchor="nw")
        self.reg(f, key)
        f.grid(sticky="nsew", padx=5, pady=4, **grid)
        return f

    def _label(self, parent, key=None, text="", **kw):
        l = tk.Label(parent, bg=PANEL, fg=AMBER, font=FONT, text=text, **kw)
        if key:
            self.reg(l, key)
        return l

    def _button(self, parent, key=None, command=None, text="", **kw):
        b = tk.Button(parent, text=text, command=command, bg="#3a2e1c", fg=AMBER,
                      activebackground=DIM, activeforeground="#000", font=FONT_B,
                      relief="raised", bd=2, **kw)
        if key:
            self.reg(b, key)
        return b

    def _check(self, parent, var, command=None, key=None):
        c = tk.Checkbutton(parent, variable=var, command=command, bg=PANEL, fg=AMBER,
                           selectcolor=BG, activebackground=PANEL, activeforeground=AMBER, font=FONT)
        if key:
            self.reg(c, key)
        return c

    def _scale(self, parent, lo, hi, cmd, orient="horizontal", **kw):
        return tk.Scale(parent, from_=lo, to=hi, orient=orient, command=cmd, bg=PANEL,
                        fg=AMBER, troughcolor=BG, highlightthickness=0,
                        activebackground=AMBER, font=("Consolas", 8), **kw)

    # --- widget helper: frontale del rack (tema alluminio)
    def _flabel(self, parent, key=None, text="", **kw):
        l = tk.Label(parent, bg=FACE, fg=INK, font=("Arial", 8, "bold"), text=text, **kw)
        if key:
            self.reg(l, key)
        return l

    def _fbutton(self, parent, key=None, command=None, text="", **kw):
        b = tk.Button(parent, text=text, command=command, bg=BTN_BG, fg=BTN_FG,
                      activebackground="#4a4038", activeforeground=BTN_FG,
                      font=("Arial", 8, "bold"), relief="raised", bd=2, **kw)
        if key:
            self.reg(b, key)
        return b

    def _ftoggle(self, parent, key, var, command=None):
        c = tk.Checkbutton(parent, variable=var, command=command, indicatoron=False,
                           bg=BTN_BG, fg=BTN_FG, selectcolor="#b36a14", activebackground="#4a4038",
                           activeforeground=BTN_FG, font=("Arial", 8, "bold"), relief="raised",
                           bd=2, padx=8, pady=3)
        self.reg(c, key)
        return c

    def _fader(self, parent, lo, hi, cmd, length=88, res=1, **kw):
        return tk.Scale(parent, from_=hi, to=lo, resolution=res, orient="vertical", length=length,
                        width=15, sliderlength=22, bg=FACE, fg=INK, troughcolor="#1a1713",
                        activebackground=FACE_HI, highlightthickness=0, bd=0, relief="flat",
                        sliderrelief="raised", font=("Consolas", 8), command=cmd, **kw)

    def _module(self, parent, row, key, tag):
        """Un modulo rack: staffe laterali in alluminio spazzolato, frontale e targhetta."""
        outer = tk.Frame(parent, bg=RACK_BG)
        outer.grid(row=row, column=0, sticky="ew", pady=(0, 3))
        outer.columnconfigure(1, weight=1)
        RackEar(outer).grid(row=0, column=0, sticky="ns")
        face = tk.Frame(outer, bg=FACE, highlightbackground=FACE_HI, highlightthickness=1)
        face.grid(row=0, column=1, sticky="nsew")
        RackEar(outer).grid(row=0, column=2, sticky="ns")
        face.columnconfigure(0, weight=1)
        hdr = tk.Frame(face, bg=FACE)
        hdr.grid(row=0, column=0, sticky="ew", padx=12, pady=(3, 0))
        tk.Label(hdr, text=tag, bg=FACE, fg=INK_DIM, font=("Arial", 8, "bold")).pack(side="left")
        t = tk.Label(hdr, bg=FACE, fg=INK, font=("Georgia", 9, "bold italic"))
        self.reg(t, key)
        t.pack(side="left", padx=8)
        tk.Frame(hdr, bg=FACE_LO, height=2).pack(side="left", fill="x", expand=True)
        body = tk.Frame(face, bg=FACE)
        body.grid(row=1, column=0, sticky="nsew", padx=12, pady=(2, 5))
        return body

    # --- costruzione GUI
    def _build(self):
        r = self.root
        self._make_led_images()
        r.columnconfigure(1, weight=1)
        r.rowconfigure(0, weight=1)
        WoodPanel(r).grid(row=0, column=0, sticky="ns")
        WoodPanel(r).grid(row=0, column=2, sticky="ns")
        rack = tk.Frame(r, bg=RACK_BG)
        rack.grid(row=0, column=1, sticky="nsew", pady=2)
        rack.columnconfigure(0, weight=1)

        # ---------------- VM-1: display (VU | nixie + S-meter | ALC)
        b = self._module(rack, 0, "mod_display", "VM-1")
        b.columnconfigure(0, weight=1)
        b.columnconfigure(1, weight=0)
        b.columnconfigure(2, weight=1)
        self.vu = VintageMeter(b, -40, 3, VU_TICKS, 0, "VU", "MIC IN  dB", peak=True)
        self.vu.grid(row=0, column=0, padx=8)
        mid = tk.Frame(b, bg=FACE)
        mid.grid(row=0, column=1)
        self.nixie = FTDXDisplay(mid)
        self.nixie.pack()
        srow = tk.Frame(mid, bg=FACE)
        srow.pack(pady=(6, 0))
        self.smeter = BarSMeter(srow)
        self.smeter.pack(side="left")
        rigf = tk.Frame(srow, bg=FACE)
        rigf.pack(side="left", padx=(10, 0))
        self.var_rig = tk.IntVar(value=self.active_rig)
        for k in (1, 2):
            cell = tk.Frame(rigf, bg=FACE)
            cell.pack(side="left", padx=3)
            self.led_rig = getattr(self, "led_rig", {})
            self.led_rig[k] = Led(cell)
            self.led_rig[k].pack(side="top", pady=(0, 3))
            tk.Radiobutton(cell, text="RIG %d" % k, variable=self.var_rig, value=k, indicatoron=False,
                           command=lambda kk=k: self.switch_rig(kk), bg=BTN_BG, fg=BTN_FG, selectcolor="#b36a14",
                           activebackground="#4a4038", activeforeground=BTN_FG, font=("Arial", 10, "bold"),
                           relief="raised", bd=3, width=6, pady=5).pack(side="top")
        self.lbl_raw = tk.Label(mid, text="", bg=FACE, fg=INK_DIM, font=("Consolas", 8),
                                anchor="center", justify="center")
        self.lbl_raw.pack(pady=(1, 0))
        self.lbl_status = tk.Label(mid, text="", bg=FACE, fg=INK, font=("Consolas", 8, "bold"),
                                   height=2, width=62, wraplength=470, justify="center", anchor="n")
        self.lbl_status.pack()
        self.alc = VintageMeter(b, 0, 100, ALC_TICKS, 80, "ALC", "RADIO")
        self.alc.grid(row=0, column=2, padx=8)

        # ---------------- VM-2: ingresso microfonico e DSP
        b = self._module(rack, 1, "audio", "VM-2")
        b.columnconfigure(1, weight=1)
        kn = tk.Frame(b, bg=FACE)
        kn.grid(row=0, column=0, sticky="w")
        specs = (("k_gate", "sc_gate", -80, -10, -50, lambda v: "%d dB" % v),
                 ("k_comp", "sc_comp", 0, 100, 30, lambda v: "%d %%" % v),
                 ("k_mic", "sc_mic", -20, 40, 0, lambda v: "%+d dB" % v),
                 ("k_tx", "sc_level", -60, 0, -24, lambda v: "%d dB" % v))
        for i, (key, attr, lo, hi, df, fm) in enumerate(specs):
            col = tk.Frame(kn, bg=FACE)
            col.grid(row=0, column=i, padx=3)
            self._flabel(col, key).pack()
            k = Knob(col, lo, hi, self.on_params, fm, df)
            k.pack()
            setattr(self, attr, k)
        # strumenti a led accanto alle manopole: intervento del gate e riduzione del compressore
        for j, (attr, txt, vmax, tk_) in enumerate((("bar_gate", "GATE", 40, (0, 10, 20, 30, 40)),
                                                    ("bar_comp", "COMP GR", 20, (0, 3, 6, 10, 20)),
                                                    ("bar_out", "OUT", 40,
                                                     ((0, "-40"), (20, "-20"), (30, "-10"), (40, "0"))))):
            col = tk.Frame(kn, bg=FACE)
            col.grid(row=0, column=4 + j, padx=(8 if j == 0 else 0, 0), sticky="n")
            self._flabel(col, text=txt).pack()
            bar = LedBar(col, vmax, tk_, rev=(attr == "bar_out"), clip=(attr == "bar_out"))
            bar.pack(pady=(10, 0))
            setattr(self, attr, bar)
        tg = tk.Frame(b, bg=FACE)
        tg.grid(row=0, column=1, padx=10)
        self.var_bp = tk.IntVar(value=1)
        row = tk.Frame(tg, bg=FACE)
        row.pack(fill="x", pady=2)
        self.led_bp = Led(row)
        self.led_bp.pack(side="left", padx=(0, 4))
        self._ftoggle(row, "bp", self.var_bp, lambda: self._bp_pick(1)).pack(side="left", fill="x", expand=True)
        self.var_bp2 = tk.IntVar(value=0)
        row = tk.Frame(tg, bg=FACE)
        row.pack(fill="x", pady=2)
        self.led_bp2 = Led(row)
        self.led_bp2.pack(side="left", padx=(0, 4))
        self._ftoggle(row, "bp2", self.var_bp2, lambda: self._bp_pick(2)).pack(side="left", fill="x", expand=True)
        self.var_mon = tk.IntVar(value=0)
        row = tk.Frame(tg, bg=FACE)
        row.pack(fill="x", pady=2)
        self.led_mon = Led(row)
        self.led_mon.pack(side="left", padx=(0, 4))
        self._ftoggle(row, "mon_on", self.var_mon, self.on_params).pack(side="left", fill="x", expand=True)
        row = tk.Frame(tg, bg=FACE)
        row.pack(fill="x", pady=(8, 2))
        self.led_audio = Led(row)
        self.led_audio.pack(side="left", padx=(0, 4))
        self.btn_audio = self._fbutton(row, command=self.toggle_audio, width=16)
        self.btn_audio.pack(side="left", fill="x", expand=True, ipady=3)
        self.fxpanel = FxPanel(b)
        self.fxpanel.grid(row=0, column=2, padx=(10, 0))

        # ---------------- VM-3: equalizzatore ed effetti (voice changer ultimo a destra)
        b = self._module(rack, 2, "mod_fx", "VM-3")
        b.columnconfigure(0, weight=1)
        self.nb_main = ttk.Notebook(b)
        self.nb_main.grid(row=0, column=0, sticky="nsew")
        spf = tk.Frame(b, bg=FACE, width=SIDE_W, height=SIDE_H)
        spf.grid(row=0, column=1, padx=(10, 0), sticky="e")
        spf.grid_propagate(False)
        spf.pack_propagate(False)
        self.spec_w = SpectrumDisplay(spf)
        self.spec_w.pack(pady=(4, 0))
        tk.Label(spf, text="TX SPECTRUM", bg=FACE, fg=INK, font=("Arial", 8, "bold")).pack(pady=(2, 0))
        fe = tk.Frame(self.nb_main, bg=FACE)
        self.nb_main.add(fe, text="")
        self._tabs.append((self.nb_main, fe, "eq_tab"))
        self.eq_scales = []
        for i in range(10):
            col = tk.Frame(fe, bg=FACE)
            col.grid(row=0, column=i, padx=7, pady=3)
            s_ = self._fader(col, -12, 12, lambda v, ix=i: self.on_eq(ix), length=88)
            s_.pack()
            tk.Label(col, text=EQ_LABELS[i], bg=FACE, fg=INK, font=("Consolas", 8, "bold")).pack()
            self.eq_scales.append(s_)
        pf = tk.Frame(fe, bg=FACE)
        pf.grid(row=0, column=10, padx=18, pady=3, sticky="n")
        self._flabel(pf, "presets").grid(row=0, column=0, columnspan=3, pady=(0, 3))
        self._flabel(pf, "user_hdr").grid(row=0, column=3, pady=(0, 3))

        def preset_cell(row, col, tag, cmd, text="", width=10):
            f = tk.Frame(pf, bg=FACE)
            f.grid(row=row, column=col, padx=1, pady=1, sticky="w")
            led = Led(f)
            led.pack(side="left", padx=(0, 3))
            btn = self._fbutton(f, command=cmd, text=text, width=width)
            btn.configure(font=("Arial", 8, "bold"))
            btn.pack(side="left")
            self.eq_leds[tag] = led
            return btn

        presets = (("FLAT", "FLAT"), ("DX", "DX"), ("RAGCHEW", "RAGCHEW"), ("FM", "FM / VHF"),
                   ("CONTEST", "CONTEST"), ("WARM", "WARM"), ("BRIGHT", "BRIGHT"), ("AM", "AM/HI-FI"),
                   ("NET", "NET / QSO"), ("LOWCUT", "LOW CUT"), ("DESS", "DE-ESS"), ("QRM", "QRM POWER"),
                   ("VOCEF", "VOCE F"), ("ANTIBOOM", "ANTI-BOOM"))
        for k, (name, label) in enumerate(presets):
            preset_cell(1 + k % 5, k // 5, name, lambda n=name: self.set_preset(n), label)
        # preset utente: SALVA memorizza i fader attuali, USER richiama
        self.user_btns, self.user_save_btns = [], []
        for u in range(2):
            ub = preset_cell(1 + 2 * u, 3, "U%d" % u, lambda ix=u: self.recall_user_eq(ix), width=16)
            sb = self._fbutton(pf, command=lambda ix=u: self.save_user_eq(ix), width=16)
            sb.configure(font=("Arial", 8, "bold"))
            sb.grid(row=2 + 2 * u, column=3, pady=1, padx=(19, 1), sticky="w")
            self.user_btns.append(ub)
            self.user_save_btns.append(sb)
        hint = tk.Label(pf, bg=FACE, fg=INK_DIM, font=("Arial", 8), justify="left")
        self.reg(hint, "user_hint")
        hint.grid(row=5, column=3, padx=(19, 1), sticky="w")
        self._build_fx(self.nb_main)

        # ---------------- VM-4: PTT e voice keyer
        b = self._module(rack, 3, "mod_tx", "VM-4")
        b.columnconfigure(1, weight=1)    # il voice keyer sta al centro dello spazio libero
        b.columnconfigure(2, weight=0)
        left = tk.Frame(b, bg=FACE)
        left.grid(row=0, column=0, padx=(0, 14), sticky="nsew")
        left.rowconfigure(1, weight=1)
        left.columnconfigure(0, weight=1)
        hd = tk.Frame(left, bg=FACE)
        hd.grid(row=0, column=0, sticky="ew")
        self._flabel(hd, text=" PTT ").pack(side="left")
        self.btn_ptt = tk.Button(left, text="PTT", font=("Georgia", 14, "bold"), width=26,
                                 bg=BTN_BG, fg=BTN_FG, activebackground=BTN_BG,
                                 activeforeground=BTN_FG, relief="raised", bd=5)
        self.btn_ptt.grid(row=1, column=0, sticky="nsew", pady=(2, 3))
        self.btn_ptt.bind("<ButtonPress-1>", self._ptt_press)
        self.btn_ptt.bind("<ButtonRelease-1>", self._ptt_release)
        self.var_latch = tk.IntVar(value=0)
        self._ftoggle(hd, "latch", self.var_latch, self.on_latch).pack(side="right")
        self.var_vox = tk.IntVar(value=0)
        vf = tk.Frame(hd, bg=FACE)
        vf.pack(side="right", padx=(0, 6))
        self.led_vox = Led(vf)
        self.led_vox.pack(side="left", padx=(0, 3))
        self._ftoggle(vf, "vox_on", self.var_vox, self.on_vox).pack(side="left")
        kf = tk.Frame(b, bg=FACE)
        kf.grid(row=0, column=1, sticky="ns")
        self._flabel(kf, "keyer").grid(row=0, column=0, columnspan=4, sticky="w")
        self.rec_lbl = tk.Label(kf, text="\u25cf REC", bg=FACE, fg=FACE, font=("Arial", 11, "bold"))
        self.rec_lbl.grid(row=0, column=0, columnspan=4, sticky="e", padx=6)
        self.keyer_lbl, self.keyer_btn, self.rec_btn = [], [], []
        for i in range(4):
            slot = tk.Frame(kf, bg=FACE, highlightbackground=FACE_LO, highlightthickness=1)
            slot.grid(row=1, column=i, padx=3, pady=(2, 0), sticky="n")
            ll = tk.Label(slot, bg="#0b0705", fg=AMBER, font=("Consolas", 8), anchor="w", width=15)
            ll.pack(fill="x", padx=3, pady=3)
            self._fbutton(slot, "load", lambda ix=i: self.load_keyer(ix)).pack(fill="x", padx=3, pady=1)
            rb = self._fbutton(slot, command=lambda ix=i: self.toggle_rec(ix))
            rb.pack(fill="x", padx=3, pady=1)
            bp = self._fbutton(slot, command=lambda ix=i: self.play_keyer(ix))
            bp.pack(fill="x", padx=3, pady=(1, 3))
            self.keyer_lbl.append(ll)
            self.keyer_btn.append(bp)
            self.rec_btn.append(rb)
        cf = tk.Frame(b, bg=FACE, height=SIDE_H)
        cf.grid(row=0, column=2, padx=(6, 0), sticky="e")
        cf.pack_propagate(False)
        cf.configure(width=170)
        self.clock_w = ClockDisplay(cf)
        self.clock_w.pack(pady=(4, 0))
        tk.Label(cf, text="LOCAL / UTC", bg=FACE, fg=INK, font=("Arial", 8, "bold")).pack(pady=(2, 0))
        sf = tk.Frame(b, bg=FACE, width=SIDE_W, height=SIDE_H)
        sf.grid(row=0, column=3, padx=(6, 0), sticky="e")
        sf.pack_propagate(False)
        self.scope_w = RetroScope(sf, size=118)
        self.scope_w.pack(pady=(4, 0))
        tk.Label(sf, text="VOICE SCOPE", bg=FACE, fg=INK, font=("Arial", 8, "bold")).pack(pady=(2, 0))

        self._build_settings()

    # --- finestra Impostazioni (audio, radio/CAT, PTT, generali)
    def _build_settings(self):
        win = tk.Toplevel(self.root)
        win.withdraw()
        win.configure(bg=BG)
        win.resizable(False, False)
        win.transient(self.root)
        win.protocol("WM_DELETE_WINDOW", self._close_settings)
        self._set_win = win
        nb = ttk.Notebook(win)
        nb.pack(fill="both", expand=True, padx=8, pady=(8, 4))
        self.nb_set = nb

        def page(key):
            f = tk.Frame(nb, bg=PANEL)
            nb.add(f, text="")
            self._tabs.append((nb, f, key))
            return f

        # --- audio
        fa = page("tab_audio")
        self.cb_in = ttk.Combobox(fa, state="readonly", width=52)
        self.cb_out = ttk.Combobox(fa, state="readonly", width=52)
        self.cb_mon = ttk.Combobox(fa, state="readonly", width=52)
        for i, (key, cb) in enumerate((("mic", self.cb_in), ("radio_out", self.cb_out),
                                       ("monitor", self.cb_mon))):
            self._label(fa, key).grid(row=i, column=0, sticky="w", padx=8, pady=5)
            cb.grid(row=i, column=1, sticky="ew", padx=4, pady=5)
            cb.bind("<<ComboboxSelected>>", self.on_audio_change)
        self._button(fa, "refresh", self._rescan_devices).grid(row=0, column=2, padx=8)
        self._label(fa, "buffer").grid(row=3, column=0, sticky="w", padx=8, pady=5)
        self.cb_block = ttk.Combobox(fa, values=BLOCK_CHOICES, state="readonly", width=16)
        self.cb_block.set(BLOCK_CHOICES[0])
        self.cb_block.grid(row=3, column=1, sticky="w", padx=4)
        self.cb_block.bind("<<ComboboxSelected>>", self.on_audio_change)
        self._label(fa, "dev_hint").grid(row=4, column=0, columnspan=3, sticky="w", padx=8, pady=(6, 8))

        # --- radio / CAT
        fc = page("tab_cat")
        self.cb_catmode = ttk.Combobox(fc, values=CAT_MODES, state="readonly", width=16)
        self.cb_rig = ttk.Combobox(fc, values=["Rig 1", "Rig 2"], state="readonly", width=16)
        self.cb_rig.set("Rig 1")
        self.cb_port = ttk.Combobox(fc, state="readonly", width=16)
        self.cb_baud = ttk.Combobox(fc, values=BAUDS, state="readonly", width=16)
        self.cb_proto = ttk.Combobox(fc, values=PROTOCOLS, state="readonly", width=16)
        self.var_civ = tk.StringVar(value="94")
        ent = tk.Entry(fc, textvariable=self.var_civ, width=18, bg=BG, fg=AMBER,
                       insertbackground=AMBER, font=FONT)
        self.var_alc = tk.StringVar(value="RM4;")
        ent_alc = tk.Entry(fc, textvariable=self.var_alc, width=18, bg=BG, fg=AMBER,
                           insertbackground=AMBER, font=FONT)
        self.ent_alc = ent_alc
        self.var_alcfull = tk.StringVar(value="")
        ent_full = tk.Entry(fc, textvariable=self.var_alcfull, width=18, bg=BG, fg=AMBER,
                            insertbackground=AMBER, font=FONT)
        self.ent_full = ent_full
        rows = (("cat_mode", self.cb_catmode), ("rig", self.cb_rig), ("port", self.cb_port),
                ("baud", self.cb_baud), ("proto", self.cb_proto), ("civ", ent),
                ("alc_cmd", ent_alc), ("alc_full", ent_full))
        for i, (key, w) in enumerate(rows):
            self._label(fc, key).grid(row=i, column=0, sticky="w", padx=8, pady=3)
            w.grid(row=i, column=1, padx=4, pady=3, sticky="ew")
        self.ent_civ = ent
        for cb in (self.cb_catmode, self.cb_rig, self.cb_port, self.cb_baud, self.cb_proto):
            cb.bind("<<ComboboxSelected>>", self.on_cat_change)
        self.var_omni_auto = tk.IntVar(value=1)
        self._check(fc, self.var_omni_auto, key="omni_auto").grid(row=8, column=0, columnspan=2,
                                                                  sticky="w", padx=8, pady=2)
        self._button(fc, "connect", self.apply_cat).grid(row=9, column=0, columnspan=2,
                                                         pady=8, padx=8, sticky="ew")
        self.lbl_admin = self._label(fc, "omni_admin")
        self.lbl_admin.configure(fg="#ff6a3c", wraplength=330, justify="left")
        self.lbl_admin.grid(row=10, column=0, columnspan=2, sticky="w", padx=8, pady=(0, 6))
        self._refresh_ports()
        self._update_cat_widgets()

        # --- PTT
        fp = page("tab_ptt")
        self._label(fp, "hotkey").grid(row=0, column=0, sticky="w", padx=8, pady=8)
        self.cb_hk = ttk.Combobox(fp, values=HOTKEYS, state="readonly", width=10)
        self.cb_hk.grid(row=0, column=1, padx=4, sticky="w")
        self.cb_hk.bind("<<ComboboxSelected>>", lambda e: self._bind_hotkey())
        self._label(fp, "tot").grid(row=1, column=0, sticky="w", padx=8, pady=8)
        self.var_tot = tk.StringVar(value="180")
        tk.Entry(fp, textvariable=self.var_tot, width=10, bg=BG, fg=AMBER,
                 insertbackground=AMBER, font=FONT).grid(row=1, column=1, padx=4, sticky="w")
        self._check(fp, self.var_latch, self.on_latch, "latch").grid(row=2, column=0, columnspan=2,
                                                                     sticky="w", padx=8, pady=8)
        self._check(fp, self.var_vox, self.on_vox, "vox_on").grid(row=3, column=0, columnspan=2,
                                                                  sticky="w", padx=8, pady=(8, 2))
        for r, (key, attr, lo, hi, df, res) in enumerate((("vox_thr", "sc_vox_thr", -60, -10, -35, 1),
                                                          ("vox_hang", "sc_vox_hang", 200, 3000, 800, 50),
                                                          ("vox_delay", "sc_vox_delay", 0, 300, 20, 5))):
            self._label(fp, key).grid(row=4 + r, column=0, sticky="w", padx=8, pady=2)
            sc = self._scale(fp, lo, hi, None, length=170, resolution=res)
            sc.set(df)
            sc.grid(row=4 + r, column=1, padx=4, sticky="w")
            setattr(self, attr, sc)
        hint = self._label(fp, "vox_hint", justify="left")
        hint.grid(row=7, column=0, columnspan=2, sticky="w", padx=8, pady=(6, 4))
        # --- PTT da joystick / gamepad / HID con pulsanti
        self._label(fp, "joy_dev").grid(row=8, column=0, sticky="w", padx=8, pady=(10, 2))
        jf = tk.Frame(fp, bg=PANEL)
        jf.grid(row=8, column=1, sticky="w", padx=4, pady=(10, 2))
        self.cb_joy = ttk.Combobox(jf, state="readonly", width=26)
        self.cb_joy.pack(side="left")
        self._button(jf, "joy_refresh", self._refresh_joys).pack(side="left", padx=4)
        self._label(fp, "joy_btn").grid(row=9, column=0, sticky="w", padx=8, pady=2)
        jb = tk.Frame(fp, bg=PANEL)
        jb.grid(row=9, column=1, sticky="w", padx=4, pady=2)
        self.cb_joybtn = ttk.Combobox(jb, values=[str(i) for i in range(1, 33)], state="readonly", width=5)
        self.cb_joybtn.set("1")
        self.cb_joybtn.pack(side="left")
        self._button(jb, "joy_learn", self._joy_learn).pack(side="left", padx=4)
        self._joy_ids = []
        self._refresh_joys()

        # --- generali
        fg = page("tab_gen")
        self._label(fg, "lang").grid(row=0, column=0, sticky="w", padx=8, pady=8)
        self.cb_lang = ttk.Combobox(fg, values=["IT", "EN"], width=6, state="readonly")
        self.cb_lang.set(self.cfg.get("lang", "IT"))
        self.cb_lang.grid(row=0, column=1, padx=4, sticky="w")
        self.cb_lang.bind("<<ComboboxSelected>>", self.on_lang)
        self.var_autoaudio = tk.IntVar(value=1)
        self._check(fg, self.var_autoaudio, key="auto_audio").grid(row=1, column=0, columnspan=2,
                                                                  sticky="w", padx=8, pady=8)
        self._button(fg, "save_now", self._save_now).grid(row=2, column=0, columnspan=2,
                                                          padx=8, pady=10, sticky="ew")

        bf = tk.Frame(win, bg=BG)
        bf.pack(fill="x", padx=8, pady=(0, 8))
        self._button(bf, "close", self._close_settings, width=12).pack(side="right")

    def open_settings(self, tab=0):
        w = self._set_win
        try:
            self.nb_set.select(tab)
            w.geometry("+%d+%d" % (self.root.winfo_rootx() + 80, self.root.winfo_rooty() + 40))
            w.deiconify()
            w.lift()
            w.focus_force()
        except Exception as e:
            log_error("Impostazioni: %s" % e)

    def _close_settings(self):
        self._set_win.withdraw()

    def open_manual(self, section=0):
        try:
            w = getattr(self, "_manual", None)
            if w is not None and w.winfo_exists():
                if w.lang == self.lang:
                    w.select(section)
                    w.lift()
                    return
                w.destroy()
            self._manual = ManualWindow(self, section)
        except Exception as e:
            log_error("Manuale: %s" % e)

    def open_hid_diag(self):
        try:
            w = getattr(self, "_hid_win", None)
            if w is not None and w.winfo_exists():
                w.lift()
                return
            self._hid_win = HidDiagWindow(self)
        except Exception as e:
            log_error("Diagnostica HID: %s" % e)

    def open_wizard(self):
        try:
            if getattr(self, "_wizard", None) is not None and self._wizard.winfo_exists():
                self._wizard.lift()
                return
            self._wizard = SetupWizard(self)
        except Exception as e:
            log_error("Wizard: %s" % e)

    def _save_now(self):
        self._save_config()
        self.set_status("set_saved")

    # --- dispositivi / porte
    def _rescan_devices(self, restart=True):
        """Pulsante AGGIORNA: rilegge le periferiche audio (anche quelle collegate dopo l'avvio)."""
        was = self.engine.running
        cur = (self.cb_in.get(), self.cb_out.get(), self.cb_mon.get())
        if was:
            if self.rec_slot is not None:
                self._finish_rec()
            if self.keyer_active is not None:
                self.stop_keyer()
            self.set_ptt(False)
            self.engine.stop()
        rescan_audio_devices()
        self._refresh_devices()
        for cb, old in zip((self.cb_in, self.cb_out, self.cb_mon), cur):
            v = match_device(old, list(cb["values"]))
            if v is not None:
                cb.set(v)
        self._refresh_audio_btn()
        if was and restart:
            self.start_audio(auto=True)
        return was

    def _refresh_devices(self):
        ins, outs = list_audio_devices()
        none = self.tr("no_default") if hasattr(self, "lang") else "(none)"
        self.cb_in["values"] = ins
        self.cb_out["values"] = outs
        self.cb_mon["values"] = [""] + outs
        for cb, vals in ((self.cb_in, ins), (self.cb_out, outs)):
            if cb.get() not in vals:
                cb.set(next((v for v in vals if "WASAPI" in v), vals[0] if vals else ""))
        if self.cb_mon.get() not in [""] + outs:
            self.cb_mon.set("")
        self._refresh_ports()

    def _refresh_joys(self):
        cur = self._joy_sel_id()
        devs = JoyPad.devices()
        self._joy_ids = [None] + [d[0] for d in devs]
        self.cb_joy["values"] = [self.tr("joy_none")] + ["%d: %s" % (d[0] + 1, d[1]) for d in devs]
        idx = self._joy_ids.index(cur) if cur in self._joy_ids else 0
        self.cb_joy.current(idx)

    def _joy_sel_id(self):
        try:
            i = self.cb_joy.current()
            return self._joy_ids[i] if i >= 0 else None
        except Exception:
            return None

    def _joy_learn(self):
        dev = self._joy_sel_id()
        if dev is None:
            self.set_status("joy_nolearn", error=True)
            return
        self._joy_base = JoyPad.buttons(dev) or 0
        self._joy_learn_until = time.time() + 8.0
        self.set_status("joy_learning")

    def _joy_tick(self):
        """Il pulsante del joystick fa da PTT come il tasto: premuto trasmette, rilasciato torna in RX."""
        dev = self._joy_sel_id()
        if dev is None:
            if self._joy_down:
                self._joy_down = False
                self._hk_release()
            return
        mask = JoyPad.buttons(dev)
        if mask is None:
            if self._joy_down:
                self._joy_down = False
                self._hk_release()
            return
        if time.time() < self._joy_learn_until:
            new = mask & ~self._joy_base
            if new:
                bit = (new & -new).bit_length()
                self.cb_joybtn.set(str(bit))
                self._joy_learn_until = 0.0
                self.set_status("joy_set", "%d" % bit)
            return
        try:
            bit = int(self.cb_joybtn.get()) - 1
        except ValueError:
            return
        down = bool(mask & (1 << bit))
        if down and not self._joy_down:
            self._joy_down = True
            self._hk_press()
        elif not down and self._joy_down:
            self._joy_down = False
            self._hk_release()

    def _refresh_ports(self):
        ports = []
        if serial is not None:
            try:
                for p in serial.tools.list_ports.comports():
                    d = (getattr(p, "description", "") or "").lower()
                    tag = " Enhanced" if "enhanced" in d else (" Standard" if "standard" in d else "")
                    ports.append(p.device + tag)
            except Exception:
                ports = []
        self.cb_port["values"] = ports
        if self.cb_port.get() not in ports:
            enh = [x for x in ports if x.endswith("Enhanced")]
            self.cb_port.set(enh[0] if enh else (ports[0] if ports else ""))

    def _apply_cfg_to_ui(self):
        c = self.cfg
        for cb, key in ((self.cb_in, "input"), (self.cb_out, "output"), (self.cb_mon, "monitor")):
            v = match_device(c.get(key), list(cb["values"]))
            if v is not None:
                cb.set(v)
        self.var_mon.set(1 if c.get("monitor_on") else 0)
        self.sc_gate.set(c.get("gate", -50))
        self.sc_comp.set(c.get("comp", 30))
        self.sc_level.set(c.get("tx_db", -24))
        self.sc_mic.set(c.get("mic_db", 0))
        self.var_alc.set(c.get("alc_cmd", "RM4;"))
        self.var_alcfull.set(str(c.get("alc_full", "")))
        self.var_bp.set(1 if c.get("bp", True) else 0)
        self.var_bp2.set(1 if c.get("bp2", False) else 0)
        if self.var_bp2.get():
            self.var_bp.set(0)
        for s, v in zip(self.eq_scales, c.get("eq", [0] * 10)):
            s.set(v)
        self.cb_catmode.set(c.get("cat_mode", "OFF"))
        self.cb_rig.set("Rig 2" if c.get("rig") == 2 else "Rig 1")
        saved_port = str(c.get("port", "")).split(" ")[0]
        for lab in list(self.cb_port["values"]):
            if saved_port and lab.split(" ")[0] == saved_port:
                self.cb_port.set(lab)
                break
        self.cb_baud.set(c.get("baud", "9600"))
        self.cb_proto.set(c.get("protocol", "KENWOOD_YAESU"))
        self.var_civ.set(c.get("civ", "94"))
        self.var_latch.set(1 if c.get("latch") else 0)
        self._refresh_joys()
        if c.get("joy_dev") in self._joy_ids:
            self.cb_joy.current(self._joy_ids.index(c.get("joy_dev")))
        self.cb_joybtn.set(str(c.get("joy_btn", "1")))
        self.sc_vox_thr.set(c.get("vox_thr", -35))
        self.sc_vox_hang.set(c.get("vox_hang", 800))
        self.sc_vox_delay.set(c.get("vox_delay", 20))
        self.var_vox.set(1 if c.get("vox") else 0)
        self.led_vox.set(bool(self.var_vox.get()))
        self.cb_hk.set(c.get("hotkey", "space"))
        self.var_tot.set(str(c.get("tot", "180")))
        for i in range(10):
            self.engine.set_eq(i, self.eq_scales[i].get())
        self._set_eq_active(c.get("eq_active"))
        self.on_params()
        self._update_cat_widgets()
        self.var_omni_auto.set(1 if c.get("omni_auto", True) else 0)
        self.var_autoaudio.set(1 if c.get("auto_audio", True) else 0)
        for v in BLOCK_CHOICES:
            if v.split()[0] == str(c.get("block", 512)):
                self.cb_block.set(v)
        for n in FX_ORDER:
            saved = c.get("fx", {}).get(n, {})
            self.fx_vars[n].set(1 if saved.get("on") else 0)
            for q in FX_PARAMS[n]:
                if q[0] in saved:
                    try:
                        self.fx_scales[(n, q[0])].set(saved[q[0]])
                    except Exception:
                        pass
                self.on_fx(n, q[0])
            self.on_fx(n, "on")
        r = c.get("roger", {})
        self.var_roger_on.set(1 if r.get("on") else 0)
        if r.get("type") in BEEP_TYPES:
            self.cb_beep_type.current(BEEP_TYPES.index(r["type"]))
        if r.get("effect") in BEEP_EFFECTS:
            self.cb_beep_fx.current(BEEP_EFFECTS.index(r["effect"]))
        for attr, key in (("sc_bfreq", "freq"), ("sc_bdur", "dur"), ("sc_bamt", "amt"),
                          ("sc_bpause", "pause"), ("sc_blevel", "level")):
            if key in r:
                try:
                    getattr(self, attr).set(r[key])
                except Exception:
                    pass
        self._update_beep_widgets()

    # --- parametri DSP
    def _bp_pick(self, which):
        """I due filtri vocali (80-3200 / 80-4500 Hz) sono alternativi."""
        if which == 1 and self.var_bp.get():
            self.var_bp2.set(0)
        elif which == 2 and self.var_bp2.get():
            self.var_bp.set(0)
        self.on_params()

    def on_params(self, _v=None):
        e = self.engine
        e.gate_db = float(self.sc_gate.get())
        e.comp = float(self.sc_comp.get())
        e.gain = 10 ** (float(self.sc_level.get()) / 20.0)
        e.mic_gain = 10 ** (float(self.sc_mic.get()) / 20.0)
        e.bp_on = bool(self.var_bp.get()) or bool(self.var_bp2.get())
        e.set_lowpass(4500.0 if self.var_bp2.get() else 3200.0)
        e.monitor_on = bool(self.var_mon.get())
        try:
            self.led_bp.set(bool(self.var_bp.get()))
            self.led_bp2.set(bool(self.var_bp2.get()))
            self.led_mon.set(e.monitor_on)
        except AttributeError:
            pass

    def on_eq(self, i):
        self.engine.set_eq(i, self.eq_scales[i].get())
        if self.eq_active is not None and not self._eq_matches(self.eq_active):
            self._set_eq_active(None)   # un fader mosso a mano: nessun preset e' piu' attivo

    def _eq_matches(self, tag):
        """True se i fader coincidono con i valori del preset (o dello slot utente) indicato."""
        try:
            if tag in EQ_PRESETS:
                ref = EQ_PRESETS[tag]
            elif tag and tag.startswith("U"):
                ref = self.eq_user[int(tag[1:])]
            else:
                return False
            if not ref:
                return False
            return all(abs(float(s.get()) - float(v)) < 0.51 for s, v in zip(self.eq_scales, ref))
        except Exception:
            return False

    def _set_eq_active(self, tag):
        """Accende il LED verde del preset EQ attivo (None = nessuno)."""
        if tag not in self.eq_leds:
            tag = None
        self.eq_active = tag
        for t, led in self.eq_leds.items():
            led.set(t == tag)

    def set_preset(self, name):
        self._eq_busy = True
        try:
            for s, v in zip(self.eq_scales, EQ_PRESETS[name]):
                s.set(v)
            for i in range(10):
                self.engine.set_eq(i, EQ_PRESETS[name][i])
        finally:
            self._eq_busy = False
        self._set_eq_active(name)

    # --- audio
    def _refresh_audio_btn(self):
        run = self.engine.running
        self.led_audio.set(run)
        self.btn_audio.configure(text=self.tr("stop" if run else "start"),
                                 bg="#2f5a2a" if run else BTN_BG,
                                 activebackground="#3d7436" if run else "#4a4038")

    def toggle_audio(self):
        if self.engine.running:
            if self.rec_slot is not None:
                self._finish_rec()
            if self.keyer_active is not None:
                self.stop_keyer()
            self.set_ptt(False)
            self.engine.stop()
            self.set_status("st_audio_off")
        else:
            self.start_audio()
        self._refresh_audio_btn()

    def _block_value(self):
        try:
            return max(512, int(self.cb_block.get().split()[0]))
        except Exception:
            return 512

    def start_audio(self, auto=False):
        if sd is None:
            self.set_status("err_nosd", SD_ERROR, error=True)
            if not auto:
                messagebox.showerror(APP_NAME, self.tr("err_nosd") + "\n" + SD_ERROR)
            return False
        try:
            self.on_params()
            self.engine.block = self._block_value()
            self.engine.start(self.cb_in.get(), self.cb_out.get(), self.cb_mon.get())
        except Exception as e:
            self.set_status("err_audio", str(e), error=True)
            if not auto:
                messagebox.showerror(APP_NAME, self.tr("err_audio") + ":\n" + str(e))
            self._refresh_audio_btn()
            return False
        self.set_status("st_audio_on")
        self._refresh_audio_btn()
        return True

    # --- CAT
    def apply_cat(self, restart_omnirig=False):
        civ = self.var_civ.get().strip() or "94"
        try:
            int(civ, 16)
        except ValueError:
            self.set_status("bad_civ", error=True)
            return
        self.radio.configure({"mode": self.cb_catmode.get() or "OFF",
                              "rig": 2 if self.cb_rig.get() == "Rig 2" else 1,
                              "port": self.cb_port.get().split(" ")[0], "baud": self.cb_baud.get() or "9600",
                              "protocol": self.cb_proto.get() or "KENWOOD_YAESU", "civ": civ,
                              "alc_cmd": self.var_alc.get().strip() or "RM4;",
                              "alc_full": self.var_alcfull.get().strip()}, restart_omnirig=restart_omnirig)

    def _update_cat_widgets(self):
        m = self.cb_catmode.get()
        try:       # avviso amministratore: visibile solo con OmniRig e programma non elevato
            if m == "OMNIRIG" and not is_admin():
                self.lbl_admin.grid()
            else:
                self.lbl_admin.grid_remove()
        except Exception:
            pass
        self.cb_rig.configure(state="readonly" if m == "OMNIRIG" else "disabled")
        d = "readonly" if m == "DIRECT" else "disabled"
        for cb in (self.cb_port, self.cb_baud):
            cb.configure(state=d)
        # protocollo / CI-V / comando ALC servono anche con OmniRig (lettura dei meter)
        self.cb_proto.configure(state="readonly" if m in ("DIRECT", "OMNIRIG") else "disabled")
        self.ent_civ.configure(state="normal" if m in ("DIRECT", "OMNIRIG") else "disabled")
        self.ent_alc.configure(state="normal" if m in ("DIRECT", "OMNIRIG") else "disabled")
        self.ent_full.configure(state="normal" if m in ("DIRECT", "OMNIRIG") else "disabled")

    def on_cat_change(self, _e=None):
        self._update_cat_widgets()
        if (self.cb_catmode.get() == "OMNIRIG" and not is_admin()
                and not getattr(self, "_admin_warned", False)):
            self._admin_warned = True      # una sola volta per sessione
            try:
                messagebox.showwarning(APP_NAME, self.tr("omni_admin"))
            except Exception:
                pass
        self.apply_cat()

    # --- riavvio audio automatico
    def on_audio_change(self, _e=None):
        if not self.engine.running:
            return
        if self._restart_job is not None:
            self.root.after_cancel(self._restart_job)
        self._restart_job = self.root.after(150, self._restart_audio)

    def _restart_audio(self):
        self._restart_job = None
        if self.rec_slot is not None:
            self._finish_rec()
        if self.keyer_active is not None:
            self.stop_keyer()
        self.set_ptt(False)
        self.engine.stop()
        self.start_audio()

    # --- icona finestra / barra applicazioni
    def _set_icon(self):
        try:
            self._icon = tk.PhotoImage(data=ICON_B64)
            self.root.iconphoto(True, self._icon)
        except Exception:
            pass

    # --- EQ utente
    @staticmethod
    def _valid_eq(v):
        try:
            if isinstance(v, list) and len(v) == 10:
                return [float(a) for a in v]
        except Exception:
            pass
        return None

    def _refresh_user_btns(self):
        for n, ub in enumerate(self.user_btns):
            ub.configure(text=self.tr("user_n" if self.eq_user[n] else "user_n_empty", n + 1))
        for n, sb in enumerate(self.user_save_btns):
            sb.configure(text=self.tr("save_n", n + 1))

    def save_user_eq(self, i):
        self.eq_user[i] = [float(s.get()) for s in self.eq_scales]
        self._set_eq_active("U%d" % i)
        self._refresh_user_btns()
        self.set_status("user_saved", "USER %d" % (i + 1))

    def recall_user_eq(self, i):
        v = self.eq_user[i]
        if not v:
            self.set_status("user_empty")
            return
        self._eq_busy = True
        try:
            for k, s in enumerate(self.eq_scales):
                s.set(v[k])
                self.engine.set_eq(k, v[k])
        finally:
            self._eq_busy = False
        self._set_eq_active("U%d" % i)

    # --- effetti
    def _build_fx(self, parent):
        nb = parent
        for name in FX_ORDER:
            if name != "voice":
                self._build_fx_tab(nb, name)
        self._build_roger(nb)
        self._build_fx_tab(nb, "voice")

    def _build_fx_tab(self, nb, name):
        tab = tk.Frame(nb, bg=FACE)
        nb.add(tab, text="")
        self._tabs.append((nb, tab, "fx_" + name))
        var = tk.IntVar(value=0)
        self.fx_vars[name] = var
        self._ftoggle(tab, "fx_on", var, lambda n=name: self.on_fx(n, "on")).grid(
            row=0, column=0, padx=12, pady=(6, 0), sticky="n")
        if name == "voice":
            vf = tk.Frame(tab, bg=FACE)
            vf.grid(row=1, column=0, padx=8, pady=(6, 0), sticky="nw")
            self._flabel(vf, "voice_preset").pack(anchor="w")
            self.cb_voice = ttk.Combobox(vf, state="readonly", width=17)
            self.cb_voice.pack(anchor="w")
            self.cb_voice.bind("<<ComboboxSelected>>", self.on_voice_preset)
            self._fbutton(vf, "fx_reset", lambda: self.reset_fx("voice")).pack(anchor="w", pady=(8, 0))
        else:
            self._fbutton(tab, "fx_reset", lambda n=name: self.reset_fx(n)).grid(
                row=1, column=0, padx=12, pady=(10, 0), sticky="n")
        for j, (pid, _it, _en, lo, hi, df, step) in enumerate(FX_PARAMS[name]):
            col = tk.Frame(tab, bg=FACE)
            col.grid(row=0, column=j + 1, rowspan=2, padx=4 if name == "voice" else 8, pady=3)
            s = self._fader(col, lo, hi, lambda v, n=name, p=pid: self.on_fx(n, p), length=88, res=step)
            self.fx_scales[(name, pid)] = s
            s.set(df)
            s.pack()
            l = tk.Label(col, bg=FACE, fg=INK, font=("Consolas", 8, "bold"), wraplength=88)
            self.reg(l, "fx_%s_%s" % (name, pid))
            l.pack()

    def _build_roger(self, nb):
        tab = tk.Frame(nb, bg=FACE)
        nb.add(tab, text="")
        self._tabs.append((nb, tab, "fx_roger"))
        self.var_roger_on = tk.IntVar(value=0)
        self.fx_vars["roger"] = self.var_roger_on
        self._ftoggle(tab, "roger_on", self.var_roger_on, self._refresh_tabs).grid(
            row=0, column=0, padx=12, pady=(6, 0), sticky="n")
        left = tk.Frame(tab, bg=FACE)
        left.grid(row=0, column=1, padx=8, pady=3, sticky="n")
        self._flabel(left, "beep_type").pack(anchor="w")
        self.cb_beep_type = ttk.Combobox(left, state="readonly", width=24)
        self.cb_beep_type.pack(anchor="w", pady=(0, 4))
        self._flabel(left, "beep_effect").pack(anchor="w")
        self.cb_beep_fx = ttk.Combobox(left, state="readonly", width=24)
        self.cb_beep_fx.pack(anchor="w", pady=(0, 4))
        self._fbutton(left, "beep_test", self.test_beep).pack(anchor="w", pady=2)
        self._fbutton(tab, "fx_reset", self.reset_roger).grid(row=1, column=0, padx=12, pady=(10, 0), sticky="n")
        hint = tk.Label(left, bg=FACE, fg=INK_DIM, font=("Consolas", 8), wraplength=230, justify="left")
        self.reg(hint, "roger_hint")
        hint.pack(anchor="w", pady=(4, 0))
        specs = (("bfreq", "beep_freq", 300, 3000, 1000, 10), ("bdur", "beep_dur", 30, 1000, 150, 10),
                 ("bamt", "beep_amt", 0, 100, 50, 1), ("bpause", "beep_pause", 0, 500, 100, 10),
                 ("blevel", "beep_level", -30, 0, -6, 1))
        for j, (attr, key, lo, hi, df, step) in enumerate(specs):
            col = tk.Frame(tab, bg=FACE)
            col.grid(row=0, column=j + 2, padx=8, pady=3)
            sc_ = self._fader(col, lo, hi, None, length=88, res=step)
            sc_.set(df)
            sc_.pack()
            lb = tk.Label(col, bg=FACE, fg=INK, font=("Consolas", 8, "bold"), wraplength=88)
            self.reg(lb, key)
            lb.pack()
            setattr(self, "sc_" + attr, sc_)
        self.cb_beep_type.bind("<<ComboboxSelected>>", lambda e: self._update_beep_widgets())
        self._refresh_beep_labels()
        self.cb_beep_type.current(0)
        self.cb_beep_fx.current(0)
        self._update_beep_widgets()

    def _refresh_beep_labels(self):
        ti = max(self.cb_beep_type.current(), 0)
        ei = max(self.cb_beep_fx.current(), 0)
        self.cb_beep_type["values"] = [self.tr("beep_t_" + k) for k in BEEP_TYPES]
        self.cb_beep_fx["values"] = [self.tr("beep_e_" + k) for k in BEEP_EFFECTS]
        self.cb_beep_type.current(ti)
        self.cb_beep_fx.current(ei)

    def _beep_kind(self):
        i = self.cb_beep_type.current()
        return BEEP_TYPES[i] if 0 <= i < len(BEEP_TYPES) else BEEP_TYPES[0]

    def _beep_effect(self):
        i = self.cb_beep_fx.current()
        return BEEP_EFFECTS[i] if 0 <= i < len(BEEP_EFFECTS) else BEEP_EFFECTS[0]

    def _update_beep_widgets(self):
        custom = self._beep_kind() == "CUSTOM"
        self.cb_beep_fx.configure(state="readonly" if custom else "disabled")
        for sc_ in (self.sc_bfreq, self.sc_bdur, self.sc_bamt):
            sc_.configure(state="normal" if custom else "disabled")

    def _beep_data(self, with_pause=True):
        return make_beep(self._beep_kind(), float(self.sc_bfreq.get()), float(self.sc_bdur.get()),
                         self._beep_effect(), float(self.sc_bamt.get()),
                         float(self.sc_bpause.get()) if with_pause else 0.0,
                         float(self.sc_blevel.get()))

    def test_beep(self):
        if not self.engine.running or self.engine.mon_stream is None:
            self.set_status("beep_no_mon", error=True)
            return
        self.engine.start_preview(self._beep_data(with_pause=False))

    # --- riquadro riassuntivo degli effetti
    def _beep_short(self):
        k = self._beep_kind()
        if k == "LAFAYETTE":
            return "Old CB"
        if k == "SELCALL":
            return "SELCALL"
        if k == "QUINDAR":
            return "Quindar"
        if k == "DUE":
            return self.tr("beep_t_DUE")
        if k == "SEMPLICE":
            return "1000 Hz"
        return "%d Hz" % int(float(self.sc_bfreq.get()))

    def _update_fx_panel(self):
        fx = self.engine.fx
        rows = []
        for name in FX_ORDER:
            on = bool(self.fx_vars[name].get())
            v = fx[name]
            if name == "voice":
                det, frac = "%+.1f st" % v["pitch"], max(abs(v["pitch"]) / 12.0, v["robot"] / 100.0,
                                                          v["whisper"] / 100.0)
            elif name == "deesser":
                det, frac = "%d Hz" % v["freq"], v["maxred"] / 20.0
            elif name == "tube":
                det, frac = "%d dB" % v["drive"], v["drive"] / 30.0
            elif name == "limiter":
                det, frac = "%d dB" % v["thr"], -v["thr"] / 20.0
            elif name == "slap":
                det, frac = "%d ms" % v["time"], v["mix"] / 100.0
            elif name == "room":
                det, frac = "%.1f s" % v["decay"], v["mix"] / 100.0
            else:
                det, frac = "%.1f s" % v["decay"], v["mix"] / 100.0
            rows.append((self.tr("fx_" + name), on, det, frac))
        rows.append((self.tr("fx_roger"), bool(self.var_roger_on.get()), self._beep_short(),
                     (float(self.sc_blevel.get()) + 30.0) / 30.0))
        rows.append(rows.pop(0))   # il voice changer (primo in FX_ORDER) va per ultimo
        self.fxpanel.update_rows(self.tr("fx_tab"), rows)

    # --- roger beep al rilascio del PTT
    def user_release(self):
        """Rilascio manuale del PTT: con il roger beep attivo trasmette il beep prima di tornare in RX."""
        if not self.tx_on or self.beep_active:
            return
        if not (self.var_roger_on.get() and self.engine.running
                and self.keyer_active is None and self.rec_slot is None):
            self.set_ptt(False)
            return
        try:
            data = self._beep_data() * self.engine.gain
        except Exception as e:
            log_error("Roger beep: %s" % e)
            self.set_ptt(False)
            return
        self.beep_active = True
        self.engine.mic_mute = True
        self.engine.start_beep(data)

    def _cancel_beep(self):
        if self.beep_active:
            self.beep_active = False
            self.engine.stop_beep()
            self.engine.mic_mute = False

    def _beep_finish(self):
        if self.beep_active:
            self.set_ptt(False)

    def _toggle_latch(self):
        if self.tx_on:
            self.user_release()
        else:
            self.set_ptt(True)

    def _refresh_voice_presets(self):
        i = max(self.cb_voice.current(), 0)
        key = "IT" if self.lang == "IT" else "EN"
        names = [(v[1] if key == "IT" else v[2]) for v in VOICE_PRESETS]
        self.cb_voice["values"] = names
        self.cb_voice.current(i)

    def on_voice_preset(self, _e=None):
        i = self.cb_voice.current()
        vals = VOICE_PRESETS[i][3] if 0 <= i < len(VOICE_PRESETS) else None
        if not vals:
            return
        for pid, v in vals.items():
            try:
                self.fx_scales[("voice", pid)].set(v)
                self.on_fx("voice", pid)
            except Exception:
                pass
        self.fx_vars["voice"].set(1)
        self.on_fx("voice", "on")

    def reset_fx(self, name):
        """Riporta le regolazioni dell'effetto ai valori di default (lo stato acceso/spento non cambia)."""
        for pid, _it, _en, lo, hi, df, step in FX_PARAMS[name]:
            try:
                self.fx_scales[(name, pid)].set(df)
                self.on_fx(name, pid)
            except Exception:
                pass
        if name == "voice":
            try:
                self.cb_voice.current(0)
            except Exception:
                pass
        self.set_status("fx_reset_done", self.tr("fx_" + name))

    def reset_roger(self):
        """Riporta il roger beep ai valori di default (tipo, effetto e regolazioni)."""
        for attr, df in (("bfreq", 1000), ("bdur", 150), ("bamt", 50), ("bpause", 100), ("blevel", -6)):
            getattr(self, "sc_" + attr).set(df)
        self.cb_beep_type.current(0)
        self.cb_beep_fx.current(0)
        self._update_beep_widgets()
        self.set_status("fx_reset_done", self.tr("fx_roger"))

    def on_fx(self, name, pid):
        try:
            if pid == "on":
                self.engine.set_fx(name, "on", bool(self.fx_vars[name].get()))
                self._refresh_tabs()
            else:
                self.engine.set_fx(name, pid, float(self.fx_scales[(name, pid)].get()))
        except Exception:
            pass

    def _make_led_images(self):
        """Immagini del LED verde (acceso/spento) mostrate nelle schede degli effetti."""
        self._led_img = {}
        for on in (True, False):
            img = tk.PhotoImage(width=13, height=13)
            c = 6.0
            for y in range(13):
                row = []
                for x in range(13):
                    d = math.hypot(x - c, y - c)
                    if d > 6.3:
                        row.append(BTN_BG)
                    elif d > 5.0:
                        row.append("#2fae3a" if on else "#0b1a0f")
                    else:
                        t = min(1.0, math.hypot(x - 4.2, y - 4.2) / 6.0)
                        row.append(_mix("#e0ffe0", "#1ec038", t) if on else _mix("#245c2c", "#0d2a14", t))
                img.put("{" + " ".join(row) + "}", to=(0, y))
            try:
                for y in range(13):
                    for x in range(13):
                        if math.hypot(x - c, y - c) > 6.3:
                            img.transparency_set(x, y, True)
            except Exception:
                pass
            self._led_img[on] = img

    def _refresh_tabs(self):
        for nb, child, key in self._tabs:
            text = self.tr(key)
            name = key[3:] if key.startswith("fx_") else ""
            try:
                if name in self.fx_vars:
                    on = bool(self.fx_vars[name].get())
                    nb.tab(child, text=" " + text, image=self._led_img[on], compound="left")
                else:
                    nb.tab(child, text=text)
            except Exception:
                pass

    # --- registrazione messaggi voice keyer
    def toggle_rec(self, i):
        if self.rec_slot is not None:
            if self.rec_slot == i + 1:
                self._finish_rec()
            return
        if self.keyer_active is not None or self.tx_on:
            return
        if not self.engine.running and not self.start_audio():
            return
        self.engine.start_record()
        self.rec_slot = i + 1
        for k in range(4):
            self._refresh_keyer_row(k)

    def _finish_rec(self):
        slot = self.rec_slot
        data = self.engine.stop_record()
        self.rec_slot = None
        for k in range(4):
            self._refresh_keyer_row(k)
        if slot is None:
            return
        if len(data) < int(0.2 * FS):
            self.set_status("rec_short")
            return
        try:
            peak = float(np.max(np.abs(data)))
            if peak > 0:
                data = data * (0.9 / peak)
            os.makedirs(MSG_DIR, exist_ok=True)
            path = os.path.join(MSG_DIR, "M%d_%s.wav" % (slot, time.strftime("%Y%m%d_%H%M%S")))
            wavfile.write(path, FS, (data * 32767.0).astype(np.int16))
        except Exception as e:
            log_error("REC: %s" % e)
            self.set_status("rec_err", str(e)[:120], error=True)
            return
        self.keyer_paths[slot - 1] = path
        self._refresh_keyer_row(slot - 1)
        self.set_status("rec_saved", os.path.basename(path))

    # --- avvio automatico OmniRig
    def _launch_omnirig(self):
        self.radio.link = "connecting"      # il display mostra CONNESSIONE mentre OmniRig si avvia
        self.radio._conn_t = time.time()
        self._omni_pending = True
        self._omni_event.clear()
        self.set_status("omni_start")
        threading.Thread(target=self._omnirig_worker, daemon=True).start()

    def _omnirig_worker(self):
        try:
            running = omnirig_running()
            log_error("Avvio automatico OmniRig: gia' in esecuzione = %s" % running)
            if not running:
                exe = find_omnirig_exe()
                log_error("OmniRig.exe trovato in: %s" % exe)
                if exe:
                    start_minimized(exe)
                    time.sleep(2.5)
                else:
                    self.radio.msg_q.put(("error", "omni_notfound", ""))
        except Exception as e:
            log_error("Avvio OmniRig: %s" % e)
            self.radio.msg_q.put(("error", "omni_launch_err", str(e)[:120]))
        self._omni_event.set()

    # --- menu Info
    def _build_menu(self):
        self.menubar = tk.Menu(self.root)
        self.set_menu = tk.Menu(self.menubar, tearoff=0)
        self.menubar.add_cascade(label="Impostazioni", menu=self.set_menu)
        for i in range(4):
            self.set_menu.add_command(label="", command=lambda ix=i: self.open_settings(ix))
        self.set_menu.add_separator()
        self.set_menu.add_command(label="", command=self.open_wizard)
        self.set_menu.add_command(label="", command=self.open_hid_diag)
        self.man_menu = tk.Menu(self.menubar, tearoff=0)
        self.menubar.add_cascade(label="Manuale", menu=self.man_menu)
        self.info_menu = tk.Menu(self.menubar, tearoff=0)
        self.menubar.add_cascade(label="Info", menu=self.info_menu)
        for _ in range(3):
            self.info_menu.add_command(label="", command=self.show_info)
        self.info_menu.add_separator()
        self.info_menu.add_command(label="", command=self.show_info)
        self.info_menu.add_separator()
        self.info_menu.add_command(label="", command=self.open_kofi)
        self.root.config(menu=self.menubar)

    def _refresh_menu(self):
        self.menubar.entryconfigure(0, label=self.tr("settings"))
        for idx, key in enumerate(("set_audio", "set_cat", "set_ptt", "set_general")):
            self.set_menu.entryconfigure(idx, label=self.tr(key))
        self.set_menu.entryconfigure(5, label=self.tr("set_wizard"))
        self.set_menu.entryconfigure(6, label=self.tr("set_hid"))
        self.menubar.entryconfigure(1, label=self.tr("manual"))
        self.man_menu.delete(0, "end")
        self.man_menu.add_command(label=self.tr("manual_all"), command=lambda: self.open_manual(0))
        self.man_menu.add_separator()
        for i, (title, _t) in enumerate(MANUAL.get(self.lang, MANUAL["IT"])):
            self.man_menu.add_command(label="%d. %s" % (i + 1, title), command=lambda ix=i: self.open_manual(ix))
        for idx, key in ((0, "info_ver"), (1, "info_date"), (2, "info_mail"), (4, "info_about"), (6, "kofi")):
            self.info_menu.entryconfigure(idx, label=self.tr(key))

    def open_kofi(self):
        try:
            webbrowser.open(KOFI_URL)
        except Exception:
            pass

    def show_info(self):
        w = getattr(self, "_about", None)
        try:
            if w is not None and w.winfo_exists():
                w.lift()
                return
        except Exception:
            pass
        w = tk.Toplevel(self.root)
        self._about = w
        w.configure(bg=BG)
        w.title(self.tr("info_about"))
        w.resizable(False, False)
        w.transient(self.root)
        tk.Label(w, text="HAM RADIO VIRTUAL MIKE", bg=BG, fg=AMBER, font=("Consolas", 14, "bold")).pack(padx=30, pady=(18, 4))
        tk.Label(w, text="%s\n%s\n%s" % (self.tr("info_ver"), self.tr("info_date"), self.tr("info_mail")),
                 bg=BG, fg="#e8d9b0", font=("Consolas", 10), justify="center").pack(padx=30, pady=4)
        tk.Frame(w, bg=DIM, height=1).pack(fill="x", padx=30, pady=10)
        tk.Label(w, text=self.tr("kofi_txt"), bg=BG, fg="#e8d9b0", font=("Consolas", 10), justify="center").pack(padx=30)
        link = tk.Label(w, text=KOFI_URL, bg=BG, fg="#4fa8ff", font=("Consolas", 11, "underline"), cursor="hand2")
        link.pack(pady=(6, 4))
        link.bind("<Button-1>", lambda e: self.open_kofi())
        row = tk.Frame(w, bg=BG)
        row.pack(pady=(8, 16))
        self._button(row, "kofi", self.open_kofi).pack(side="left", padx=6)
        self._button(row, "close", w.destroy).pack(side="left", padx=6)
        try:
            w.geometry("+%d+%d" % (self.root.winfo_rootx() + 120, self.root.winfo_rooty() + 100))
        except Exception:
            pass

    # --- PTT
    def set_ptt(self, state):
        state = bool(state)
        if not state:
            self._vox_active = False
            self._cancel_beep()
        if state and self.rec_slot is not None:
            return
        if state == self.tx_on:
            return
        self.tx_on = state
        self.engine.tx_enabled = state
        self.radio.set_ptt(state)
        if state:
            self.tx_start = time.time()
        self._refresh_ptt_ui()

    # --- PTT VOX
    def on_vox(self):
        on = bool(self.var_vox.get())
        self.led_vox.set(on)
        self._vox_above = None
        if not on and self._vox_active and self.tx_on:
            self._vox_active = False
            self.user_release()

    def _vox_tick(self):
        """Comanda il PTT in base al livello del microfono (VOX) con soglia, ritardo e tempo di rilascio."""
        lv = self.engine.vox_lv
        self.engine.vox_lv = -90.0
        if not self.var_vox.get() or not self.engine.running:
            self._vox_above = None
            return
        if self.keyer_active is not None or self.rec_slot is not None or self.beep_active:
            return
        now = time.time()
        if lv >= float(self.sc_vox_thr.get()):
            self._vox_hang_until = now + float(self.sc_vox_hang.get()) / 1000.0
            if not self.tx_on:
                if self._vox_above is None:
                    self._vox_above = now
                if now - self._vox_above >= float(self.sc_vox_delay.get()) / 1000.0:
                    self.set_ptt(True)
                    self._vox_active = self.tx_on
            return
        self._vox_above = None
        if self._vox_active and self.tx_on and now >= self._vox_hang_until:
            self._vox_active = False
            self.user_release()

    def _refresh_ptt_ui(self):
        if self.tx_on:
            self.btn_ptt.configure(text=self.tr("ptt_tx"), bg=RED, activebackground=RED,
                                   fg="#fff", activeforeground="#fff")
            self.nixie.set_tx(True)
        else:
            self.btn_ptt.configure(text=self.tr("ptt_idle"), bg=BTN_BG,
                                   activebackground=BTN_BG, fg=BTN_FG, activeforeground=BTN_FG)
            self.nixie.set_tx(False)

    def _ptt_press(self, _e=None):
        if self.keyer_active is not None:
            return
        if self.beep_active:
            self._cancel_beep()  # PTT premuto durante il beep: si riprende a trasmettere
            return
        if self.var_latch.get():
            self._toggle_latch()
        else:
            self.set_ptt(True)

    def _ptt_release(self, _e=None):
        if self.keyer_active is not None:
            return
        if not self.var_latch.get():
            self.user_release()

    def on_latch(self):
        if not self.var_latch.get() and self.tx_on and self.keyer_active is None:
            self.user_release()

    # --- hotkey
    def _unbind_hotkey(self):
        if keyboard is not None:
            for h in self._hk_handles:
                try:
                    keyboard.unhook(h)
                except Exception:
                    pass
        self._hk_handles = []
        for seq in ("<KeyPress>", "<KeyRelease>"):
            try:
                self.root.unbind_all(seq)
            except Exception:
                pass

    def _bind_hotkey(self):
        self._unbind_hotkey()
        self._key_down = False
        key = self.cb_hk.get() or "space"
        self._global_hk = False
        if keyboard is not None:
            try:
                h1 = keyboard.on_press_key(key, lambda e: self.root.after(0, self._hk_press))
                h2 = keyboard.on_release_key(key, lambda e: self.root.after(0, self._hk_release))
                self._hk_handles = [h1, h2]
                self._global_hk = True
            except Exception:
                self._global_hk = False
        if not self._global_hk:
            keysym = "space" if key == "space" else key.upper()
            self.root.bind_all("<KeyPress-%s>" % keysym, lambda e: self._hk_press())
            self.root.bind_all("<KeyRelease-%s>" % keysym, lambda e: self._hk_release())
            self.set_status("hk_warn")

    def _hk_press(self):
        if self._key_down or self.keyer_active is not None:
            return
        self._key_down = True
        if self.beep_active:
            self._cancel_beep()  # tasto premuto durante il beep: si riprende a trasmettere
            return
        if self.var_latch.get():
            self._toggle_latch()
        else:
            self.set_ptt(True)

    def _hk_release(self):
        self._key_down = False
        if self.keyer_active is not None:
            return
        if not self.var_latch.get():
            self.user_release()

    # --- voice keyer
    def _refresh_keyer_row(self, i):
        p = self.keyer_paths[i]
        self.keyer_lbl[i].configure(text=os.path.basename(p) if p else self.tr("no_file"))
        rec = self.rec_slot == i + 1
        self.rec_btn[i].configure(text=self.tr("rec_stop" if rec else "rec"),
                                  bg=RED if rec else BTN_BG, fg="#ffffff" if rec else BTN_FG)
        active = self.keyer_active == i + 1
        self.keyer_btn[i].configure(text=self.tr("stop_play" if active else "play", i + 1),
                                    bg=RED if active else BTN_BG,
                                    fg="#fff" if active else BTN_FG)

    def load_keyer(self, i):
        p = filedialog.askopenfilename(title="WAV", filetypes=[("WAV", "*.wav *.WAV"),
                                                              ("All", "*.*")])
        if p:
            self.keyer_paths[i] = p
            self._refresh_keyer_row(i)

    def play_keyer(self, i):
        if self.rec_slot is not None:
            return
        self._cancel_beep()
        if self.keyer_active is not None:
            self.stop_keyer()
            return
        p = self.keyer_paths[i]
        if not p or not os.path.isfile(p):
            messagebox.showwarning(APP_NAME, self.tr("err_nofile", i + 1))
            return
        try:
            data = load_wav_48k(p)
        except Exception as e:
            self.set_status("err_wav", str(e), error=True)
            messagebox.showerror(APP_NAME, self.tr("err_wav") + ":\n" + str(e))
            return
        if not self.engine.running and not self.start_audio():
            return
        self.keyer_active = i + 1
        self.engine.mic_mute = True  # microfono escluso per tutta la durata del messaggio
        for k in range(4):
            self._refresh_keyer_row(k)
        self.set_ptt(True)
        self.root.after(250, lambda: self._keyer_go(data, i + 1))

    def _keyer_go(self, data, slot):
        if self.keyer_active == slot:
            self.engine.start_keyer(data)

    def stop_keyer(self):
        self.engine.stop_keyer()
        self.keyer_active = None
        for k in range(4):
            self._refresh_keyer_row(k)
        self.set_ptt(False)
        self.engine.mic_mute = False

    def _keyer_finish(self):
        if self.keyer_active is not None:
            self.stop_keyer()

    # --- stato
    def set_status(self, key, detail="", error=False):
        self._status_key = (key, detail)
        txt = self.tr(key) + ((": " + detail) if detail else "")
        self.lbl_status.configure(text=txt, fg="#a01810" if error else INK)

    # --- cicli periodici
    def _tick_fast(self):
        try:
            live = self.tx_on and self.engine.running
            self._vox_tick()
            self._joy_tick()
            recording = self.rec_slot is not None and self.engine.running
            show = live or recording or (bool(self.var_vox.get()) and self.engine.running)   # VU anche con VOX e in registrazione
            self.rec_lbl.configure(fg="#ff2a1a" if (recording and int(time.time() * 2) % 2 == 0) else FACE)
            lv = self.engine.level_db if show else -40.0
            self.vu.update_value(lv)
            now = time.time()
            if lv >= -1.0:
                self._peak_until = now + 0.6
            self.vu.set_peak(now < getattr(self, "_peak_until", 0.0))
            alc = self.radio.alc_level
            self.alc.update_value(alc * 100.0 if (self.tx_on and alc is not None) else 0.0)
            self.scope_w.update_wave(self.engine.scope if live else None)
            self.spec_w.update_spectrum(self.engine.scope if live else None)
            self.bar_gate.update_value(self.engine.gate_gr if live else 0.0)
            self.bar_comp.update_value(self.engine.comp_gr if live else 0.0)
            pk = self.engine.out_pk
            self.engine.out_pk = 0.0
            if live and pk > 1e-6:
                self.bar_out.update_value(max(20.0 * math.log10(pk), -40.0) + 40.0)
                if pk >= LIMIT:
                    self._clip_until = now + 0.6
            else:
                self.bar_out.update_value(0.0)
            self.bar_out.set_clip(live and now < getattr(self, "_clip_until", 0.0))
            self.lbl_raw.configure(text="ALC raw: %s   S raw: %s" % (self.radio.raw["a"], self.radio.raw["s"]))
            sl = self.radio.s_level
            self.smeter.update_value(sl if (not self.tx_on and sl is not None) else 0.0)
            if self.engine.keyer_done:
                self.engine.keyer_done = False
                self.root.after(350, self._keyer_finish)
            if self.engine.beep_done:
                self.engine.beep_done = False
                if self.beep_active:
                    self.root.after(150, self._beep_finish)
        except Exception:
            pass
        self.root.after(40, self._tick_fast)

    def _tick_slow(self):
        try:
            self._update_fx_panel()
        except Exception:
            pass
        try:
            link = self.radio.link
            if link == "connecting":
                self.nixie.set_offline(True, self.tr("rig_connecting"), blink=False, color="#ffa21a")
            else:
                self.nixie.set_offline(link == "offline", self.tr("rig_offline"))
            self.nixie.set_freq(self.radio.freq)
            self.nixie.set_freq_b(self.radio.freq_b)
            self.nixie.set_mode(self.radio.mode)
            if self.rec_slot is not None and self.engine.rec_samples >= 60 * FS:
                self._finish_rec()
            if self._omni_pending and self._omni_event.is_set():
                self._omni_pending = False
                self.apply_cat()
            while True:
                try:
                    kind, key, detail = self.radio.msg_q.get_nowait()
                except queue.Empty:
                    break
                self.set_status(key, detail, error=(kind == "error"))
            # Time-Out Timer
            if self.tx_on:
                try:
                    tot = max(5, int(float(self.var_tot.get())))
                except ValueError:
                    tot = 180
                if time.time() - self.tx_start >= tot:
                    if self.keyer_active is not None:
                        self.stop_keyer()
                    self.set_ptt(False)
                    self.tot_alarm_until = time.time() + 8
                    self.root.after(50, lambda: messagebox.showwarning(APP_NAME,
                                                                      self.tr("tot_warn")))
            if time.time() < self.tot_alarm_until:
                blink = int(time.time() * 2) % 2 == 0
                self.lbl_status.configure(text=self.tr("tot_warn"), fg="#a01810" if blink else INK)
        except Exception:
            pass
        try:
            self.clock_w.tick()
            for k, led in self.led_rig.items():
                led.set(k == self.active_rig)
        except Exception:
            pass
        self.root.after(250, self._tick_slow)

    # --- chiusura
    def on_close(self):
        try:
            self.set_ptt(False)
            self._save_config()
            self._unbind_hotkey()
            self.engine.stop()
            self.radio.shutdown()
            self.radio.join(timeout=1.5)
        except Exception:
            pass
        self.root.destroy()


def main():
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("IZ6KCQ.VirtualMike.1")
    except Exception:
        pass
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
