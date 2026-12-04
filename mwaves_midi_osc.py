#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
M-Waves MIDI -> OSC
Pont MIDI vers OSC pour les contrôleurs M-VAVE SMC-Mixer et SMC-PAD,
avec interface web (schéma du contrôleur, MIDI learn, édition des messages OSC).

Lancement :  python mwaves_midi_osc.py            (ouvre http://localhost:8765)
Options   :  --http-port 8765  --lan  --no-browser  --demo
"""
import argparse
import asyncio
import fnmatch
import json
import logging
import os
import re
import socket
import struct
import sys
import threading
import time
import webbrowser
from pathlib import Path

from aiohttp import web, WSMsgType

APP_NAME = "M-Waves MIDI→OSC"
VERSION = "0.5.1"

log = logging.getLogger("mwaves")

# --------------------------------------------------------------------------
# Chemins
# --------------------------------------------------------------------------
BASE_DIR = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
WEB_DIR = BASE_DIR / "web"


def config_dir() -> Path:
    if sys.platform.startswith("win"):
        root = Path(os.environ.get("APPDATA", Path.home()))
    elif sys.platform == "darwin":
        root = Path.home() / "Library" / "Application Support"
    else:
        root = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    d = root / "MWavesMidiOSC"
    d.mkdir(parents=True, exist_ok=True)
    return d


# --------------------------------------------------------------------------
# Schémas des contrôleurs (coordonnées SVG, purement indicatives)
# --------------------------------------------------------------------------
def build_layouts():
    # ---- SMC-Mixer : 8 voies (encodeur, fader, M/S/R/□), BT/SHIFT, 11 touches en bas
    mixer = {"id": "mixer", "name": "SMC-Mixer", "view": [1000, 450],
             "match": ["smc-mixer", "smc mixer", "smcmixer", "mixer"], "controls": [], "decor": []}
    C = mixer["controls"]
    for i in range(8):
        n = i + 1
        x0 = 40 + i * 104
        mixer["decor"].append(dict(t="frame", x=x0 - 2, y=102, w=96, h=258, rx=8))
        mixer["decor"].append(dict(t="led", x=x0 + 30, y=84, w=20, h=5))
        C.append(dict(id=f"ch{n}_knob", kind="knob", x=x0 + 40, y=52, r=25,
                      label=f"K{n}", name=f"Voie {n} · encodeur", nk="ch_knob", np={"n": n}))
        C.append(dict(id=f"ch{n}_fader", kind="fader", x=x0 + 20, y=118, h=230, tw=30,
                      label=f"F{n}", name=f"Voie {n} · fader", nk="ch_fader", np={"n": n}))
        for j, (suf, lab) in enumerate([("m", "M"), ("s", "S"), ("r", "R"), ("sel", "□")]):
            C.append(dict(id=f"ch{n}_{suf}", kind="button", x=x0 + 52, y=120 + j * 50, w=30, h=30,
                          label=lab, name=f"Voie {n} · bouton {lab}", nk="ch_btn", np={"n": n, "b": lab}))
    C.append(dict(id="bt", kind="button", x=880, y=36, w=70, h=28, label="BT", name="Bluetooth", nk="bt", deco=True))
    C.append(dict(id="shift", kind="button", x=880, y=78, w=70, h=28, label="SHIFT", name="Shift", nk="shift"))
    bottom = [("play", "▶", "Lecture"), ("stop", "❚❚", "Pause"), ("rec", "●", "Enregistrement"),
              ("rew", "◀◀", "Retour rapide"), ("ff", "▶▶", "Avance rapide"),
              ("bank_l", "«", "Banque gauche"), ("bank_r", "»", "Banque droite"),
              ("up", "△", "Haut"), ("down", "▽", "Bas"), ("left", "◁", "Gauche"), ("right", "▷", "Droite")]
    for j, (cid, lab, nm) in enumerate(bottom):
        C.append(dict(id=cid, kind="button", x=62 + j * 82, y=392, w=48, h=26, label=lab, name=nm, nk=cid))

    # ---- SMC-PAD : 8 encodeurs (2 colonnes, 1-2 en bas), 16 pads (PAD1 en bas à gauche), 10 touches à droite
    pad = {"id": "pad", "name": "SMC-PAD", "view": [1000, 660],
           "match": ["smc-pad", "smc pad", "smcpad", "pad"], "exclude": ["pocket"], "controls": [],
           "decor": [dict(t="text", x=90 + (k % 2) * 130, y=105 + (3 - k // 2) * 140 + 50, s=w)
                     for k, w in enumerate(["RATE", "SWING", "TEMPO", "LATCH"])]}
    P = pad["controls"]
    for n in range(1, 9):
        row = 3 - (n - 1) // 2          # 1-2 en bas, 7-8 en haut
        col = (n - 1) % 2
        P.append(dict(id=f"knob{n}", kind="knob", x=90 + col * 130, y=105 + row * 140, r=34,
                      label=str(n), top=str(n), name=f"Encodeur {n}", nk="knob", np={"n": n}))
    for r in range(4):                   # r = 0 : rangée du haut (PAD13-16)
        for c in range(4):
            n = (3 - r) * 4 + c + 1
            P.append(dict(id=f"pad{n}", kind="pad", x=300 + c * 144, y=60 + r * 144, w=122, h=122,
                          label=f"PAD{n}", name=f"Pad {n}", nk="pad", np={"n": n}))
    side = [("bt", "BT", "Bluetooth", True), ("pad_bank", "PAD\nBANK", "Pad bank", False),
            ("knob_bank", "KNOB\nBANK", "Knob bank", False), ("prev", "<", "Précédent", False),
            ("next", ">", "Suivant", False), ("play", "▶", "Lecture", False),
            ("pause", "❚❚", "Pause", False), ("rec", "●", "Enregistrement", False),
            ("shift", "SHIFT", "Shift", False), ("note_repeat", "NOTE\nREPEAT", "Note repeat", False)]
    for k, (cid, lab, nm, deco) in enumerate(side):
        d = dict(id=cid, kind="button", x=896, y=40 + k * 58, w=68, h=46, label=lab, name=nm, nk=cid)
        if deco:
            d["deco"] = True
        P.append(d)
    # ---- SMC-PAD Pocket : boîtier aux coins arrondis, 16 pads seuls (PAD1 en bas à gauche, PRESETS 1-4 sur la rangée du haut)
    pocket = {"id": "pocket", "name": "SMC-PAD Pocket", "view": [760, 760], "radius": 34,
              "match": ["smc-pad pocket", "smc pad pocket", "pad pocket", "padpocket", "pocket"], "controls": []}
    for r in range(4):
        for c in range(4):
            n = (3 - r) * 4 + c + 1
            d = dict(id=f"pad{n}", kind="pad", x=38 + c * 174, y=38 + r * 174, w=150, h=150,
                     label=f"PAD{n}", name=f"Pad {n}", nk="pad", np={"n": n})
            if r == 0:
                d["sub"] = f"○ PRESETS {c + 1}"
            pocket["controls"].append(d)
    return {"mixer": mixer, "pad": pad, "pocket": pocket}


LAYOUTS = build_layouts()
DEVICE_IDS = list(LAYOUTS.keys())


def layout_control(dev, cid):
    for c in LAYOUTS[dev]["controls"]:
        if c["id"] == cid:
            return c
    return None


# --------------------------------------------------------------------------
# OSC (encodeur minimal, UDP)
# --------------------------------------------------------------------------
def _osc_str(s: str) -> bytes:
    b = s.encode("utf-8")
    return b + b"\0" * (4 - len(b) % 4)


def osc_message(address: str, args) -> bytes:
    tags = ","
    data = b""
    for a in args:
        if isinstance(a, bool):
            tags += "T" if a else "F"
        elif isinstance(a, int):
            a = max(-2**31, min(2**31 - 1, a))
            tags += "i"
            data += struct.pack(">i", a)
        elif isinstance(a, float):
            tags += "f"
            data += struct.pack(">f", a)
        else:
            tags += "s"
            data += _osc_str(str(a))
    return _osc_str(address) + _osc_str(tags) + data


class OscSender:
    def __init__(self):
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        self.sock.setblocking(False)
        self.addr = None
        self.error = None

    def set_target(self, host, port):
        try:
            info = socket.getaddrinfo(host, int(port), socket.AF_INET, socket.SOCK_DGRAM)
            self.addr = info[0][4]
            self.error = None
        except Exception as e:  # noqa
            self.addr = None
            self.error = {"code": "err_target", "host": str(host), "port": str(port), "err": str(e)}

    def send(self, address, args):
        if not self.addr:
            raise RuntimeError("err_no_target")
        self.sock.sendto(osc_message(address, args), self.addr)


def _osc_read_str(b, i):
    j = b.index(b"\0", i)
    return b[i:j].decode("utf-8", "replace"), (j // 4 + 1) * 4


def parse_osc(data):
    """Décode un paquet OSC (message ou bundle) -> liste de (adresse, args)."""
    out = []
    try:
        if data.startswith(b"#bundle\0"):
            i = 16
            while i + 4 <= len(data):
                n = struct.unpack(">i", data[i:i + 4])[0]
                i += 4
                out += parse_osc(data[i:i + n])
                i += n
            return out
        addr, i = _osc_read_str(data, 0)
        if not addr.startswith("/"):
            return out
        tags = ""
        if data[i:i + 1] == b",":
            tags, i = _osc_read_str(data, i)
            tags = tags[1:]
        args = []
        for t in tags:
            if t == "i":
                args.append(struct.unpack(">i", data[i:i + 4])[0]); i += 4
            elif t == "f":
                args.append(struct.unpack(">f", data[i:i + 4])[0]); i += 4
            elif t == "h":
                args.append(struct.unpack(">q", data[i:i + 8])[0]); i += 8
            elif t == "d":
                args.append(struct.unpack(">d", data[i:i + 8])[0]); i += 8
            elif t in "sS":
                v, i = _osc_read_str(data, i); args.append(v)
            elif t == "b":
                n = struct.unpack(">i", data[i:i + 4])[0]; i += 4 + ((n + 3) // 4) * 4; args.append(b"")
            elif t == "T":
                args.append(True)
            elif t == "F":
                args.append(False)
            elif t in "NI":
                args.append(None)
            else:
                break
        out.append((addr, args))
    except Exception:
        pass
    return out


class OscInProtocol(asyncio.DatagramProtocol):
    def __init__(self, bridge):
        self.bridge = bridge

    def datagram_received(self, data, addr):
        for address, args in parse_osc(data):
            self.bridge.on_osc_in(address, args, addr[0])


def norm_port_name(n):
    n = n.lower()
    n = re.sub(r"midi(in|out)\d*", "", n)
    n = re.sub(r"\b(in|out|input|output|entrée|sortie)\b", "", n)
    return re.sub(r"[^a-z]", "", n)


# --------------------------------------------------------------------------
# MIDI : parsing
# --------------------------------------------------------------------------
def parse_midi(msg):
    """Renvoie un dict {type, ch, num, value, max, on} ou None."""
    if not msg:
        return None
    st = msg[0]
    if st < 0x80 or st >= 0xF0:
        return None
    t, ch = st & 0xF0, st & 0x0F
    d1 = msg[1] if len(msg) > 1 else 0
    d2 = msg[2] if len(msg) > 2 else 0
    if t == 0x90:
        return dict(type="note", ch=ch, num=d1, value=d2, max=127, on=d2 > 0)
    if t == 0x80:
        return dict(type="note", ch=ch, num=d1, value=0, max=127, on=False)
    if t == 0xB0:
        return dict(type="cc", ch=ch, num=d1, value=d2, max=127, on=d2 >= 64)
    if t == 0xE0:
        return dict(type="pb", ch=ch, num=0, value=d1 | (d2 << 7), max=16383, on=True)
    if t == 0xC0:
        return dict(type="pc", ch=ch, num=d1, value=127, max=127, on=True)
    if t == 0xD0:
        return dict(type="at", ch=ch, num=0, value=d1, max=127, on=d1 > 0)
    if t == 0xA0:
        return dict(type="pat", ch=ch, num=d1, value=d2, max=127, on=d2 > 0)
    return None


def bkey(b):
    return f"{b['type']}:{b['ch']}:{b['num']}"


def binding_text(b):
    if not b:
        return "non appris"
    names = {"note": "Note", "cc": "CC", "pb": "Pitch bend", "pc": "Prog. change",
             "at": "Aftertouch", "pat": "Aftertouch poly"}
    s = names.get(b["type"], b["type"])
    if b["type"] in ("note", "cc", "pc", "pat"):
        s += f" {b['num']}"
    return s + f" · canal {b['ch'] + 1}"


def decode_relative(v, mode):
    if mode == "rel2":       # complément à 2 : 1..63 = +, 127..65 = -
        return v if v < 64 else v - 128
    if mode == "rel64":      # décalage 64 : 65 = +1, 63 = -1
        return v - 64
    if mode == "relsign":    # bit de signe : 1 = +1, 65 = -1
        d = v & 0x3F
        return -d if v & 0x40 else d
    return 0


def classify_encoder(values):
    """Devine le format d'un encodeur à partir de quelques valeurs reçues."""
    if len(values) < 3:
        return None
    counts = {}
    for v in values:
        counts[v] = counts.get(v, 0) + 1
    top = max(counts.values())
    if top < len(values) * 0.5:          # valeurs qui défilent -> absolu
        return "absolute"
    small = all(1 <= v <= 15 for v in values)
    if any(113 <= v <= 127 for v in values) and all(1 <= v <= 15 or 113 <= v <= 127 for v in values):
        return "rel2"
    if small:
        return "rel2"
    if all(49 <= v <= 79 for v in values):
        return "rel64"
    if all(1 <= v <= 15 or 65 <= v <= 79 for v in values):
        return "relsign"
    return "absolute"


# --------------------------------------------------------------------------
# Arguments OSC
# --------------------------------------------------------------------------
TOKEN_RE = re.compile(r'"([^"]*)"|(\S+)')
INT_RE = re.compile(r"^[-+]?\d+$")
FLOAT_RE = re.compile(r"^[-+]?(\d+\.\d*|\.\d+|\d+)([eE][-+]?\d+)?$")


def fmt_num(x):
    if isinstance(x, float):
        s = f"{x:.4f}".rstrip("0").rstrip(".")
        return s if s not in ("", "-0") else "0"
    return str(x)


def build_args(spec, ctx):
    out = []
    subs = {"$raw": ctx["raw"], "$n": round(ctx["n"], 4), "$d": ctx["d"], "$v": ctx["v"]}
    for m in TOKEN_RE.finditer(spec or ""):
        if m.group(1) is not None:
            s = m.group(1)
            for k in ("$raw", "$n", "$d", "$v"):
                s = s.replace(k, fmt_num(subs[k]))
            out.append(s)
            continue
        t = m.group(2)
        if t in subs:
            out.append(subs[t])
        elif t.lower() in ("true", "false"):
            out.append(t.lower() == "true")
        elif INT_RE.match(t):
            out.append(int(t))
        elif FLOAT_RE.match(t):
            out.append(float(t))
        else:
            for k in ("$raw", "$n", "$d", "$v"):
                t = t.replace(k, fmt_num(subs[k]))
            out.append(t)
    return out


def default_mapping(kind):
    m = {"binding": None, "address": "", "args": "$v", "min": 0.0, "max": 1.0,
         "vtype": "f", "step": 1.0, "accumulate": False}
    m["mode"] = {"fader": "absolute", "knob": "absolute"}.get(kind, "press_release")
    m["led"] = default_led()
    return m


def default_led():
    return {"source": "none", "address": "", "cond": "gt", "thresh": 0.5,
            "on": 127, "off": 0, "custom": False, "type": "note", "ch": 0, "num": 0}


# --------------------------------------------------------------------------
# Backends MIDI
# --------------------------------------------------------------------------
class RtMidiBackend:
    name = "rtmidi"

    def __init__(self):
        import rtmidi  # noqa
        self.rtmidi = rtmidi
        self.probe = rtmidi.MidiIn()
        self.probe_out = rtmidi.MidiOut()

    def list_inputs(self):
        try:
            return list(self.probe.get_ports())
        except Exception:
            return []

    def list_outputs(self):
        try:
            return list(self.probe_out.get_ports())
        except Exception:
            return []

    def open_output(self, port_name):
        mo = self.rtmidi.MidiOut()
        mo.open_port(mo.get_ports().index(port_name))
        return mo

    def send(self, handle, msg):
        handle.send_message(list(msg))

    def close_output(self, handle):
        try:
            handle.close_port()
        except Exception:
            pass

    def open(self, port_name, callback):
        mi = self.rtmidi.MidiIn()
        ports = mi.get_ports()
        idx = ports.index(port_name)
        mi.ignore_types(sysex=True, timing=True, active_sense=True)
        mi.set_callback(lambda ev, _d=None: callback(ev[0]))
        mi.open_port(idx)
        return mi

    def close(self, handle):
        try:
            handle.cancel_callback()
            handle.close_port()
        except Exception:
            pass

    def needs_reinit_for_hotplug(self):
        return False


class PygameBackend:
    """Repli pour Python >= 3.13 (pas de roue python-rtmidi) : portmidi via pygame-ce."""
    name = "pygame.midi"

    def __init__(self):
        os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
        import pygame.midi as pm  # noqa
        self.pm = pm
        self.lock = threading.Lock()
        pm.init()
        self.handles = {}       # id -> (Input, callback)
        self.outs = {}          # id -> Output
        self._next = 1
        threading.Thread(target=self._loop, daemon=True).start()

    def _devices(self, want_out=False):
        out = []
        for i in range(self.pm.get_count()):
            interf, name, is_in, is_out, opened = self.pm.get_device_info(i)
            if (is_out if want_out else is_in):
                out.append((i, name.decode("utf-8", "replace")))
        return out

    def list_outputs(self):
        with self.lock:
            return [n for _, n in self._devices(True)]

    def open_output(self, port_name):
        with self.lock:
            for i, n in self._devices(True):
                if n == port_name:
                    hid = self._next
                    self._next += 1
                    self.outs[hid] = self.pm.Output(i)
                    return hid
        raise ValueError(port_name)

    def send(self, handle, msg):
        with self.lock:
            o = self.outs.get(handle)
            if o:
                m = list(msg) + [0, 0]
                o.write_short(m[0], m[1], m[2])

    def close_output(self, handle):
        with self.lock:
            o = self.outs.pop(handle, None)
            if o:
                try:
                    o.close()
                except Exception:
                    pass

    def list_inputs(self):
        with self.lock:
            return [n for _, n in self._devices()]

    def reinit(self):
        with self.lock:
            for h, (inp, _) in list(self.handles.items()):
                try:
                    inp.close()
                except Exception:
                    pass
            self.handles.clear()
            for o in self.outs.values():
                try:
                    o.close()
                except Exception:
                    pass
            self.outs.clear()
            self.pm.quit()
            self.pm.init()

    def open(self, port_name, callback):
        with self.lock:
            for i, n in self._devices():
                if n == port_name:
                    inp = self.pm.Input(i, 256)
                    hid = self._next
                    self._next += 1
                    self.handles[hid] = (inp, callback)
                    return hid
        raise ValueError(port_name)

    def close(self, handle):
        with self.lock:
            item = self.handles.pop(handle, None)
            if item:
                try:
                    item[0].close()
                except Exception:
                    pass

    def needs_reinit_for_hotplug(self):
        return True

    def _loop(self):
        while True:
            got = False
            with self.lock:
                for hid, (inp, cb) in list(self.handles.items()):
                    try:
                        while inp.poll():
                            for data, _ts in inp.read(64):
                                st = data[0]
                                ln = 2 if (st & 0xF0) in (0xC0, 0xD0) else 3
                                cb(list(data[:ln]))
                                got = True
                    except Exception:
                        pass
            if not got:
                time.sleep(0.001)


class DemoBackend:
    """Ports fictifs pour essayer l'interface sans matériel (--demo)."""
    name = "démo"

    def __init__(self):
        self.ports = ["SMC-Mixer (démo)", "SMC-PAD (démo)", "SMC-PAD Pocket (démo)", "USB MIDI Device (démo)"]
        self.cbs = {}
        self.sent = []          # messages MIDI « envoyés » (pour les tests)

    def list_outputs(self):
        return list(self.ports)

    def open_output(self, port_name):
        return port_name

    def send(self, handle, msg):
        self.sent.append((handle, list(msg)))
        del self.sent[:-500]
        log.info("[démo] MIDI → %s : %s", handle, " ".join(f"{b:02X}" for b in msg))

    def close_output(self, handle):
        pass

    def list_inputs(self):
        return list(self.ports)

    def open(self, port_name, callback):
        self.cbs[port_name] = callback
        return port_name

    def close(self, handle):
        self.cbs.pop(handle, None)

    def inject(self, port_name, msg):
        cb = self.cbs.get(port_name)
        if cb:
            cb(msg)

    def needs_reinit_for_hotplug(self):
        return False


def make_backend(demo=False):
    if demo:
        return DemoBackend(), None
    errors = []
    try:
        return RtMidiBackend(), None
    except Exception as e:
        errors.append(f"python-rtmidi : {e}")
    try:
        return PygameBackend(), None
    except Exception as e:
        errors.append(f"pygame.midi : {e}")
    return None, {"code": "err_backend", "err": " ; ".join(errors)}


# --------------------------------------------------------------------------
# Application
# --------------------------------------------------------------------------
class Bridge:
    def __init__(self, loop, backend, backend_error, cfg_path):
        self.loop = loop
        self.backend = backend
        self.backend_error = backend_error
        self.cfg_path = cfg_path
        self.osc = OscSender()
        self.clients = set()
        self.learn = None          # {dev, ctl, values, binding, timer}
        self.runtime = {}          # état bascule / accumulateurs
        self.open_ports = {}       # dev -> (port_name, handle)
        self.port_errors = {}      # dev -> message d'erreur à l'ouverture
        self.ident = None          # identification d'un port par appui sur le contrôleur
        self.open_outs = {}        # dev -> (port_name, handle)  sortie MIDI (LED)
        self.available_outs = []
        self.leds = {}             # (dev, ctl) -> bool
        self.led_osc = []          # [(motif, dev, ctl)]
        self.osc_in_transport = None
        self.osc_in_error = None
        self.available_ports = []
        self.index = {}            # dev -> {bkey: ctl}
        self.outbox = []
        self.activity = {}
        self._save_handle = None
        self.cfg = self.load_config()
        self.rebuild_index()
        self.apply_target()

    # ---------------- configuration ----------------
    def load_config(self):
        cfg = {"version": 1, "target": {"host": "127.0.0.1", "port": 8000},
               "osc_enabled": True, "free_seq": 0, "listen_port": 8001, "lang": None,
               "devices": {d: {"port": None, "out_port": None, "controls": {}, "free": []} for d in DEVICE_IDS}}
        try:
            data = json.loads(self.cfg_path.read_text(encoding="utf-8"))
            cfg.update({k: v for k, v in data.items() if k != "devices"})
            for d in DEVICE_IDS:
                cfg["devices"][d].update(data.get("devices", {}).get(d, {}))
            log.info("Configuration chargée : %s", self.cfg_path)
        except FileNotFoundError:
            pass
        except Exception as e:
            log.warning("Configuration illisible (%s), valeurs par défaut utilisées", e)
        return cfg

    def save_soon(self):
        if self._save_handle:
            self._save_handle.cancel()
        self._save_handle = self.loop.call_later(0.4, self.save_now)

    def save_now(self):
        self._save_handle = None
        tmp = self.cfg_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.cfg, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, self.cfg_path)

    def apply_target(self):
        t = self.cfg["target"]
        self.osc.set_target(t.get("host", "127.0.0.1"), t.get("port", 8000))

    def rebuild_index(self):
        self.index = {}
        self.led_osc = []
        for d in DEVICE_IDS:
            idx = {}
            for cid, m in self.cfg["devices"][d]["controls"].items():
                if m.get("binding"):
                    idx[bkey(m["binding"])] = cid
                L = m.get("led") or {}
                if L.get("source") == "osc" and (L.get("address") or "").strip():
                    self.led_osc.append((L["address"].strip(), d, cid))
            self.index[d] = idx

    def control_kind(self, dev, cid):
        c = layout_control(dev, cid)
        if c:
            return c["kind"]
        for f in self.cfg["devices"][dev]["free"]:
            if f["id"] == cid:
                return f.get("kind", "button")
        return "button"

    def get_mapping(self, dev, cid, create=False):
        ctrls = self.cfg["devices"][dev]["controls"]
        if cid not in ctrls and create:
            ctrls[cid] = default_mapping(self.control_kind(dev, cid))
        return ctrls.get(cid)

    # ---------------- diffusion vers le navigateur ----------------
    def push(self, item):
        self.outbox.append(item)

    def push_activity(self, dev, key, item):
        self.activity[(dev, key)] = item

    def state_payload(self):
        return {"type": "state", "version": VERSION, "layouts": LAYOUTS, "config": self.cfg,
                "ports": self.available_ports,
                "status": self.status(),
                "backend": self.backend.name if self.backend else None,
                "backend_error": self.backend_error,
                "target_error": self.osc.error,
                "out_ports": self.available_outs,
                "listen_error": self.osc_in_error,
                "leds": [f"{d}/{c}" for (d, c), on in self.leds.items() if on],
                "learn": {"dev": self.learn["dev"], "ctl": self.learn["ctl"]} if self.learn else None}

    def status(self):
        return {d: {"port": self.open_ports[d][0] if d in self.open_ports else None,
                    "connected": d in self.open_ports,
                    "error": self.port_errors.get(d),
                    "out_port": self.open_outs[d][0] if d in self.open_outs else None,
                    "identifying": bool(self.ident and self.ident["dev"] == d)} for d in DEVICE_IDS}

    async def flusher(self):
        while True:
            await asyncio.sleep(0.03)
            if not (self.outbox or self.activity) or not self.clients:
                self.outbox.clear()
                self.activity.clear()
                continue
            items = list(self.activity.values()) + self.outbox
            self.activity.clear()
            self.outbox = []
            data = json.dumps({"type": "batch", "items": items}, ensure_ascii=False)
            for ws in list(self.clients):
                try:
                    await ws.send_str(data)
                except Exception:
                    self.clients.discard(ws)

    async def send_state(self):
        data = json.dumps(self.state_payload(), ensure_ascii=False)
        for ws in list(self.clients):
            try:
                await ws.send_str(data)
            except Exception:
                self.clients.discard(ws)

    def state_soon(self):
        asyncio.ensure_future(self.send_state())

    # ---------------- ports MIDI ----------------
    def wanted_port(self, dev, ports, taken):
        pref = self.cfg["devices"][dev].get("port")
        if pref == "":
            return None
        if pref:
            return pref if pref in ports else None
        excl = LAYOUTS[dev].get("exclude", [])
        for pat in LAYOUTS[dev]["match"]:
            for p in ports:
                if p not in taken and pat in p.lower() and not any(x in p.lower() for x in excl):
                    return p
        return None

    def refresh_ports(self):
        if not self.backend:
            return False
        ports = self.backend.list_inputs()
        changed = ports != self.available_ports
        # pygame : un nouveau périphérique n'apparaît qu'après réinitialisation
        if self.backend.needs_reinit_for_hotplug():
            missing = any(self.wanted_port(d, ports, set()) is None and self.cfg["devices"][d].get("port") != ""
                          for d in DEVICE_IDS)
            self._tick = getattr(self, "_tick", 0) + 1
            if missing and self._tick % 3 == 0:
                self.backend.reinit()
                self.open_ports.clear()
                ports = self.backend.list_inputs()
                changed = True
        if ports != self.available_ports:
            log.info("Ports MIDI d'entrée disponibles : %s", " | ".join(ports) if ports else "(aucun)")
        self.available_ports = ports
        if self.ident:
            return changed
        taken = set()
        for d in DEVICE_IDS:
            want = self.wanted_port(d, ports, taken)
            cur = self.open_ports.get(d)
            if cur and (cur[0] != want or cur[0] not in ports):
                self.backend.close(cur[1])
                del self.open_ports[d]
                log.info("%s déconnecté (%s)", LAYOUTS[d]["name"], cur[0])
                changed = True
            if want and d not in self.open_ports:
                try:
                    h = self.backend.open(want, lambda msg, _d=d: self.loop.call_soon_threadsafe(self.on_midi, _d, msg))
                    self.open_ports[d] = (want, h)
                    self.port_errors.pop(d, None)
                    log.info("%s connecté sur « %s »", LAYOUTS[d]["name"], want)
                    changed = True
                except Exception as e:
                    msg = {"code": "err_open", "port": want, "err": str(e), "win": sys.platform.startswith("win")}
                    if self.port_errors.get(d) != msg:
                        log.warning("Impossible d'ouvrir « %s » : %s", want, e)
                        changed = True
                    self.port_errors[d] = msg
            if not want:
                self.port_errors.pop(d, None)
            if d in self.open_ports:
                taken.add(self.open_ports[d][0])
        if self.refresh_outputs():
            changed = True
        return changed

    # ---------------- sorties MIDI (LED) ----------------
    def wanted_out(self, dev, outs, taken):
        pref = self.cfg["devices"][dev].get("out_port")
        if pref == "":
            return None
        if pref:
            return pref if pref in outs else None
        inp = self.open_ports.get(dev, (None,))[0]
        if inp:
            if inp in outs and inp not in taken:
                return inp
            ni = norm_port_name(inp)
            for o in outs:
                if o not in taken and ni and norm_port_name(o) == ni:
                    return o
        excl = LAYOUTS[dev].get("exclude", [])
        for pat in LAYOUTS[dev]["match"]:
            for o in outs:
                if o not in taken and pat in o.lower() and not any(x in o.lower() for x in excl):
                    return o
        return None

    def refresh_outputs(self):
        if not self.backend:
            return False
        outs = self.backend.list_outputs()
        changed = outs != self.available_outs
        self.available_outs = outs
        taken = set()
        for d in DEVICE_IDS:
            want = self.wanted_out(d, outs, taken)
            cur = self.open_outs.get(d)
            if cur and (cur[0] != want or cur[0] not in outs):
                self.backend.close_output(cur[1])
                del self.open_outs[d]
                changed = True
            if want and d not in self.open_outs:
                try:
                    self.open_outs[d] = (want, self.backend.open_output(want))
                    log.info("%s : sortie LED sur « %s »", LAYOUTS[d]["name"], want)
                    changed = True
                    self.loop.call_later(0.3, self.resend_leds, d)
                except Exception as e:
                    log.warning("Sortie MIDI « %s » impossible à ouvrir : %s", want, e)
            if d in self.open_outs:
                taken.add(self.open_outs[d][0])
        return changed

    def led_msg(self, m, on):
        L = m.get("led") or {}
        if L.get("custom"):
            t, ch, num = L.get("type", "note"), int(L.get("ch", 0)), int(L.get("num", 0))
        else:
            b = m.get("binding")
            if not b or b["type"] not in ("note", "cc"):
                return None
            t, ch, num = b["type"], b["ch"], b["num"]
        try:
            val = int(float(L.get("on", 127) if on else L.get("off", 0)))
        except (TypeError, ValueError):
            val = 127 if on else 0
        st = (0x90 if t == "note" else 0xB0) | (ch & 15)
        return [st, num & 127, max(0, min(127, val))]

    def set_led(self, dev, cid, on, force=False):
        k = (dev, cid)
        if not force and self.leds.get(k) == on:
            return
        self.leds[k] = on
        m = self.cfg["devices"][dev]["controls"].get(cid)
        if not m:
            return
        self.push({"type": "led", "dev": dev, "ctl": cid, "on": on})
        msg = self.led_msg(m, on)
        out = self.open_outs.get(dev)
        if msg and out:
            try:
                self.backend.send(out[1], msg)
            except Exception as e:
                log.warning("Envoi LED impossible : %s", e)

    def resend_leds(self, dev):
        for cid, m in self.cfg["devices"][dev]["controls"].items():
            if (m.get("led") or {}).get("source", "none") != "none":
                self.set_led(dev, cid, self.leds.get((dev, cid), False), force=True)

    def local_led(self, dev, cid, m, ev):
        L = m.get("led") or {}
        if L.get("source") != "local":
            return
        mode = m.get("mode", "absolute")
        rt = self.runtime.get((dev, cid), {})
        if mode == "toggle":
            on = rt.get("toggle", False)
        elif mode in ("press", "press_release", "release"):
            on = bool(ev["on"])
        elif mode.startswith("rel"):
            on = rt.get("acc", 0) > float(m.get("min", 0)) if m.get("accumulate") else False
        else:
            on = ev["value"] > 0
        self.set_led(dev, cid, on)

    # ---------------- OSC entrant (retours) ----------------
    async def start_osc_in(self):
        if self.osc_in_transport:
            self.osc_in_transport.close()
            self.osc_in_transport = None
        port = int(self.cfg.get("listen_port") or 0)
        self.osc_in_error = None
        if port <= 0:
            return
        try:
            self.osc_in_transport, _ = await self.loop.create_datagram_endpoint(
                lambda: OscInProtocol(self), local_addr=("0.0.0.0", port))
            log.info("Écoute des retours OSC sur le port UDP %d", port)
        except OSError as e:
            self.osc_in_error = {"code": "err_listen", "port": port, "err": str(e)}
            log.warning("Impossible d'écouter les retours OSC sur le port %s : %s", port, e)

    def on_osc_in(self, address, args, src):
        shown = " ".join(f'"{a}"' if isinstance(a, str) else fmt_num(a) if isinstance(a, (int, float)) else str(a)
                         for a in args)
        self.push_activity("in", "oscin:" + address, {"type": "oscin", "address": address, "args": shown, "src": src})
        if not self.led_osc:
            return
        num = next((float(a) for a in args if isinstance(a, (int, float)) and not isinstance(a, bool)), None)
        if num is None:
            num = next((1.0 if a else 0.0 for a in args if isinstance(a, bool)), 1.0)
        for pat, dev, cid in self.led_osc:
            if address == pat or fnmatch.fnmatchcase(address, pat):
                L = self.cfg["devices"][dev]["controls"][cid]["led"]
                try:
                    th = float(L.get("thresh", 0.5))
                except (TypeError, ValueError):
                    th = 0.5
                on = abs(num - th) < 1e-6 if L.get("cond") == "eq" else num > th
                self.set_led(dev, cid, on)

    # ---------------- identification par appui ----------------
    def identify_start(self, dev):
        self.identify_cancel(silent=True)
        if not self.backend:
            return
        used = {p for p, _ in self.open_ports.values()}
        temps = []
        for p in self.backend.list_inputs():
            if p in used:
                continue
            try:
                h = self.backend.open(p, lambda msg, _p=p: self.loop.call_soon_threadsafe(self.identify_hit, _p, msg))
                temps.append(h)
            except Exception as e:
                log.warning("Identification : %s inaccessible (%s)", p, e)
        self.ident = {"dev": dev, "temps": temps,
                      "timer": self.loop.call_later(30, self.identify_timeout)}
        log.info("Identification du %s : écoute de %d port(s) libre(s)", LAYOUTS[dev]["name"], len(temps))
        if not temps:
            self.ident["timer"].cancel()
            self.ident = None
            self.push({"type": "toast", "error": True, "code": "ident_none"})
        self.state_soon()

    def identify_cancel(self, silent=False):
        if not self.ident:
            return
        self.ident["timer"].cancel()
        for h in self.ident["temps"]:
            self.backend.close(h)
        self.ident = None
        if not silent:
            self.refresh_ports()
            self.state_soon()

    def identify_timeout(self):
        if self.ident:
            self.push({"type": "toast", "error": True, "code": "ident_timeout"})
            self.identify_cancel()

    def identify_hit(self, port, msg):
        if not self.ident or not parse_midi(list(msg)):
            return
        dev = self.ident["dev"]
        self.identify_cancel(silent=True)
        for d in DEVICE_IDS:                         # le port ne peut servir qu'à un appareil
            if d != dev and self.cfg["devices"][d].get("port") == port:
                self.cfg["devices"][d]["port"] = None
        self.cfg["devices"][dev]["port"] = port
        self.save_soon()
        self.refresh_ports()
        log.info("%s identifié sur « %s »", LAYOUTS[dev]["name"], port)
        self.push({"type": "toast", "code": "ident_ok", "vars": {"dev": LAYOUTS[dev]["name"], "port": port}})
        self.state_soon()

    async def port_watcher(self):
        while True:
            try:
                if self.refresh_ports():
                    await self.send_state()
            except Exception as e:
                log.warning("Surveillance des ports : %s", e)
            await asyncio.sleep(2)

    # ---------------- MIDI entrant ----------------
    def on_midi(self, dev, msg):
        ev = parse_midi(list(msg))
        if not ev:
            return
        key = bkey(ev)
        # Apprentissage
        if self.learn and self.learn["dev"] == dev and self.learn_accept(ev):
            return
        cid = self.index[dev].get(key)
        item = {"type": "midi", "dev": dev, "ctl": cid, "key": key, "binding": {k: ev[k] for k in ("type", "ch", "num")},
                "text": binding_text(ev), "raw": ev["value"], "n": ev["value"] / ev["max"], "on": ev["on"]}
        if cid:
            m = self.cfg["devices"][dev]["controls"][cid]
            if m.get("mode", "").startswith("rel"):
                item["d"] = decode_relative(ev["value"], m["mode"])
            self.process(dev, cid, m, ev, item)
        self.push_activity(dev, key, item)

    def learn_accept(self, ev):
        L = self.learn
        kind = self.control_kind(L["dev"], L["ctl"])
        if L.get("binding"):
            if bkey(ev) == bkey(L["binding"]):
                L["values"].append(ev["value"])
            return True
        if kind in ("fader", "knob") and ev["type"] in ("note",):
            return True                    # ex. note de toucher des faders Mackie : on ignore
        if kind in ("button", "pad") and ev["type"] == "pb":
            return True
        if ev["type"] == "note" and not ev["on"]:
            return True
        L["binding"] = {"type": ev["type"], "ch": ev["ch"], "num": ev["num"]}
        L["values"] = [ev["value"]]
        if kind == "knob" and ev["type"] == "cc":
            L["timer"] = self.loop.call_later(1.0, self.learn_finish)
            self.push({"type": "learn_progress", "code": "learn_progress_enc"})
        else:
            self.learn_finish()
        return True

    def learn_start(self, dev, ctl):
        self.learn_cancel(silent=True)
        self.learn = {"dev": dev, "ctl": ctl, "binding": None, "values": []}
        self.state_soon()

    def learn_cancel(self, silent=False):
        if self.learn and self.learn.get("timer"):
            self.learn["timer"].cancel()
        self.learn = None
        if not silent:
            self.state_soon()

    def learn_finish(self):
        L = self.learn
        if not L or not L.get("binding"):
            return
        dev, ctl, b = L["dev"], L["ctl"], L["binding"]
        kind = self.control_kind(dev, ctl)
        removed = None
        enc_undetected = False
        # retirer cette affectation d'un autre contrôle
        for other, m in self.cfg["devices"][dev]["controls"].items():
            if other != ctl and m.get("binding") and bkey(m["binding"]) == bkey(b):
                m["binding"] = None
                removed = other
        m = self.get_mapping(dev, ctl, create=True)
        m["binding"] = b
        if kind == "knob" and b["type"] == "cc":
            enc = classify_encoder(L["values"])
            if enc:
                m["mode"] = enc
                if enc.startswith("rel") and m.get("args", "$v") == "$v" and not m.get("address"):
                    m["accumulate"] = False
            else:
                enc_undetected = True
        elif kind == "fader":
            m["mode"] = "absolute"
        self.learn = None
        self.runtime.pop((dev, ctl), None)
        self.rebuild_index()
        self.save_soon()
        self.push({"type": "learned", "dev": dev, "ctl": ctl, "key": bkey(b),
                   "binding": b, "removed": removed, "enc_undetected": enc_undetected})
        self.state_soon()

    def control_name(self, dev, cid):
        c = layout_control(dev, cid)
        if c:
            return c["name"]
        for f in self.cfg["devices"][dev]["free"]:
            if f["id"] == cid:
                return f.get("name", cid)
        return cid

    # ---------------- traitement -> OSC ----------------
    def compute(self, dev, cid, m, ev):
        """Renvoie le contexte de valeur ou None si rien à envoyer."""
        mode = m.get("mode", "absolute")
        lo, hi = float(m.get("min", 0)), float(m.get("max", 1))
        n = ev["value"] / ev["max"]
        ctx = {"raw": ev["value"], "n": n, "d": 0}
        rt = self.runtime.setdefault((dev, cid), {"toggle": False, "acc": lo})
        if mode.startswith("rel"):
            d = decode_relative(ev["value"], mode)
            if d == 0:
                return None
            ctx["d"] = d
            step = float(m.get("step", 1))
            if m.get("accumulate"):
                a, b = min(lo, hi), max(lo, hi)
                rt["acc"] = max(a, min(b, rt["acc"] + d * step))
                v = rt["acc"]
            else:
                v = d * step
        elif mode == "absolute":
            v = lo + n * (hi - lo)
        else:
            pressed = ev["on"]
            if mode == "press":
                if not pressed:
                    return None
                v = hi
            elif mode == "release":
                if pressed:
                    return None
                v = hi
            elif mode == "press_release":
                v = hi if pressed else lo
            elif mode == "toggle":
                if not pressed:
                    return None
                rt["toggle"] = not rt["toggle"]
                v = hi if rt["toggle"] else lo
            else:
                return None
        if m.get("vtype") == "i":
            v = int(round(v))
        else:
            v = float(v)
        ctx["v"] = v
        return ctx

    def process(self, dev, cid, m, ev, item=None):
        ctx = self.compute(dev, cid, m, ev)
        self.local_led(dev, cid, m, ev)
        if ctx is None:
            return
        if item is not None:
            item["v"] = ctx["v"]
            if "acc" in self.runtime.get((dev, cid), {}) and m.get("accumulate"):
                item["acc_n"] = self._acc_norm(m, ctx["v"])
        self.send_osc(dev, cid, m, ctx)

    @staticmethod
    def _acc_norm(m, v):
        lo, hi = float(m.get("min", 0)), float(m.get("max", 1))
        return 0 if hi == lo else (v - lo) / (hi - lo)

    def send_osc(self, dev, cid, m, ctx):
        addr = (m.get("address") or "").strip()
        if not addr or not self.cfg.get("osc_enabled", True):
            return
        if not addr.startswith("/"):
            addr = "/" + addr
        args = build_args(m.get("args", ""), ctx)
        shown = " ".join(f'"{a}"' if isinstance(a, str) else fmt_num(a) for a in args)
        try:
            self.osc.send(addr, args)
            self.push_activity(dev, "osc:" + addr, {"type": "osc", "dev": dev, "ctl": cid,
                                                    "address": addr, "args": shown, "ok": True})
        except Exception as e:
            self.push({"type": "osc", "dev": dev, "ctl": cid, "address": addr, "args": shown,
                       "ok": False, "error": str(e), "target_error": self.osc.error})

    def test_send(self, dev, cid):
        m = self.get_mapping(dev, cid)
        if not m:
            return
        hi = float(m.get("max", 1))
        v = int(round(hi)) if m.get("vtype") == "i" else hi
        ctx = {"raw": 127, "n": 1.0, "d": 1, "v": v}
        if m.get("mode", "").startswith("rel") and not m.get("accumulate"):
            s = float(m.get("step", 1))
            ctx["v"] = int(round(s)) if m.get("vtype") == "i" else s
        self.send_osc(dev, cid, m, ctx)

    # ---------------- commandes du navigateur ----------------
    async def handle(self, data):
        t = data.get("type")
        dev = data.get("dev")
        if dev is not None and dev not in DEVICE_IDS:
            return
        if t == "learn":
            self.learn_start(dev, data["ctl"])
        elif t == "learn_cancel":
            self.learn_cancel()
        elif t == "set_mapping":
            m = self.get_mapping(dev, data["ctl"], create=True)
            allowed = ("address", "args", "mode", "min", "max", "vtype", "step", "accumulate")
            for k in allowed:
                if k in data["mapping"]:
                    m[k] = data["mapping"][k]
            if isinstance(data["mapping"].get("led"), dict):
                led = default_led()
                led.update(m.get("led") or {})
                led.update(data["mapping"]["led"])
                m["led"] = led
            for k in ("min", "max", "step"):
                try:
                    m[k] = float(m[k])
                except (TypeError, ValueError):
                    m[k] = default_mapping("fader")[k]
            self.runtime.pop((dev, data["ctl"]), None)
            self.rebuild_index()
            if (m.get("led") or {}).get("source", "none") == "none":
                self.leds.pop((dev, data["ctl"]), None)
            else:
                self.set_led(dev, data["ctl"], self.leds.get((dev, data["ctl"]), False), force=True)
            self.save_soon()
            self.state_soon()
        elif t == "bind":
            b = data["binding"]
            b = {"type": b["type"], "ch": int(b["ch"]), "num": int(b["num"])}
            for other, om in self.cfg["devices"][dev]["controls"].items():
                if om.get("binding") and bkey(om["binding"]) == bkey(b):
                    om["binding"] = None
            m = self.get_mapping(dev, data["ctl"], create=True)
            m["binding"] = b
            if self.control_kind(dev, data["ctl"]) == "fader":
                m["mode"] = "absolute"
            self.runtime.pop((dev, data["ctl"]), None)
            self.rebuild_index()
            self.save_soon()
            self.push({"type": "learned", "dev": dev, "ctl": data["ctl"], "key": bkey(b),
                       "binding": b, "removed": None, "enc_undetected": False})
            self.state_soon()
        elif t == "set_label":
            self.set_free_field(dev, data["ctl"], "name", data.get("name", ""))
        elif t == "set_free_kind":
            self.set_free_field(dev, data["ctl"], "kind", data.get("kind", "button"))
        elif t == "unbind":
            m = self.get_mapping(dev, data["ctl"])
            if m:
                m["binding"] = None
            self.rebuild_index()
            self.save_soon()
            self.state_soon()
        elif t == "reset":
            self.cfg["devices"][dev]["controls"].pop(data["ctl"], None)
            self.cfg["devices"][dev]["free"] = [f for f in self.cfg["devices"][dev]["free"] if f["id"] != data["ctl"]]
            self.rebuild_index()
            self.save_soon()
            self.state_soon()
        elif t == "add_free":
            b = data["binding"]
            self.cfg["free_seq"] = self.cfg.get("free_seq", 0) + 1
            cid = f"libre{self.cfg['free_seq']}"
            kind = {"pb": "fader", "cc": "knob"}.get(b["type"], "button")
            self.cfg["devices"][dev]["free"].append({"id": cid, "kind": kind, "name": ""})
            m = self.get_mapping(dev, cid, create=True)
            m["binding"] = {"type": b["type"], "ch": int(b["ch"]), "num": int(b["num"])}
            self.rebuild_index()
            self.save_soon()
            await self.send_state()
            self.push({"type": "select", "dev": dev, "ctl": cid})
        elif t == "set_target":
            self.cfg["target"] = {"host": str(data.get("host", "")).strip(), "port": int(data.get("port", 8000))}
            self.apply_target()
            self.save_soon()
            self.state_soon()
        elif t == "set_osc_enabled":
            self.cfg["osc_enabled"] = bool(data.get("enabled"))
            self.save_soon()
            self.state_soon()
        elif t == "set_port":
            self.cfg["devices"][dev]["port"] = data.get("port")
            self.save_soon()
            self.refresh_ports()
            self.state_soon()
        elif t == "set_lang":
            if data.get("lang") in ("fr", "en", "es", "it", "de", "pt", "nl", "pl", "cs", "sv"):
                self.cfg["lang"] = data["lang"]
                self.save_soon()
        elif t == "test_led":
            self.set_led(dev, data["ctl"], bool(data.get("on")), force=True)
        elif t == "set_out_port":
            self.cfg["devices"][dev]["out_port"] = data.get("port")
            self.save_soon()
            self.refresh_outputs()
            self.state_soon()
        elif t == "set_listen_port":
            try:
                self.cfg["listen_port"] = max(0, min(65535, int(data.get("port", 0))))
            except (TypeError, ValueError):
                self.cfg["listen_port"] = 0
            await self.start_osc_in()
            self.save_soon()
            self.state_soon()
        elif t == "identify":
            self.identify_start(dev)
        elif t == "identify_cancel":
            self.identify_cancel()
        elif t == "test":
            self.test_send(dev, data["ctl"])
        elif t == "import":
            cfg = data.get("config")
            if isinstance(cfg, dict) and "devices" in cfg:
                self.cfg = cfg
                for d in DEVICE_IDS:
                    self.cfg["devices"].setdefault(d, {"port": None, "controls": {}, "free": []})
                    self.cfg["devices"][d].setdefault("free", [])
                    self.cfg["devices"][d].setdefault("controls", {})
                    self.cfg["devices"][d].setdefault("out_port", None)
                self.cfg.setdefault("listen_port", 8001)
                self.leds.clear()
                await self.start_osc_in()
                self.runtime.clear()
                self.rebuild_index()
                self.apply_target()
                self.save_now()
                self.refresh_ports()
                self.state_soon()
        elif t == "simulate" and isinstance(self.backend, DemoBackend):
            port = data.get("port") or self.open_ports.get(dev, (None,))[0]
            if port:
                self.backend.inject(port, data["msg"])

    def set_free_field(self, dev, cid, field, value):
        for f in self.cfg["devices"][dev]["free"]:
            if f["id"] == cid:
                f[field] = value
        self.save_soon()
        self.state_soon()


# --------------------------------------------------------------------------
# Serveur web
# --------------------------------------------------------------------------
def make_app(bridge: Bridge):
    app = web.Application()

    async def index(request):
        return web.FileResponse(WEB_DIR / "index.html", headers={"Cache-Control": "no-store"})

    async def config_export(request):
        return web.json_response(bridge.cfg, dumps=lambda o: json.dumps(o, indent=2, ensure_ascii=False),
                                 headers={"Content-Disposition": 'attachment; filename="mwaves-config.json"'})

    async def ws_handler(request):
        ws = web.WebSocketResponse(heartbeat=20)
        await ws.prepare(request)
        bridge.clients.add(ws)
        await ws.send_str(json.dumps(bridge.state_payload(), ensure_ascii=False))
        try:
            async for msg in ws:
                if msg.type == WSMsgType.TEXT:
                    try:
                        await bridge.handle(json.loads(msg.data))
                    except Exception as e:
                        log.exception("Commande refusée : %s", e)
        finally:
            bridge.clients.discard(ws)
        return ws

    async def i18n(request):
        return web.FileResponse(WEB_DIR / "i18n.js", headers={"Cache-Control": "no-store",
                                                             "Content-Type": "text/javascript; charset=utf-8"})

    app.router.add_get("/", index)
    app.router.add_get("/i18n.js", i18n)
    app.router.add_get("/config.json", config_export)
    app.router.add_get("/ws", ws_handler)
    return app


async def main_async(args):
    loop = asyncio.get_running_loop()
    backend, err = make_backend(args.demo)
    if err:
        log.error("Aucun pilote MIDI disponible (%s)", err["err"])
    else:
        log.info("Pilote MIDI : %s", backend.name)
    cfg_path = Path(args.config) if args.config else config_dir() / "config.json"
    bridge = Bridge(loop, backend, err, cfg_path)
    bridge.refresh_ports()
    await bridge.start_osc_in()
    app = make_app(bridge)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    host = "0.0.0.0" if args.lan else "127.0.0.1"
    site = web.TCPSite(runner, host, args.http_port)
    await site.start()
    url = f"http://localhost:{args.http_port}"
    log.info("%s %s — interface : %s", APP_NAME, VERSION, url)
    if args.lan:
        log.info("Accessible aussi depuis le réseau local sur le port %s", args.http_port)
    log.info("Configuration : %s  —  Ctrl+C pour quitter", cfg_path)
    if not args.no_browser:
        loop.call_later(0.6, lambda: webbrowser.open(url))
    asyncio.ensure_future(bridge.flusher())
    asyncio.ensure_future(bridge.port_watcher())
    try:
        await asyncio.Event().wait()
    finally:
        if bridge._save_handle:
            bridge.save_now()
        await runner.cleanup()


def main():
    p = argparse.ArgumentParser(description=APP_NAME)
    p.add_argument("--http-port", type=int, default=8765, help="port de l'interface web (8765)")
    p.add_argument("--lan", action="store_true", help="interface accessible depuis le réseau local")
    p.add_argument("--no-browser", action="store_true", help="ne pas ouvrir le navigateur")
    p.add_argument("--config", help="chemin d'un fichier de configuration")
    p.add_argument("--demo", action="store_true", help="ports MIDI fictifs pour essayer sans matériel")
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s  %(message)s", datefmt="%H:%M:%S")
    try:
        asyncio.run(main_async(args))
    except KeyboardInterrupt:
        print("\nArrêt.")
    except OSError as e:
        log.error("Démarrage impossible : %s (le port %s est peut-être déjà utilisé — appli déjà ouverte ?)",
                  e, args.http_port)
        if getattr(sys, "frozen", False):
            input("Entrée pour fermer…")


if __name__ == "__main__":
    main()
