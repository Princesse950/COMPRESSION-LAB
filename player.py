# -*- coding: utf-8 -*-
"""
Lecteur audio / vidéo intégré, sans dépendance supplémentaire.
- Décodage via FFmpeg (tous les formats, y compris le résultat de la décompression).
- Son : winsound (Windows), afplay (macOS), paplay/aplay/ffplay (Linux).
- Vidéo : images décodées par FFmpeg, synchronisées sur l'horloge de lecture.
"""
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import wave

import numpy as np
from PIL import Image

import engine as E

SR = 44100
MAX_AUDIO_SEC = 1200          # 20 min de son maximum chargées en mémoire
AUDIO_LATENCY = 0.08          # compensation du retard du périphérique audio (s)
IS_WIN = sys.platform.startswith("win")


def decode_pcm(path, max_sec=MAX_AUDIO_SEC):
    """Retourne un tableau int16 (n, 2) à 44,1 kHz, ou None s'il n'y a pas d'audio."""
    E.need_ffmpeg()
    p = subprocess.run([E.FFMPEG, "-hide_banner", "-loglevel", "error", "-i", path, "-vn",
                        "-t", str(max_sec), "-ac", "2", "-ar", str(SR), "-f", "s16le", "-"],
                       capture_output=True, **E._popen_kwargs())
    if p.returncode or len(p.stdout) < 4:
        return None
    a = np.frombuffer(p.stdout, dtype="<i2")
    return a[: len(a) // 2 * 2].reshape(-1, 2)


class _Out:
    """Sortie sonore : lit un fichier WAV (de façon asynchrone) et peut être interrompue."""

    def __init__(self):
        self.proc = None
        self.cmd = None
        if IS_WIN:
            try:
                import winsound  # noqa
                self.kind = "win"
            except ImportError:
                self.kind = None
        elif sys.platform == "darwin":
            self.kind = "afplay" if shutil.which("afplay") else None
        else:
            self.kind = None
            for c in (["paplay"], ["aplay", "-q"],
                      ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet"]):
                if shutil.which(c[0]):
                    self.kind, self.cmd = "proc", c
                    break
        self.available = self.kind is not None

    def start(self, wav_path):
        self.stop()
        if self.kind == "win":
            import winsound
            winsound.PlaySound(wav_path, winsound.SND_FILENAME | winsound.SND_ASYNC)
        elif self.kind == "afplay":
            self.proc = subprocess.Popen(["afplay", wav_path], stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL)
        elif self.kind == "proc":
            self.proc = subprocess.Popen(self.cmd + [wav_path], stdout=subprocess.DEVNULL,
                                         stderr=subprocess.DEVNULL)

    def stop(self):
        if self.kind == "win":
            try:
                import winsound
                winsound.PlaySound(None, winsound.SND_PURGE)
            except Exception:
                pass
        if self.proc:
            try:
                self.proc.terminate()
            except Exception:
                pass
            self.proc = None


class MediaPlayer:
    """Lecture d'un fichier audio ou vidéo. Créer l'objet dans un thread (le décodage peut durer)."""

    def __init__(self, path, want_video=False, box=(640, 360), fps_max=30):
        E.need_ffmpeg()
        self.path = path
        info = E.probe(path)
        self.tmp = tempfile.mkdtemp(prefix="clplay_")
        self.pcm = decode_pcm(path)
        self.has_audio = self.pcm is not None
        self.out = _Out()
        self.duration = info["duration"] or (len(self.pcm) / SR if self.has_audio else 0.0)
        if self.has_audio:
            self.duration = min(self.duration, len(self.pcm) / SR) if self.duration else len(self.pcm) / SR
        self.has_video = bool(want_video and info["video"] and info["w"] and info["h"])
        self.audio_hint = None
        if self.has_audio and not self.out.available:
            self.audio_hint = "Aucun lecteur audio système détecté."
        # horloge
        self._playing = False
        self._base = 0.0
        self._t0 = 0.0
        self._n = 0
        self._lock = threading.Lock()
        # vidéo
        self.W = self.H = 0
        self.fps = 0.0
        self._q = None
        self._held = None
        self._gen = 0
        self._stop_reader = threading.Event()
        self._proc = None
        if self.has_video:
            bw, bh = max(64, box[0]), max(64, box[1])
            sc = min(bw / info["w"], bh / info["h"])
            self.W = max(2, int(info["w"] * sc) // 2 * 2)
            self.H = max(2, int(info["h"] * sc) // 2 * 2)
            self.fps = max(1.0, min(float(info["fps"] or 25.0), float(fps_max)))
            self._start_reader(0.0)

    # ------------------------------------------------------------ horloge
    def position(self):
        with self._lock:
            if self._playing:
                p = self._base + (time.perf_counter() - self._t0)
            else:
                p = self._base
        return max(0.0, min(p, self.duration))

    @property
    def is_playing(self):
        return self._playing

    @property
    def finished(self):
        return self._playing and self.duration > 0 and self.position() >= self.duration - 0.02

    # ------------------------------------------------------------ audio
    def _start_audio(self, pos):
        if not (self.has_audio and self.out.available):
            return
        i = int(pos * SR)
        if i >= len(self.pcm) - 100:
            return
        self._n += 1
        wp = os.path.join(self.tmp, f"s{self._n % 4}.wav")
        with wave.open(wp, "wb") as wf:
            wf.setnchannels(2)
            wf.setsampwidth(2)
            wf.setframerate(SR)
            wf.writeframes(self.pcm[i:].tobytes())
        self.out.start(wp)

    # ------------------------------------------------------------ commandes
    def play(self):
        if self._playing:
            return
        if self.position() >= self.duration - 0.05:
            self._seek_internal(0.0)
        pos = self.position()
        self._start_audio(pos)
        with self._lock:
            self._base = pos
            self._t0 = time.perf_counter()
            self._playing = True

    def pause(self):
        if not self._playing:
            return
        pos = self.position()
        self.out.stop()
        with self._lock:
            self._base = pos
            self._playing = False

    def toggle(self):
        self.pause() if self._playing else self.play()

    def stop_at_end(self):
        self.out.stop()
        with self._lock:
            self._playing = False
            self._base = 0.0
        if self.has_video:
            self._start_reader(0.0)

    def _seek_internal(self, t):
        with self._lock:
            self._base = max(0.0, min(t, self.duration))
            self._t0 = time.perf_counter()
        if self.has_video:
            self._start_reader(self._base)

    def seek(self, t):
        t = max(0.0, min(t, max(0.0, self.duration - 0.05)))
        was = self._playing
        if was:
            self.out.stop()
        self._seek_internal(t)
        if was:
            self._start_audio(t)
            with self._lock:
                self._t0 = time.perf_counter()
                self._playing = True

    # ------------------------------------------------------------ vidéo
    def _start_reader(self, start):
        self._kill_reader()
        self._gen += 1
        gen = self._gen
        self._q = queue.Queue(maxsize=10)
        self._held = None
        self._stop_reader = threading.Event()
        stop, q = self._stop_reader, self._q
        cmd = [E.FFMPEG, "-hide_banner", "-loglevel", "error", "-ss", f"{start:.3f}", "-i", self.path,
               "-an", "-vf", f"fps={self.fps},scale={self.W}:{self.H}", "-f", "rawvideo",
               "-pix_fmt", "rgb24", "-"]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                bufsize=self.W * self.H * 3 * 2, **E._popen_kwargs())
        self._proc = proc
        size = self.W * self.H * 3

        def run():
            i = 0
            while not stop.is_set():
                buf = proc.stdout.read(size)
                if len(buf) < size:
                    break
                item = (start + i / self.fps, buf)
                i += 1
                while not stop.is_set():
                    try:
                        q.put(item, timeout=0.1)
                        break
                    except queue.Full:
                        continue
            try:
                proc.stdout.close()
            except Exception:
                pass
        threading.Thread(target=run, daemon=True).start()

    def _kill_reader(self):
        self._stop_reader.set()
        if self._proc:
            try:
                self._proc.kill()
            except Exception:
                pass
            self._proc = None

    def frame_at(self, t=None):
        """Retourne l'image PIL à afficher pour l'instant t, ou None si rien de nouveau."""
        if not self.has_video or self._q is None:
            return None
        if t is None:
            t = self.position()
        t -= AUDIO_LATENCY if (self._playing and self.has_audio) else 0.0
        cur = None
        while True:
            if self._held is None:
                try:
                    self._held = self._q.get_nowait()
                except queue.Empty:
                    break
            if self._held[0] <= t + 1e-3:
                cur = self._held
                self._held = None
            else:
                break
        if cur is None:
            return None
        return Image.frombuffer("RGB", (self.W, self.H), cur[1], "raw", "RGB", 0, 1)

    def close(self):
        try:
            self.out.stop()
        except Exception:
            pass
        self._playing = False
        self._kill_reader()
        shutil.rmtree(self.tmp, ignore_errors=True)
