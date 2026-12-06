# -*- coding: utf-8 -*-
"""
CompressLab - moteur de compression / décompression / métriques.

Techniques : zstd, zlib, lzip, avif, djvu, wma, dts, e-ac-3, vp8
Métriques  : audio -> MSE, MAE, PSNR | vidéo & image -> SSIM, MSE, PSNR
Toutes     : taille, ratio, temps de compression et de décompression.
"""
import hashlib
import json
import lzma
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import zlib
from dataclasses import dataclass, field

import numpy as np
from PIL import Image

CHUNK = 1 << 20  # 1 Mio
MAGIC = b"CPXB1"
IS_WIN = sys.platform.startswith("win")


class EngineError(Exception):
    pass


# --------------------------------------------------------------------------
# Catalogue des techniques
# --------------------------------------------------------------------------
@dataclass
class Tech:
    key: str
    label: str
    subtitle: str
    group: str          # 'generic' | 'image' | 'audio' | 'video'
    lossless: bool
    accepts: tuple      # catégories acceptées
    ext: str            # extension du fichier compressé
    restored_ext: dict = field(default_factory=dict)


TECHS = [
    Tech("zstd", "Zstandard", "Facebook · rapide · sans perte", "generic", True,
         ("audio", "video", "image", "other"), ".zst"),
    Tech("zlib", "zlib (Deflate)", "Standard universel · sans perte", "generic", True,
         ("audio", "video", "image", "other"), ".zz"),
    Tech("lzip", "lzip (LZMA)", "Taux élevé · sans perte", "generic", True,
         ("audio", "video", "image", "other"), ".lz"),
    Tech("avif", "AVIF", "Image · AV1 · avec perte", "image", False,
         ("image",), ".avif"),
    Tech("djvu", "DjVu", "Image / document · avec perte", "image", False,
         ("image",), ".djvu"),
    Tech("wma", "WMA", "Audio · Windows Media 2", "audio", False,
         ("audio",), ".wma"),
    Tech("dts", "DTS", "Audio · Coherent Acoustics", "audio", False,
         ("audio",), ".dts"),
    Tech("eac3", "E-AC-3", "Audio · Dolby Digital Plus", "audio", False,
         ("audio",), ".eac3"),
    Tech("vp8", "VP8", "Vidéo · WebM · avec perte", "video", False,
         ("video",), ".webm"),
]
TECH_BY_KEY = {t.key: t for t in TECHS}

IMG_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tif", ".tiff", ".webp",
           ".ppm", ".pgm", ".avif", ".heic"}
AUD_EXT = {".wav", ".mp3", ".flac", ".ogg", ".oga", ".opus", ".m4a", ".aac",
           ".wma", ".aiff", ".aif", ".ac3", ".eac3", ".dts"}
VID_EXT = {".mp4", ".mkv", ".avi", ".mov", ".webm", ".flv", ".wmv", ".mpg",
           ".mpeg", ".m4v", ".ts", ".3gp"}


# --------------------------------------------------------------------------
# Outils externes
# --------------------------------------------------------------------------
def find_ffmpeg():
    p = shutil.which("ffmpeg")
    if p:
        return p
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return None


FFMPEG = find_ffmpeg()


def _popen_kwargs():
    if IS_WIN:
        return {"creationflags": 0x08000000}  # CREATE_NO_WINDOW
    return {}


_ENC = None


def ffmpeg_encoders():
    global _ENC
    if _ENC is None:
        _ENC = ""
        if FFMPEG:
            try:
                p = subprocess.run([FFMPEG, "-hide_banner", "-encoders"], capture_output=True,
                                   text=True, errors="replace", **_popen_kwargs())
                _ENC = p.stdout
            except Exception:
                pass
    return _ENC


def find_tool(name):
    """Cherche un exécutable (PATH, dossiers d'installation Windows, ./tools)."""
    p = shutil.which(name)
    if p:
        return p
    exe = name + (".exe" if IS_WIN else "")
    cands = []
    for env in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
        base = os.environ.get(env)
        if base:
            cands += [os.path.join(base, "DjVuLibre", exe),
                      os.path.join(base, "Programs", "DjVuLibre", exe)]
    here = os.path.dirname(os.path.abspath(__file__))
    cands += [os.path.join(here, "tools", "djvulibre", exe), os.path.join(here, "tools", exe)]
    for c in cands:
        if os.path.isfile(c):
            return c
    return None


def pillow_avif():
    try:
        from PIL import features
        return bool(features.check("avif"))
    except Exception:
        return False


DJVU_HELP = ("DjVuLibre n'est pas installé.\n"
             "Windows : installez-le depuis https://djvu.sourceforge.net (programme d'installation DjVuLibre),\n"
             "puis relancez CompressLab (il le trouve tout seul dans Program Files).\n"
             "Linux : sudo apt install djvulibre-bin · macOS : brew install djvulibre")


def availability():
    """{clé: (ok, message d'aide)} - quels moteurs fonctionnent sur cette machine."""
    enc = ffmpeg_encoders()
    r = {}
    for k in ("zlib", "lzip"):
        r[k] = (True, "")
    try:
        _zstd_backend()
        r["zstd"] = (True, "")
    except EngineError:
        r["zstd"] = (False, "Zstandard : installez le paquet avec  pip install zstandard")
    r["avif"] = ((True, "") if (pillow_avif() or "libaom-av1" in enc) else
                 (False, "AVIF : mettez Pillow à jour (pip install -U pillow) ou installez FFmpeg avec libaom."))
    r["djvu"] = ((True, "") if (find_tool("c44") and find_tool("ddjvu")) else (False, DJVU_HELP))
    nof = "FFmpeg est introuvable : pip install imageio-ffmpeg"
    for k, enc_name in (("wma", "wmav2"), ("dts", "dca"), ("eac3", "eac3"), ("vp8", "libvpx ")):
        if not FFMPEG:
            r[k] = (False, nof)
        elif enc_name not in enc:
            r[k] = (False, f"Cette version de FFmpeg n'a pas l'encodeur {enc_name.strip()}. "
                           "Installez un FFmpeg complet (https://www.gyan.dev/ffmpeg/builds).")
        else:
            r[k] = (True, "")
    return r


# --------------------------------------------------------------------------
# Réglage de qualité (curseur 0-100) pour les techniques avec perte
# --------------------------------------------------------------------------
DEFAULT_Q = {"avif": 60, "djvu": 100, "wma": 56, "dts": 88, "eac3": 35, "vp8": 90}
DTS_RATES = [320, 384, 448, 512, 640, 768, 1024]


def audio_bitrate(tech, q):
    q = max(0, min(100, q))
    if tech == "wma":
        return max(32, int(round((32 + (320 - 32) * q / 100) / 16)) * 16)
    if tech == "eac3":
        return max(32, int(round((32 + (640 - 32) * q / 100) / 16)) * 16)
    return DTS_RATES[int(round(q / 100 * (len(DTS_RATES) - 1)))]


def vp8_crf(q):
    return int(round(4 + (100 - max(0, min(100, q))) * 0.59))


def djvu_slices(q):
    q = max(0, min(100, q))
    v = [int(20 + 0.54 * q), int(30 + 0.54 * q), int(40 + 0.54 * q), int(46 + 0.53 * q)]
    return ",".join(str(min(99, x)) for x in v)


def quality_label(tech, q):
    if tech == "avif":
        return f"qualité AVIF {max(1, q)}"
    if tech == "djvu":
        return f"tranches {djvu_slices(q)}"
    if tech in ("wma", "dts", "eac3"):
        return f"{audio_bitrate(tech, q)} kbit/s"
    if tech == "vp8":
        return f"CRF {vp8_crf(q)}  (plus bas = meilleur)"
    return "sans perte : pas de réglage"


def need_ffmpeg():
    if not FFMPEG:
        raise EngineError("FFmpeg est introuvable. Installez-le (https://ffmpeg.org) "
                          "ou lancez : pip install imageio-ffmpeg")


def probe(path):
    """Retourne durée, présence de flux audio/vidéo, fréquence d'échantillonnage."""
    need_ffmpeg()
    p = subprocess.run([FFMPEG, "-hide_banner", "-i", path], capture_output=True,
                       text=True, errors="replace", **_popen_kwargs())
    s = p.stderr
    info = {"duration": 0.0, "audio": False, "video": False, "sr": 44100, "ch": 2,
            "w": 0, "h": 0, "fps": 25.0}
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", s)
    if m:
        info["duration"] = int(m[1]) * 3600 + int(m[2]) * 60 + float(m[3])
    for line in s.splitlines():
        if "Stream #" in line and "Audio:" in line:
            info["audio"] = True
            m = re.search(r"(\d+) Hz", line)
            if m:
                info["sr"] = int(m[1])
            info["ch"] = 1 if "mono" in line else (2 if "stereo" in line else 6)
        if "Stream #" in line and "Video:" in line and "attached pic" not in line:
            info["video"] = True
            m = re.search(r",\s*(\d{2,5})x(\d{2,5})", line)
            if m:
                info["w"], info["h"] = int(m[1]), int(m[2])
            m = re.search(r"([\d.]+) fps", line)
            if m:
                info["fps"] = float(m[1])
    return info


def detect_category(path):
    ext = os.path.splitext(path)[1].lower()
    if ext in IMG_EXT:
        return "image"
    if ext in AUD_EXT:
        return "audio"
    if ext in VID_EXT:
        return "video"
    try:
        with open(path, "rb") as f:
            head = f.read(2048)
        if head and not head.count(b"\x00") and sum(
                32 <= c < 127 or c in (9, 10, 13) or c >= 128 for c in head) / len(head) > 0.97:
            return "other"  # fichier texte
    except OSError:
        pass
    if FFMPEG:
        try:
            i = probe(path)
            if i["duration"] > 0 and i["video"]:
                return "video"
            if i["duration"] > 0 and i["audio"]:
                return "audio"
        except Exception:
            pass
    try:
        Image.open(path).verify()
        return "image"
    except Exception:
        return "other"


def run_ffmpeg(args, duration=None, cb=None, lo=0.0, hi=1.0, cwd=None):
    need_ffmpeg()
    cmd = [FFMPEG, "-y", "-hide_banner", "-loglevel", "error", "-nostats",
           "-progress", "pipe:1"] + args
    err = tempfile.TemporaryFile()
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err, text=True,
                         cwd=cwd, **_popen_kwargs())
    for line in p.stdout:
        if cb and duration and line.startswith("out_time_us="):
            try:
                t = int(line.split("=")[1]) / 1e6
                cb(lo + (hi - lo) * min(1.0, t / duration))
            except ValueError:
                pass
    p.wait()
    if p.returncode != 0:
        err.seek(0)
        msg = err.read().decode(errors="replace")[-600:]
        raise EngineError("FFmpeg a échoué :\n" + msg)
    if cb:
        cb(hi)


# --------------------------------------------------------------------------
# Algorithmes sans perte : zlib, zstd, lzip
# --------------------------------------------------------------------------
def _zstd_backend():
    try:
        import zstandard
        return "zstandard", zstandard
    except ImportError:
        pass
    try:
        from compression import zstd  # Python 3.14+
        return "stdlib", zstd
    except ImportError:
        pass
    if shutil.which("zstd"):
        return "cli", None
    raise EngineError("Zstandard indisponible : pip install zstandard")


LZ_DICT_MIN, LZ_DICT_MAX = 1 << 12, 1 << 26


def _lz_filters(dict_size):
    return [{"id": lzma.FILTER_LZMA1, "preset": 9 | lzma.PRESET_EXTREME,
             "dict_size": dict_size, "lc": 3, "lp": 0, "pb": 2}]


def _lz_dict_for(size):
    d = LZ_DICT_MIN
    while d < size and d < LZ_DICT_MAX:
        d <<= 1
    return d


def _stream_copy(src, dst, make, cb, lo, hi):
    """Lit src par blocs, applique make() -> (feed, finish)."""
    total = max(1, os.path.getsize(src))
    done = 0
    feed, finish = make
    with open(src, "rb") as f, open(dst, "wb") as o:
        while True:
            b = f.read(CHUNK)
            if not b:
                break
            out = feed(b)
            if out:
                o.write(out)
            done += len(b)
            cb(lo + (hi - lo) * done / total)
        out = finish()
        if out:
            o.write(out)
    cb(hi)


def compress_generic(tech, src, dst, cb):
    if tech == "zlib":
        c = zlib.compressobj(9)
        _stream_copy(src, dst, (c.compress, c.flush), cb, 0, 1)
    elif tech == "zstd":
        kind, mod = _zstd_backend()
        if kind == "zstandard":
            c = mod.ZstdCompressor(level=19, threads=-1).compressobj()
            _stream_copy(src, dst, (c.compress, c.flush), cb, 0, 1)
        elif kind == "stdlib":
            c = mod.ZstdCompressor(level=19)
            _stream_copy(src, dst, (c.compress, c.flush), cb, 0, 1)
        else:
            cb(0.05)
            r = subprocess.run(["zstd", "-19", "-T0", "-q", "-f", "-o", dst, src],
                               capture_output=True, **_popen_kwargs())
            if r.returncode:
                raise EngineError(r.stderr.decode(errors="replace"))
            cb(1)
    elif tech == "lzip":
        size = os.path.getsize(src)
        dsz = _lz_dict_for(size)
        enc = lzma.LZMACompressor(lzma.FORMAT_RAW, filters=_lz_filters(dsz))
        crc = 0
        dsb = dsz.bit_length() - 1
        total = max(1, size)
        done = 0
        with open(src, "rb") as f, open(dst, "wb") as o:
            o.write(b"LZIP" + bytes([1, dsb]))
            while True:
                b = f.read(CHUNK)
                if not b:
                    break
                crc = zlib.crc32(b, crc)
                o.write(enc.compress(b))
                done += len(b)
                cb(done / total)
            o.write(enc.flush())
            member = o.tell() + 20
            o.write(struct.pack("<IQQ", crc & 0xFFFFFFFF, size, member))
        cb(1)


def decompress_generic(tech, src, dst, cb):
    if tech == "zlib":
        d = zlib.decompressobj()
        _stream_copy(src, dst, (d.decompress, d.flush), cb, 0, 1)
    elif tech == "zstd":
        kind, mod = _zstd_backend()
        if kind == "zstandard":
            d = mod.ZstdDecompressor().decompressobj()
            _stream_copy(src, dst, (d.decompress, lambda: b""), cb, 0, 1)
        elif kind == "stdlib":
            d = mod.ZstdDecompressor()
            _stream_copy(src, dst, (d.decompress, lambda: b""), cb, 0, 1)
        else:
            cb(0.05)
            r = subprocess.run(["zstd", "-d", "-q", "-f", "-o", dst, src],
                               capture_output=True, **_popen_kwargs())
            if r.returncode:
                raise EngineError(r.stderr.decode(errors="replace"))
            cb(1)
    elif tech == "lzip":
        total = os.path.getsize(src)
        with open(src, "rb") as f:
            head = f.read(6)
            if head[:4] != b"LZIP":
                raise EngineError("Fichier lzip invalide.")
            dsb = head[5]
            dsz = (1 << (dsb & 0x1F)) - ((1 << (dsb & 0x1F)) // 16) * (dsb >> 5)
            f.seek(-20, os.SEEK_END)
            crc_exp, size_exp, _ = struct.unpack("<IQQ", f.read(20))
            f.seek(6)
            dec = lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=_lz_filters(dsz))
            crc = 0
            n = 0
            read = 6
            with open(dst, "wb") as o:
                while not dec.eof:
                    b = f.read(CHUNK)
                    if not b:
                        break
                    read += len(b)
                    out = dec.decompress(b)
                    crc = zlib.crc32(out, crc)
                    n += len(out)
                    o.write(out)
                    cb(min(1.0, read / total))
            if (crc & 0xFFFFFFFF) != crc_exp or n != size_exp:
                raise EngineError("lzip : somme de contrôle incorrecte.")
        cb(1)


# --------------------------------------------------------------------------
# Image : AVIF (Pillow) et DjVu (DjVuLibre)
# --------------------------------------------------------------------------
def _load_rgb(path):
    im = Image.open(path)
    im.load()
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGB", im.size, (255, 255, 255))
        bg.paste(im, mask=im.split()[3])
        return bg
    return im.convert("RGB")


def compress_image(tech, src, dst, cb, workdir, q=None):
    q = DEFAULT_Q[tech] if q is None else q
    cb(0.1)
    im = _load_rgb(src)
    if tech == "avif":
        if pillow_avif():
            cb(0.3)
            im.save(dst, "AVIF", quality=max(1, q), speed=6)
        elif FFMPEG and "libaom-av1" in ffmpeg_encoders():
            png = os.path.join(workdir, "_in.png")
            im.save(png, "PNG")
            cb(0.3)
            run_ffmpeg(["-i", png, "-c:v", "libaom-av1", "-crf", str(int(63 - 0.62 * max(0, min(100, q)))), "-b:v", "0",
                        "-cpu-used", "6", "-still-picture", "1", "-pix_fmt", "yuv420p",
                        "-f", "avif", dst])
        else:
            raise EngineError("AVIF indisponible : pip install -U pillow  (version 11.3 ou plus)")
    else:  # djvu
        c44 = find_tool("c44")
        if not c44:
            raise EngineError(DJVU_HELP)
        ppm = os.path.join(workdir, "_in.ppm")
        im.save(ppm, "PPM")
        cb(0.3)
        if os.path.exists(dst):
            os.remove(dst)
        r = subprocess.run([c44, "-slice", djvu_slices(q), ppm, dst],
                           capture_output=True, **_popen_kwargs())
        if r.returncode:
            raise EngineError(r.stderr.decode(errors="replace") or "c44 a échoué.")
    cb(1)


def decompress_image(tech, src, dst, cb, workdir):
    cb(0.2)
    if tech == "avif":
        if pillow_avif():
            im = Image.open(src)
            im.load()
            im.convert("RGB").save(dst, "PNG")
        else:
            run_ffmpeg(["-i", src, "-frames:v", "1", dst])
    else:
        dd = find_tool("ddjvu")
        if not dd:
            raise EngineError(DJVU_HELP)
        ppm = os.path.join(workdir, "_out.ppm")
        r = subprocess.run([dd, "-format=ppm", src, ppm], capture_output=True,
                           **_popen_kwargs())
        if r.returncode:
            raise EngineError(r.stderr.decode(errors="replace") or "ddjvu a échoué.")
        Image.open(ppm).convert("RGB").save(dst, "PNG")
    cb(1)


# --------------------------------------------------------------------------
# Audio : WMA, DTS, E-AC-3 (FFmpeg)
# --------------------------------------------------------------------------
def compress_audio(tech, src, dst, cb, q=None):
    q = DEFAULT_Q[tech] if q is None else q
    kbps = audio_bitrate(tech, q)
    info = probe(src)
    if not info["audio"]:
        raise EngineError("Aucun flux audio dans ce fichier.")
    dur = info["duration"]
    sr = info["sr"] if info["sr"] in (32000, 44100, 48000) else 48000
    ch = min(info["ch"], 2) if tech != "wma" else min(info["ch"], 2)
    common = ["-i", src, "-vn", "-ar", str(sr), "-ac", str(ch)]
    if tech == "wma":
        args = common + ["-c:a", "wmav2", "-b:a", f"{kbps}k", "-f", "asf", dst]
    elif tech == "dts":
        args = common + ["-c:a", "dca", "-strict", "-2", "-b:a", f"{kbps}k", "-f", "dts", dst]
    else:
        args = common + ["-c:a", "eac3", "-b:a", f"{kbps}k", "-f", "eac3", dst]
    run_ffmpeg(args, dur, cb)


def decompress_audio(tech, src, dst, cb):
    dur = probe(src)["duration"] or None
    fmt = {"wma": "asf", "dts": "dts", "eac3": "eac3"}[tech]
    run_ffmpeg(["-f", fmt, "-i", src, "-c:a", "pcm_s16le", dst], dur, cb)


# --------------------------------------------------------------------------
# Vidéo : VP8 (libvpx) dans WebM
# --------------------------------------------------------------------------
VF_EVEN = "scale=trunc(iw/2)*2:trunc(ih/2)*2,format=yuv420p"


def compress_video(src, dst, cb, q=None):
    q = DEFAULT_Q["vp8"] if q is None else q
    info = probe(src)
    if not info["video"]:
        raise EngineError("Aucun flux vidéo dans ce fichier.")
    dur = info["duration"]
    base = ["-i", src, "-vf", VF_EVEN, "-c:v", "libvpx", "-crf", str(vp8_crf(q)), "-b:v", "4M",
            "-deadline", "good", "-cpu-used", "4", "-auto-alt-ref", "0"]
    audio = ["-c:a", "libopus", "-b:a", "128k"] if info["audio"] else ["-an"]
    try:
        run_ffmpeg(base + audio + ["-f", "webm", dst], dur, cb)
    except EngineError:
        run_ffmpeg(base + ["-an", "-f", "webm", dst], dur, cb)


def decompress_video(src, dst, cb):
    dur = probe(src)["duration"] or None
    info = probe(src)
    audio = ["-c:a", "pcm_s16le"] if info["audio"] else ["-an"]
    run_ffmpeg(["-i", src, "-c:v", "ffv1", "-level", "3"] + audio + [dst], dur, cb)


# --------------------------------------------------------------------------
# Métriques
# --------------------------------------------------------------------------
def _psnr(mse, peak):
    if mse <= 0:
        return float("inf")
    return 10.0 * np.log10(peak * peak / mse)


def _decode_pcm(path, sr=44100, fmt=None):
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "error"]
    if fmt:
        cmd += ["-f", fmt]
    cmd += ["-i", path, "-vn", "-ac", "2", "-ar", str(sr), "-f", "f32le", "-"]
    p = subprocess.run(cmd, capture_output=True, **_popen_kwargs())
    if p.returncode:
        raise EngineError("Décodage PCM impossible.")
    a = np.frombuffer(p.stdout, dtype="<f4")
    return a[: len(a) // 2 * 2].reshape(-1, 2).astype(np.float64)


def _align(x, y, max_lag=8192, n=441000):
    """Compense le retard d'encodeur par corrélation croisée (FFT)."""
    a = x[:n].mean(axis=1)
    b = y[: n + max_lag].mean(axis=1)
    if len(a) < 64 or len(b) < 64 or not a.any() or not b.any():
        return x, y
    L = 1 << int(np.ceil(np.log2(len(a) + len(b))))
    cc = np.fft.irfft(np.fft.rfft(b, L) * np.conj(np.fft.rfft(a, L)), L)
    lags = np.concatenate([np.arange(0, max_lag + 1), np.arange(-max_lag, 0)])
    idx = np.concatenate([np.arange(0, max_lag + 1), np.arange(L - max_lag, L)])
    lag = int(lags[np.argmax(cc[idx])])
    if lag > 0:
        y = y[lag:]
    elif lag < 0:
        x = x[-lag:]
    m = min(len(x), len(y))
    return x[:m], y[:m]


def audio_metrics(orig, restored):
    x = _decode_pcm(orig)
    y = _decode_pcm(restored)
    x, y = _align(x, y)
    m = min(len(x), len(y))
    if m == 0:
        raise EngineError("Audio vide.")
    d = (x[:m] - y[:m]) * 32768.0
    mse = float(np.mean(d ** 2))
    mae = float(np.mean(np.abs(d)))
    return {"MSE": mse, "MAE": mae, "PSNR": float(_psnr(mse, 32767.0))}


def _box(x, w):
    c = np.cumsum(np.cumsum(x, axis=0), axis=1)
    c = np.pad(c, ((1, 0), (1, 0)))
    return (c[w:, w:] - c[:-w, w:] - c[w:, :-w] + c[:-w, :-w]) / (w * w)


def ssim_gray(a, b, w=7):
    a = a.astype(np.float64)
    b = b.astype(np.float64)
    w = max(2, min(w, a.shape[0], a.shape[1]))
    c1, c2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
    ma, mb = _box(a, w), _box(b, w)
    saa = _box(a * a, w) - ma * ma
    sbb = _box(b * b, w) - mb * mb
    sab = _box(a * b, w) - ma * mb
    s = ((2 * ma * mb + c1) * (2 * sab + c2)) / ((ma * ma + mb * mb + c1) * (saa + sbb + c2))
    return float(np.mean(s))


def image_metrics(orig, restored):
    a = np.asarray(_load_rgb(orig), dtype=np.float64)
    b = np.asarray(_load_rgb(restored), dtype=np.float64)
    if a.shape != b.shape:
        b = np.asarray(Image.fromarray(b.astype(np.uint8)).resize((a.shape[1], a.shape[0])),
                       dtype=np.float64)
    d = a - b
    mse = float(np.mean(d ** 2))
    mae = float(np.mean(np.abs(d)))
    ga = a @ np.array([0.299, 0.587, 0.114])
    gb = b @ np.array([0.299, 0.587, 0.114])
    return {"SSIM": ssim_gray(ga, gb), "MSE": mse, "MAE": mae,
            "PSNR": float(_psnr(mse, 255.0))}


def video_metrics(orig, restored, workdir, cb=None):
    need_ffmpeg()
    dur = probe(orig)["duration"] or None
    log = "psnr_stats.log"
    graph = (f"[0:v]{VF_EVEN},setpts=PTS-STARTPTS,split[a1][a2];"
             f"[1:v]format=yuv420p,setpts=PTS-STARTPTS,split[b1][b2];"
             f"[a1][b1]ssim[o1];[a2][b2]psnr=stats_file={log}[o2]")
    cmd = [FFMPEG, "-hide_banner", "-loglevel", "info", "-nostats", "-progress", "pipe:2",
           "-i", orig, "-i", restored, "-filter_complex", graph,
           "-map", "[o1]", "-f", "null", "-", "-map", "[o2]", "-f", "null", "-"]
    p = subprocess.Popen(cmd, stderr=subprocess.PIPE, text=True, errors="replace",
                         cwd=workdir, **_popen_kwargs())
    text = []
    for line in p.stderr:
        text.append(line)
        if cb and dur and line.startswith("out_time_us="):
            try:
                cb(min(1.0, int(line.split("=")[1]) / 1e6 / dur))
            except ValueError:
                pass
    p.wait()
    s = "".join(text)
    if p.returncode:
        raise EngineError("Calcul SSIM/PSNR vidéo impossible :\n" + s[-500:])
    ss = re.findall(r"SSIM.*?All:([0-9.]+)", s)
    mses = []
    try:
        with open(os.path.join(workdir, log)) as f:
            for ln in f:
                m = re.search(r"mse_avg:([0-9.eE+-]+|inf)", ln)
                if m and m[1] != "inf":
                    mses.append(float(m[1]))
    except OSError:
        pass
    mse = float(np.mean(mses)) if mses else 0.0
    return {"SSIM": float(ss[-1]) if ss else float("nan"), "MSE": mse,
            "PSNR": float(_psnr(mse, 255.0))}


# --------------------------------------------------------------------------
# Session : orchestration compression / décompression
# --------------------------------------------------------------------------
def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(CHUNK), b""):
            h.update(b)
    return h.hexdigest()


def restored_extension(tech, category, orig_ext):
    if tech in ("zstd", "zlib", "lzip"):
        return orig_ext
    return {"avif": ".png", "djvu": ".png", "wma": ".wav", "dts": ".wav",
            "eac3": ".wav", "vp8": ".mkv"}[tech]


class Session:
    def __init__(self):
        self.workdir = tempfile.mkdtemp(prefix="compresslab_")
        self.src = None
        self.category = None
        self.tech = None
        self.comp_path = None
        self.restored_path = None
        self.orig_name = None
        self.orig_size = 0
        self.orig_sha = None
        self.orig_ext = ""
        self.t_comp = None
        self.t_decomp = None
        self.quality = None
        self.metrics = None
        self.identical = None
        self.lock = threading.Lock()

    # -- fichier source ---------------------------------------------------
    def load(self, path):
        self.src = path
        self.orig_name = os.path.basename(path)
        self.orig_ext = os.path.splitext(path)[1]
        self.orig_size = os.path.getsize(path)
        self.category = detect_category(path)
        self.orig_sha = None
        self.reset_results()

    def reset_results(self):
        self.comp_path = self.restored_path = None
        self.t_comp = self.t_decomp = self.metrics = self.identical = None

    # -- compression ------------------------------------------------------
    def compress(self, tech_key, cb, quality=None):
        t = TECH_BY_KEY[tech_key]
        if self.src is None:
            raise EngineError("Choisissez d'abord un fichier.")
        if self.category not in t.accepts:
            raise EngineError(f"{t.label} n'accepte pas ce type de fichier ({self.category}).")
        self.reset_results()
        self.tech = tech_key
        self.quality = None if t.lossless else (DEFAULT_Q[tech_key] if quality is None else int(quality))
        dst = os.path.join(self.workdir, "compressed" + t.ext)
        t0 = time.perf_counter()
        if t.group == "generic":
            compress_generic(tech_key, self.src, dst, cb)
        elif t.group == "image":
            compress_image(tech_key, self.src, dst, cb, self.workdir, self.quality)
        elif t.group == "audio":
            compress_audio(tech_key, self.src, dst, cb, self.quality)
        else:
            compress_video(self.src, dst, cb, self.quality)
        self.t_comp = time.perf_counter() - t0
        self.comp_path = dst
        if self.orig_sha is None:
            self.orig_sha = sha256(self.src)
        return {"size": os.path.getsize(dst), "time": self.t_comp}

    # -- décompression ----------------------------------------------------
    def decompress(self, cb):
        if not self.comp_path:
            raise EngineError("Rien à décompresser : compressez d'abord (ou ouvrez un .bin).")
        t = TECH_BY_KEY[self.tech]
        ext = restored_extension(self.tech, self.category, self.orig_ext)
        dst = os.path.join(self.workdir, "restored" + ext)
        if os.path.exists(dst):
            os.remove(dst)
        cb(0.0)
        t0 = time.perf_counter()
        if t.group == "generic":
            decompress_generic(self.tech, self.comp_path, dst, lambda f: cb(f * 0.8))
        elif t.group == "image":
            decompress_image(self.tech, self.comp_path, dst, lambda f: cb(f * 0.8), self.workdir)
        elif t.group == "audio":
            decompress_audio(self.tech, self.comp_path, dst, lambda f: cb(f * 0.8))
        else:
            decompress_video(self.comp_path, dst, lambda f: cb(f * 0.8))
        self.t_decomp = time.perf_counter() - t0
        self.restored_path = dst
        self.metrics = None
        self.identical = None
        # -- qualité
        if t.lossless:
            self.identical = (sha256(dst) == self.orig_sha)
            if not self.identical:
                raise EngineError("Échec de l'intégrité : le fichier restauré diffère.")
            if self.category == "audio":
                self.metrics = {"MSE": 0.0, "MAE": 0.0, "PSNR": float("inf")}
            elif self.category in ("video", "image"):
                self.metrics = {"SSIM": 1.0, "MSE": 0.0, "PSNR": float("inf")}
            cb(1.0)
        elif self.src and os.path.exists(self.src) and sha256(self.src) == self.orig_sha:
            cb(0.85)
            if self.category == "audio":
                self.metrics = audio_metrics(self.src, dst)
            elif self.category == "image":
                self.metrics = image_metrics(self.src, dst)
            elif self.category == "video":
                self.metrics = video_metrics(self.src, dst, self.workdir,
                                             lambda f: cb(0.85 + 0.15 * f))
            cb(1.0)
        else:
            cb(1.0)
        return {"time": self.t_decomp, "metrics": self.metrics}

    # -- conteneur .bin ---------------------------------------------------
    def save_bin(self, out_path):
        if not self.comp_path:
            raise EngineError("Compressez d'abord un fichier.")
        header = {"tech": self.tech, "name": self.orig_name, "ext": self.orig_ext,
                  "size": self.orig_size, "category": self.category,
                  "sha256": self.orig_sha, "t_comp": self.t_comp, "quality": self.quality,
                  "payload_size": os.path.getsize(self.comp_path)}
        hb = json.dumps(header, ensure_ascii=False).encode("utf-8")
        with open(out_path, "wb") as o:
            o.write(MAGIC + struct.pack("<I", len(hb)) + hb)
            with open(self.comp_path, "rb") as f:
                shutil.copyfileobj(f, o, CHUNK)
        return os.path.getsize(out_path)

    def open_bin(self, path):
        with open(path, "rb") as f:
            if f.read(len(MAGIC)) != MAGIC:
                raise EngineError("Ce fichier n'est pas un .bin CompressLab.")
            (n,) = struct.unpack("<I", f.read(4))
            h = json.loads(f.read(n).decode("utf-8"))
            if h["tech"] not in TECH_BY_KEY:
                raise EngineError("Technique inconnue : " + str(h["tech"]))
            dst = os.path.join(self.workdir, "compressed" + TECH_BY_KEY[h["tech"]].ext)
            with open(dst, "wb") as o:
                shutil.copyfileobj(f, o, CHUNK)
        self.reset_results()
        self.src = None
        self.tech = h["tech"]
        self.category = h["category"]
        self.orig_name = h["name"]
        self.orig_ext = h["ext"]
        self.orig_size = h["size"]
        self.orig_sha = h["sha256"]
        self.comp_path = dst
        self.t_comp = h.get("t_comp")
        return h

    def cleanup(self):
        shutil.rmtree(self.workdir, ignore_errors=True)


# --------------------------------------------------------------------------
# Aperçus (pour l'interface)
# --------------------------------------------------------------------------
def thumbnail(path, category, max_side=900):
    """Retourne une image PIL (image ou première image de la vidéo) ou None."""
    try:
        if category == "image" or path.lower().endswith(".png"):
            im = _load_rgb(path)
        elif category == "video":
            need_ffmpeg()
            dur = probe(path)["duration"]
            ss = min(1.0, dur / 2) if dur else 0
            p = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-ss", f"{ss:.2f}",
                                "-i", path, "-frames:v", "1", "-f", "image2pipe",
                                "-c:v", "png", "-"], capture_output=True, **_popen_kwargs())
            import io
            im = Image.open(io.BytesIO(p.stdout)).convert("RGB")
        else:
            return None
        im.thumbnail((max_side, max_side))
        return im
    except Exception:
        return None


def waveform(path, bins=700):
    """Enveloppe (min, max) de l'audio pour l'affichage."""
    try:
        need_ffmpeg()
        p = subprocess.run([FFMPEG, "-hide_banner", "-loglevel", "error", "-i", path, "-vn",
                            "-ac", "1", "-ar", "8000", "-f", "f32le", "-"],
                           capture_output=True, **_popen_kwargs())
        a = np.frombuffer(p.stdout, dtype="<f4")
        if len(a) == 0:
            return None
        n = len(a) // bins
        if n == 0:
            return np.stack([a, a], axis=1)
        a = a[: n * bins].reshape(bins, n)
        return np.stack([a.min(axis=1), a.max(axis=1)], axis=1)
    except Exception:
        return None


def text_preview(path, limit=900):
    try:
        with open(path, "rb") as f:
            b = f.read(limit)
        try:
            s = b.decode("utf-8")
            if all(c.isprintable() or c in "\n\r\t" for c in s):
                return s
        except UnicodeDecodeError:
            pass
        lines = []
        for i in range(0, min(len(b), 384), 16):
            chunk = b[i:i + 16]
            hx = " ".join(f"{c:02x}" for c in chunk)
            asc = "".join(chr(c) if 32 <= c < 127 else "." for c in chunk)
            lines.append(f"{i:04x}  {hx:<47}  {asc}")
        return "\n".join(lines)
    except Exception:
        return ""


def make_sample(kind, outdir):
    """Crée un fichier d'exemple ('image', 'audio', 'video', 'texte') et retourne son chemin."""
    os.makedirs(outdir, exist_ok=True)
    if kind == "image":
        from PIL import ImageDraw
        w, h = 800, 500
        x = np.linspace(0, 1, w)[None, :]
        y = np.linspace(0, 1, h)[:, None]
        arr = np.stack([60 + 150 * x + 0 * y, 40 + 160 * y + 0 * x, 200 - 120 * x * y], -1)
        rng = np.random.default_rng(1)
        arr = np.clip(arr + rng.normal(0, 4, arr.shape), 0, 255).astype("uint8")
        im = Image.fromarray(arr)
        d = ImageDraw.Draw(im)
        for i, c in enumerate([(255, 214, 10), (244, 114, 182), (52, 211, 153), (255, 255, 255)]):
            d.ellipse([90 + i * 170, 130 + (i % 2) * 90, 230 + i * 170, 270 + (i % 2) * 90], fill=c)
        d.rectangle([40, 400, 760, 440], outline=(255, 255, 255), width=3)
        d.text((60, 410), "CompressLab - image d'exemple  ABCDEFGH 0123456789", fill=(255, 255, 255))
        p = os.path.join(outdir, "exemple_image.png")
        im.save(p)
    elif kind == "audio":
        import wave
        sr, dur = 44100, 6
        t = np.arange(sr * dur) / sr
        notes = [261.63, 329.63, 392.0, 523.25, 392.0, 329.63]
        sig = np.zeros_like(t)
        for i, f in enumerate(notes):
            m = (t >= i) & (t < i + 1)
            tt = t[m] - i
            env = np.exp(-2.5 * tt)
            sig[m] = env * (np.sin(2 * np.pi * f * tt) + 0.4 * np.sin(2 * np.pi * 2 * f * tt)
                            + 0.2 * np.sin(2 * np.pi * 3 * f * tt))
        sig += np.random.default_rng(2).normal(0, 0.01, sig.shape)
        sig = sig / np.abs(sig).max() * 0.8
        left = sig
        right = np.roll(sig, 200) * 0.9
        pcm = (np.stack([left, right], 1) * 32767).astype("<i2")
        p = os.path.join(outdir, "exemple_audio.wav")
        with wave.open(p, "wb") as wf:
            wf.setnchannels(2); wf.setsampwidth(2); wf.setframerate(sr)
            wf.writeframes(pcm.tobytes())
    elif kind == "video":
        need_ffmpeg()
        p = os.path.join(outdir, "exemple_video.mp4")
        run_ffmpeg(["-f", "lavfi", "-i", "testsrc2=size=640x360:rate=25:duration=4",
                    "-f", "lavfi", "-i", "sine=frequency=523:duration=4",
                    "-c:v", "mpeg4", "-q:v", "3", "-c:a", "aac", "-b:a", "128k",
                    "-shortest", p])
    else:
        p = os.path.join(outdir, "exemple_texte.txt")
        para = ("Le courage ne signifie pas ne jamais avoir peur. Il signifie choisir d'avancer "
                "malgré la peur, avec patience et détermination.\n")
        with open(p, "w", encoding="utf-8") as f:
            for i in range(1500):
                f.write(f"{i:04d} {para}")
    return p


def fmt_size(n):
    n = float(n)
    for u in ("o", "Ko", "Mo", "Go"):
        if n < 1024 or u == "Go":
            return f"{n:.0f} {u}" if u == "o" else f"{n:.2f} {u}"
        n /= 1024


def fmt_time(s):
    if s is None:
        return "—"
    return f"{s * 1000:.0f} ms" if s < 1 else f"{s:.2f} s"
