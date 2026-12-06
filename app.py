# -*- coding: utf-8 -*-
"""CompressLab - interface graphique (Tkinter). Lancer : python app.py"""
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, messagebox

from PIL import Image, ImageDraw, ImageTk

if sys.platform.startswith("win"):
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

import engine as E
import player as P

# ------------------------------------------------------------------ palette
BG = "#0B0E17"
PANEL = "#131827"
CARD = "#1A2033"
CARD_HI = "#232B45"
LINE = "#2A3352"
TXT = "#E8ECF7"
MUTED = "#8B95B5"
DIM = "#4C5575"
GROUP_COL = {"generic": "#38BDF8", "image": "#F472B6", "audio": "#FBBF24", "video": "#A78BFA"}
GROUP_NAME = {"generic": "SANS PERTE · TOUS FICHIERS", "image": "IMAGE · DOCUMENT",
              "audio": "AUDIO", "video": "VIDÉO"}
OK = "#34D399"
ERR = "#F87171"
G1, G2 = (56, 189, 248), (167, 139, 250)   # dégradé de la barre de progression


def pick_font():
    fams = set(tkfont.families())
    for f in ("Segoe UI", "SF Pro Display", "Helvetica Neue", "Inter", "Ubuntu", "DejaVu Sans"):
        if f in fams:
            return f
    return "TkDefaultFont"


def rounded(c, x1, y1, x2, y2, r, **kw):
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2,
           x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return c.create_polygon(pts, smooth=True, **kw)


def open_external(path):
    try:
        if sys.platform.startswith("win"):
            os.startfile(path)
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
    except Exception as e:
        messagebox.showerror("Ouverture impossible", str(e))


# ------------------------------------------------------------------ widgets
class PillButton(tk.Canvas):
    def __init__(self, master, text, command, color="#38BDF8", fg="#07101D", w=170, h=44,
                 font=None, outline=False):
        super().__init__(master, width=w, height=h, bg=master["bg"], highlightthickness=0, bd=0)
        self.text, self.command, self.color, self.fg = text, command, color, fg
        self.w, self.h, self.font, self.outline = w, h, font, outline
        self.enabled, self.hover = True, False
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<Button-1>", self._click)
        self.draw()

    def _set_hover(self, v):
        self.hover = v
        self.draw()

    def _click(self, _):
        if self.enabled and self.command:
            self.command()

    def set_enabled(self, v):
        self.enabled = v
        self.config(cursor="hand2" if v else "arrow")
        self.draw()

    def draw(self):
        self.delete("all")
        r = self.h // 2
        if not self.enabled:
            rounded(self, 1, 1, self.w - 1, self.h - 1, r, fill=CARD, outline=LINE)
            self.create_text(self.w / 2, self.h / 2, text=self.text, fill=DIM, font=self.font)
        elif self.outline:
            rounded(self, 1, 1, self.w - 1, self.h - 1, r,
                    fill=CARD_HI if self.hover else CARD, outline=self.color, width=1.5)
            self.create_text(self.w / 2, self.h / 2, text=self.text, fill=self.color, font=self.font)
        else:
            col = self._lighten(self.color) if self.hover else self.color
            rounded(self, 1, 1, self.w - 1, self.h - 1, r, fill=col, outline="")
            self.create_text(self.w / 2, self.h / 2, text=self.text, fill=self.fg, font=self.font)

    @staticmethod
    def _lighten(hexcol, k=0.18):
        r, g, b = (int(hexcol[i:i + 2], 16) for i in (1, 3, 5))
        r, g, b = (int(c + (255 - c) * k) for c in (r, g, b))
        return f"#{r:02x}{g:02x}{b:02x}"


class TechCard(tk.Canvas):
    H = 46

    NEED = {"image": "image", "audio": "audio", "video": "vidéo"}

    def __init__(self, master, tech, on_select, fonts, on_blocked=None):
        super().__init__(master, height=self.H, bg=PANEL, highlightthickness=0, bd=0)
        self.tech, self.on_select, self.fonts = tech, on_select, fonts
        self.on_blocked = on_blocked
        self.warn = False
        self.selected = False
        self.enabled = True
        self.hover = False
        self.bind("<Configure>", lambda e: self.draw())
        self.bind("<Enter>", lambda e: self._hv(True))
        self.bind("<Leave>", lambda e: self._hv(False))
        self.bind("<Button-1>", self._click)

    def _click(self, _):
        if self.enabled:
            self.on_select(self.tech.key)
        elif self.on_blocked:
            self.on_blocked(self.tech.key)

    def _hv(self, v):
        self.hover = v
        self.draw()

    def set_state(self, selected, enabled):
        self.selected, self.enabled = selected, enabled
        self.config(cursor="hand2")
        self.draw()

    def draw(self):
        self.delete("all")
        w = self.winfo_width()
        if w < 10:
            return
        col = GROUP_COL[self.tech.group]
        if self.selected:
            rounded(self, 1, 1, w - 1, self.H - 1, 14, fill=CARD_HI, outline=col, width=2)
        else:
            rounded(self, 1, 1, w - 1, self.H - 1, 14, fill=CARD_HI if self.hover and self.enabled else CARD,
                    outline=LINE)
        a = col if self.enabled else DIM
        self.create_oval(16, self.H / 2 - 6, 28, self.H / 2 + 6, fill=a if self.selected else "",
                         outline=a, width=2)
        self.create_text(42, 15, text=self.tech.label, anchor="w", fill=TXT if self.enabled else DIM,
                         font=self.fonts["bold"])
        self.create_text(42, 32, text=self.tech.subtitle, anchor="w", fill=MUTED if self.enabled else DIM,
                         font=self.fonts["small"])
        if self.warn:
            self.create_text(w - 14, 15, text="⚠ à installer", anchor="e", fill="#FBBF24", font=self.fonts["tiny"])
        elif not self.enabled:
            need = "/".join(self.NEED.get(a, a) for a in self.tech.accepts)
            self.create_text(w - 14, 15, text=f"→ {need}", anchor="e", fill=a, font=self.fonts["tiny"])


class StatCard(tk.Canvas):
    def __init__(self, master, title, accent, fonts):
        super().__init__(master, height=88, bg=BG, highlightthickness=0, bd=0)
        self.title, self.accent, self.fonts = title, accent, fonts
        self.value, self.sub = "—", ""
        self.bind("<Configure>", lambda e: self.draw())

    def set(self, value, sub="", title=None):
        self.value, self.sub = value, sub
        if title:
            self.title = title
        self.draw()

    def draw(self):
        self.delete("all")
        w = self.winfo_width()
        if w < 10:
            return
        rounded(self, 1, 1, w - 1, 87, 16, fill=CARD, outline=LINE)
        self.create_rectangle(14, 14, 17, 28, fill=self.accent, outline="")
        self.create_text(24, 21, text=self.title.upper(), anchor="w", fill=MUTED, font=self.fonts["tiny"])
        self.create_text(16, 47, text=self.value, anchor="w", fill=TXT, font=self.fonts["stat"])
        if self.sub:
            self.create_text(16, 72, text=self.sub, anchor="w", fill=self.accent, font=self.fonts["small"])


class QualitySlider(tk.Canvas):
    """Curseur de qualité 0-100 (techniques avec perte)."""

    def __init__(self, master, fonts, on_change=None):
        super().__init__(master, height=96, bg=PANEL, highlightthickness=0, bd=0)
        self.fonts, self.on_change = fonts, on_change
        self.tech, self.value, self.enabled = None, 50, False
        self.bind("<Configure>", lambda e: self.draw())
        self.bind("<Button-1>", self._pos)
        self.bind("<B1-Motion>", self._pos)

    def set_tech(self, key):
        t = E.TECH_BY_KEY[key]
        self.tech = key
        self.enabled = not t.lossless
        if self.enabled:
            self.value = E.DEFAULT_Q[key]
        self.config(cursor="hand2" if self.enabled else "arrow")
        self.draw()

    def set_value(self, v):
        if v is not None and self.enabled:
            self.value = int(v)
            self.draw()

    def _pos(self, e):
        if not self.enabled:
            return
        w = self.winfo_width()
        self.value = int(round(max(0, min(1, (e.x - 16) / max(1, w - 32))) * 100))
        self.draw()
        if self.on_change:
            self.on_change(self.value)

    def draw(self):
        self.delete("all")
        w = self.winfo_width()
        if w < 60 or self.tech is None:
            return
        self.create_text(4, 12, text="QUALITÉ DE COMPRESSION", anchor="w", fill=MUTED, font=self.fonts["tiny"])
        y = 52
        if not self.enabled:
            self.create_line(16, y, w - 16, y, fill=LINE, width=6, capstyle="round")
            self.create_text(4, 78, text="Sans perte : aucun réglage (qualité 100 %)", anchor="w",
                             fill=DIM, font=self.fonts["small"])
            return
        col = GROUP_COL[E.TECH_BY_KEY[self.tech].group]
        x = 16 + (w - 32) * self.value / 100
        self.create_text(4, 30, text=E.quality_label(self.tech, self.value), anchor="w", fill=TXT,
                         font=self.fonts["bold"])
        self.create_line(16, y, w - 16, y, fill=LINE, width=6, capstyle="round")
        self.create_line(16, y, x, y, fill=col, width=6, capstyle="round")
        self.create_oval(x - 9, y - 9, x + 9, y + 9, fill="#FFFFFF", outline=col, width=3)
        self.create_text(4, 80, text="◀ fichier plus petit", anchor="w", fill=DIM, font=self.fonts["tiny"])
        self.create_text(w - 4, 80, text="meilleure qualité ▶", anchor="e", fill=DIM, font=self.fonts["tiny"])


class ProgressBar(tk.Canvas):
    def __init__(self, master, fonts):
        super().__init__(master, height=26, bg=BG, highlightthickness=0, bd=0)
        self.fonts, self.frac, self.label = fonts, 0.0, "Prêt"
        self.bind("<Configure>", lambda e: self.draw())

    def set(self, frac, label=None):
        self.frac = max(0.0, min(1.0, frac))
        if label is not None:
            self.label = label
        self.draw()

    def draw(self):
        self.delete("all")
        w = self.winfo_width()
        if w < 10:
            return
        rounded(self, 1, 3, w - 1, 23, 10, fill=CARD, outline=LINE)
        fw = int((w - 6) * self.frac)
        if fw > 6:
            steps = max(1, fw // 4)
            for i in range(steps):
                t = i / max(1, steps - 1)
                c = tuple(int(G1[k] + (G2[k] - G1[k]) * t) for k in range(3))
                x1 = 3 + i * fw / steps
                self.create_rectangle(x1, 6, x1 + fw / steps + 1, 20, fill="#%02x%02x%02x" % c, outline="")
        self.create_text(w / 2, 13, text=f"{self.label}   {int(self.frac * 100)} %", fill=TXT,
                         font=self.fonts["small"])


def mmss(t):
    t = int(max(0, t))
    return f"{t // 60:02d}:{t % 60:02d}"


class PreviewPanel(tk.Frame):
    """Aperçu + lecteur intégré (audio / vidéo)."""

    def __init__(self, master, title, accent, fonts, on_play=None):
        super().__init__(master, bg=BG)
        self.fonts, self.accent, self.photo = fonts, accent, None
        self.on_play = on_play
        self.path = None
        self.player = None
        self._loading = False
        self._pending = None
        self._ckey = None
        self.img_item = None
        self.cur_image = None
        self.dragging = False
        head = tk.Frame(self, bg=BG)
        head.pack(fill="x", pady=(0, 6))
        tk.Label(head, text="●", fg=accent, bg=BG, font=fonts["small"]).pack(side="left")
        tk.Label(head, text=" " + title, fg=TXT, bg=BG, font=fonts["bold"]).pack(side="left")
        self.cap = tk.Label(head, text="", fg=MUTED, bg=BG, font=fonts["small"])
        self.cap.pack(side="right")
        self.cv = tk.Canvas(self, bg=PANEL, highlightthickness=0, bd=0)
        self.cv.pack(fill="both", expand=True)
        self.ctrl = tk.Canvas(self, height=46, bg=BG, highlightthickness=0, bd=0)
        self.cv.bind("<Configure>", lambda e: self.redraw())
        self.ctrl.bind("<Configure>", lambda e: self._draw_ctrl(force=True))
        self.ctrl.bind("<Button-1>", self._ctrl_click)
        self.ctrl.bind("<B1-Motion>", self._ctrl_drag)
        self.ctrl.bind("<ButtonRelease-1>", self._ctrl_release)
        self.mode, self.data = "empty", "Aucun fichier"
        self.after(40, self._tick)

    # ---------------------------------------------------------------- contenu
    def show(self, mode, data, caption="", path=None):
        if path != self.path or mode != self.mode:
            self.stop_player()
        self.mode, self.data, self.path = mode, data, path
        self.cur_image = data if mode in ("image", "video") else None
        self.cap.config(text=caption)
        if mode in ("wave", "video") and path:
            self.ctrl.pack(side="bottom", fill="x", pady=(8, 0), before=self.cv)
        else:
            self.ctrl.pack_forget()
        self.redraw()
        self._draw_ctrl(force=True)

    def _fit(self, im):
        w, h = self.cv.winfo_width(), self.cv.winfo_height()
        if im.size == (min(im.size[0], w - 28), min(im.size[1], h - 28)):
            return im
        im = im.copy()
        im.thumbnail((max(10, w - 28), max(10, h - 28)))
        return im

    def redraw(self):
        c = self.cv
        c.delete("all")
        self.img_item = None
        w, h = c.winfo_width(), c.winfo_height()
        if w < 20:
            return
        rounded(c, 1, 1, w - 1, h - 1, 18, fill=PANEL, outline=LINE)
        if self.mode in ("image", "video") and self.cur_image is not None:
            self._set_frame(self.cur_image)
        elif self.mode == "wave":
            mid = h / 2
            c.create_line(16, mid, w - 16, mid, fill=LINE)
            n = len(self.data)
            peak = max(1e-6, float(abs(self.data).max()))
            for i, (lo, hi) in enumerate(self.data):
                x = 16 + i * (w - 32) / n
                c.create_line(x, mid - hi / peak * (h / 2 - 24), x, mid - lo / peak * (h / 2 - 24),
                              fill=self.accent, width=max(1, (w - 32) / n - 0.5))
            c.create_line(16, 10, 16, h - 10, fill="#FFFFFF", width=2, tags="ph")
        elif self.mode == "text":
            c.create_text(18, 18, text=self.data, anchor="nw", fill=MUTED, width=w - 36,
                          font=self.fonts["mono"])
        else:
            c.create_text(w / 2, h / 2, text=self.data, fill=DIM, font=self.fonts["bold"], justify="center")

    def _set_frame(self, im):
        im = self._fit(im)
        self.photo = ImageTk.PhotoImage(im)
        w, h = self.cv.winfo_width(), self.cv.winfo_height()
        if self.img_item is None:
            self.img_item = self.cv.create_image(w / 2, h / 2, image=self.photo)
        else:
            self.cv.itemconfig(self.img_item, image=self.photo)

    # ---------------------------------------------------------------- lecteur
    def stop_player(self):
        if self.player:
            try:
                self.player.close()
            except Exception:
                pass
        self.player = None
        self._loading = False
        self._pending = None

    def pause(self):
        if self.player and self.player.is_playing:
            self.player.pause()

    def toggle(self):
        if self.player is None:
            if self._loading or not self.path:
                return
            self._loading = True
            path, want_video = self.path, self.mode == "video"
            box = (self.cv.winfo_width() - 28, self.cv.winfo_height() - 28)

            def work():
                try:
                    self._pending = (P.MediaPlayer(path, want_video=want_video, box=box), None)
                except Exception as e:
                    self._pending = (None, e)
            threading.Thread(target=work, daemon=True).start()
            return
        self.player.toggle()
        if self.player.is_playing and self.on_play:
            self.on_play(self)

    def _tick(self):
        try:
            if self._pending:
                pl, err = self._pending
                self._pending = None
                self._loading = False
                if err:
                    messagebox.showerror("Lecture impossible", str(err))
                else:
                    self.player = pl
                    if pl.audio_hint:
                        self.cap.config(text=pl.audio_hint)
                    pl.play()
                    if self.on_play:
                        self.on_play(self)
            pl = self.player
            if pl:
                pos = pl.position()
                if self.mode == "video":
                    fr = pl.frame_at(pos)
                    if fr is not None:
                        self.cur_image = fr
                        self._set_frame(fr)
                elif self.mode == "wave" and pl.duration > 0:
                    w = self.cv.winfo_width()
                    x = 16 + pos / pl.duration * (w - 32)
                    h = self.cv.winfo_height()
                    self.cv.coords("ph", x, 10, x, h - 10)
                if pl.finished:
                    pl.stop_at_end()
            self._draw_ctrl()
        except Exception:
            pass
        self.after(33, self._tick)

    # ---------------------------------------------------------------- barre de contrôle
    def _bar_geom(self):
        w = self.ctrl.winfo_width()
        return 62, max(80, w - 104)

    def _draw_ctrl(self, force=False):
        if self.mode not in ("wave", "video") or not self.path:
            return
        pl = self.player
        pos = pl.position() if pl else 0.0
        dur = pl.duration if pl else 0.0
        key = (round(pos, 1), bool(pl and pl.is_playing), self._loading, self.ctrl.winfo_width(), dur)
        if not force and key == self._ckey:
            return
        self._ckey = key
        c = self.ctrl
        c.delete("all")
        w = c.winfo_width()
        if w < 50:
            return
        x0, x1 = self._bar_geom()
        cy = 23
        playing = bool(pl and pl.is_playing)
        c.create_oval(8, cy - 18, 44, cy + 18, fill=self.accent, outline="")
        if self._loading:
            c.create_text(26, cy, text="…", fill="#07101D", font=self.fonts["btn"])
        elif playing:
            c.create_rectangle(19, cy - 8, 24, cy + 8, fill="#07101D", outline="")
            c.create_rectangle(29, cy - 8, 34, cy + 8, fill="#07101D", outline="")
        else:
            c.create_polygon(21, cy - 9, 21, cy + 9, 36, cy, fill="#07101D", outline="")
        c.create_line(x0, cy, x1, cy, fill=LINE, width=5, capstyle="round")
        if dur > 0:
            fx = x0 + (x1 - x0) * min(1.0, pos / dur)
            c.create_line(x0, cy, fx, cy, fill=self.accent, width=5, capstyle="round")
            c.create_oval(fx - 7, cy - 7, fx + 7, cy + 7, fill="#FFFFFF", outline="")
        txt = f"{mmss(pos)} / {mmss(dur)}" if pl else ("Chargement…" if self._loading else "▶ écouter" if self.mode == "wave" else "▶ lire")
        c.create_text(w - 10, cy, text=txt, anchor="e", fill=MUTED, font=self.fonts["small"])

    def _seek_to(self, x):
        pl = self.player
        if not pl or pl.duration <= 0:
            return
        x0, x1 = self._bar_geom()
        pl.seek((x - x0) / (x1 - x0) * pl.duration)
        self._draw_ctrl(force=True)

    def _ctrl_click(self, e):
        if e.x < 54:
            self.toggle()
            self._draw_ctrl(force=True)
        elif self.player:
            self.dragging = True
            self._seek_to(e.x)

    def _ctrl_drag(self, e):
        if self.dragging:
            self._seek_to(e.x)

    def _ctrl_release(self, e):
        self.dragging = False


# ------------------------------------------------------------------ application
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("CompressLab — Laboratoire de compression")
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        w, h = min(1320, sw - 40), min(860, sh - 90)
        self.geometry(f"{w}x{h}+{max(0, (sw - w) // 2)}+{max(0, (sh - h) // 2 - 20)}")
        self.minsize(min(1000, w), min(600, h))
        self.configure(bg=BG)
        fam = pick_font()
        self.fonts = {
            "title": tkfont.Font(family=fam, size=22, weight="bold"),
            "bold": tkfont.Font(family=fam, size=11, weight="bold"),
            "small": tkfont.Font(family=fam, size=9),
            "tiny": tkfont.Font(family=fam, size=8, weight="bold"),
            "stat": tkfont.Font(family=fam, size=17, weight="bold"),
            "btn": tkfont.Font(family=fam, size=11, weight="bold"),
            "mono": tkfont.Font(family="Courier New" if sys.platform.startswith("win") else "Courier", size=9),
        }
        self.session = E.Session()
        self.avail = E.availability()
        self.q = queue.Queue()
        self.busy = False
        self.selected = "zstd"
        self._q_tech = None
        self.cards = {}
        self._build()
        self._refresh_cards()
        self.after(60, self._poll)
        self.after(200, self._refresh_cards)
        self.protocol("WM_DELETE_WINDOW", self._close)
        if not E.FFMPEG:
            self.after(400, lambda: messagebox.showwarning(
                "FFmpeg manquant", "FFmpeg est requis pour WMA, DTS, E-AC-3 et VP8.\n"
                "Installez-le ou faites : pip install imageio-ffmpeg"))

    # ---------------------------------------------------------------- UI
    def _build(self):
        f = self.fonts
        # En-tête
        head = tk.Frame(self, bg=BG)
        head.pack(fill="x", padx=26, pady=(20, 10))
        logo = tk.Canvas(head, width=50, height=50, bg=BG, highlightthickness=0)
        logo.pack(side="left")
        rounded(logo, 2, 2, 48, 48, 14, fill="#38BDF8")
        logo.create_polygon(14, 16, 36, 16, 36, 22, 24, 22, 24, 28, 36, 28, 36, 34, 14, 34, fill="#0B0E17")
        t = tk.Frame(head, bg=BG)
        t.pack(side="left", padx=14)
        tk.Label(t, text="CompressLab", fg=TXT, bg=BG, font=f["title"]).pack(anchor="w")
        tk.Label(t, text="Comparez 9 techniques de compression · qualité, taille et vitesse",
                 fg=MUTED, bg=BG, font=f["small"]).pack(anchor="w")
        PillButton(head, "Ouvrir un .bin", self.on_open_bin, color="#A78BFA", w=150, h=42,
                   font=f["btn"], outline=True).pack(side="right", padx=(10, 0))
        PillButton(head, "＋  Choisir un fichier", self.on_choose, w=200, h=42,
                   font=f["btn"]).pack(side="right")
        self.samples_btn = PillButton(head, "Exemples  ▾", self.on_samples_menu, color="#34D399", w=130,
                                      h=42, font=f["btn"], outline=True)
        self.samples_btn.pack(side="right", padx=(0, 10))
        self.menu = tk.Menu(self, tearoff=0, bg=CARD, fg=TXT, activebackground=CARD_HI,
                            activeforeground=TXT, bd=0, font=f["small"])
        for label, kind in (("🖼  Image  (AVIF, DjVu)", "image"), ("🎵  Audio  (WMA, DTS, E-AC-3)", "audio"),
                            ("🎬  Vidéo  (VP8)", "video"), ("📄  Texte  (Zstandard, zlib, lzip)", "texte")):
            self.menu.add_command(label=label, command=lambda k=kind: self.on_sample(k))
        self.file_lbl = tk.Label(head, text="Aucun fichier sélectionné", fg=MUTED, bg=BG, font=f["small"])
        self.file_lbl.pack(side="right", padx=18)

        body = tk.Frame(self, bg=BG)  # packé après la barre d'actions

        # Colonne gauche : techniques (défilante)
        left = tk.Frame(body, bg=PANEL, width=300)
        left.pack(side="left", fill="y", padx=(0, 18))
        left.pack_propagate(False)
        tk.Label(left, text="TECHNIQUES", fg=MUTED, bg=PANEL, font=f["tiny"]).pack(anchor="w", padx=18, pady=(12, 2))
        self.qslider = QualitySlider(left, f)
        self.qslider.pack(side="bottom", fill="x", padx=14, pady=(4, 10))
        sc = tk.Canvas(left, bg=PANEL, highlightthickness=0, bd=0)
        sc.pack(fill="both", expand=True)
        inner = tk.Frame(sc, bg=PANEL)
        win = sc.create_window((0, 0), window=inner, anchor="nw")
        inner.bind("<Configure>", lambda e: sc.configure(scrollregion=sc.bbox("all")))
        sc.bind("<Configure>", lambda e: sc.itemconfig(win, width=e.width))

        def _wheel(e):
            if inner.winfo_reqheight() <= sc.winfo_height():
                return
            step = -1 if (getattr(e, "delta", 0) > 0 or e.num == 4) else 1
            sc.yview_scroll(step * 2, "units")
        self.bind_all("<MouseWheel>", _wheel)
        self.bind_all("<Button-4>", _wheel)
        self.bind_all("<Button-5>", _wheel)
        last = None
        for t in E.TECHS:
            if t.group != last:
                last = t.group
                tk.Label(inner, text=GROUP_NAME[t.group], fg=GROUP_COL[t.group], bg=PANEL,
                         font=f["tiny"]).pack(anchor="w", padx=18, pady=(8, 2))
            c = TechCard(inner, t, self.select, f, self.on_blocked)
            c.warn = not self.avail[t.key][0]
            c.pack(fill="x", padx=14, pady=2)
            self.cards[t.key] = c

        # Colonne droite
        right = tk.Frame(body, bg=BG)
        right.pack(side="left", fill="both", expand=True)

        prev = tk.Frame(right, bg=BG)
        prev.pack(fill="both", expand=True)
        prev.columnconfigure((0, 1), weight=1, uniform="p")
        prev.rowconfigure(0, weight=1)
        self.p_orig = PreviewPanel(prev, "Fichier original", "#38BDF8", f, self._on_play)
        self.p_orig.grid(row=0, column=0, sticky="nsew", padx=(0, 9))
        self.p_rest = PreviewPanel(prev, "Résultat après décompression", "#34D399", f, self._on_play)
        self.p_rest.grid(row=0, column=1, sticky="nsew", padx=(9, 0))
        self.p_orig.show("empty", "Choisissez un fichier\n(audio, vidéo, image, texte…)")
        self.p_rest.show("empty", "Le résultat apparaîtra ici\naprès la décompression")

        # Statistiques
        stats = tk.Frame(right, bg=BG)
        stats.pack(fill="x", pady=(14, 0))
        for i in range(5):
            stats.columnconfigure(i, weight=1, uniform="s")
        self.s_orig = StatCard(stats, "Taille originale", "#38BDF8", f)
        self.s_comp = StatCard(stats, "Taille compressée", "#34D399", f)
        self.s_dec = StatCard(stats, "Taille après décompression", "#22D3EE", f)
        self.s_tc = StatCard(stats, "Temps compression", "#FBBF24", f)
        self.s_td = StatCard(stats, "Temps décompression", "#F472B6", f)
        for i, c in enumerate((self.s_orig, self.s_comp, self.s_dec, self.s_tc, self.s_td)):
            c.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 5, 0 if i == 4 else 5))
        q = tk.Frame(right, bg=BG)
        q.pack(fill="x", pady=(10, 0))
        for i in range(4):
            q.columnconfigure(i, weight=1, uniform="q")
        self.q_cards = {k: StatCard(q, k, "#A78BFA", f) for k in ("SSIM", "MSE", "MAE", "PSNR")}
        for i, k in enumerate(("SSIM", "MSE", "MAE", "PSNR")):
            self.q_cards[k].grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 6, 0 if i == 3 else 6))
        for c in (self.s_orig, self.s_comp, self.s_dec, self.s_tc, self.s_td):
            c.set("—")
        for k, c in self.q_cards.items():
            c.set("—")

        # Barre d'actions
        bar = tk.Frame(self, bg=BG)
        bar.pack(side="bottom", fill="x", padx=26, pady=(10, 16))
        body.pack(fill="both", expand=True, padx=26)
        self.progress = ProgressBar(bar, f)
        self.progress.pack(side="left", fill="x", expand=True, padx=(0, 18))
        self.btn_save = PillButton(bar, "Enregistrer .bin", self.on_save, color="#FBBF24", w=170, font=f["btn"], outline=True)
        self.btn_dec = PillButton(bar, "Décompresser", self.on_decompress, color="#34D399", w=170, font=f["btn"])
        self.btn_cmp = PillButton(bar, "Compresser", self.on_compress, color="#38BDF8", w=170, font=f["btn"])
        self.btn_save.pack(side="right", padx=(10, 0))
        self.btn_dec.pack(side="right", padx=(10, 0))
        self.btn_cmp.pack(side="right", padx=(10, 0))
        self._buttons()

    # ---------------------------------------------------------------- état
    def select(self, key):
        self.selected = key
        self._refresh_cards()
        ok, hint = self.avail[key]
        if not ok:
            messagebox.showwarning("Composant manquant", hint)

    def on_blocked(self, key):
        t = E.TECH_BY_KEY[key]
        need = " ou ".join(TechCard.NEED.get(a, a) for a in t.accepts)
        cat = self.session.category
        cur = f"Le fichier chargé est de type « {cat} »." if cat else "Aucun fichier n'est chargé."
        messagebox.showinfo(
            "Technique non applicable à ce fichier",
            f"{t.label} compresse uniquement les fichiers de type {need}.\n{cur}\n\n"
            f"Cliquez sur « Exemples » pour générer un fichier de test, ou choisissez un fichier {need}.")

    def on_samples_menu(self):
        if self.busy:
            return
        b = self.samples_btn
        self.menu.tk_popup(b.winfo_rootx(), b.winfo_rooty() + b.winfo_height() + 4)

    def on_sample(self, kind):
        if self.busy:
            return
        self.progress.set(0, "Création du fichier d'exemple…")

        def work():
            try:
                p = E.make_sample(kind, self.session.workdir)
                self.q.put(("load", p))
            except Exception as e:
                self.q.put(("done", lambda r: None, None, e))
        threading.Thread(target=work, daemon=True).start()

    def _refresh_cards(self):
        cat = self.session.category
        first_ok = None
        for t in E.TECHS:
            ok = cat is None or cat in t.accepts
            if ok and first_ok is None:
                first_ok = t.key
            self.cards[t.key].set_state(t.key == self.selected, ok)
        if cat and cat not in E.TECH_BY_KEY[self.selected].accepts and first_ok:
            self.selected = first_ok
            for t in E.TECHS:
                self.cards[t.key].set_state(t.key == self.selected, cat in t.accepts)
        self._set_quality_labels()
        if self._q_tech != self.selected:
            self._q_tech = self.selected
            self.qslider.set_tech(self.selected)

    def _set_quality_labels(self):
        cat = self.session.category
        show = {"audio": ("MSE", "MAE", "PSNR"), "video": ("SSIM", "MSE", "PSNR"),
                "image": ("SSIM", "MSE", "PSNR")}.get(cat, ("SSIM", "MSE", "MAE", "PSNR"))
        parent = self.q_cards["SSIM"].master
        for k in ("SSIM", "MSE", "MAE", "PSNR"):
            self.q_cards[k].grid_remove()
        for i, k in enumerate(show):
            self.q_cards[k].grid(row=0, column=i, sticky="ew",
                                 padx=(0 if i == 0 else 6, 0 if i == len(show) - 1 else 6))
        for i in range(4):
            parent.columnconfigure(i, weight=1 if i < len(show) else 0,
                                   uniform="q" if i < len(show) else "")

    def _buttons(self):
        s = self.session
        idle = not self.busy
        self.btn_cmp.set_enabled(idle and s.src is not None)
        self.btn_dec.set_enabled(idle and s.comp_path is not None)
        self.btn_save.set_enabled(idle and s.comp_path is not None)

    # ---------------------------------------------------------------- fichiers
    def on_choose(self):
        if self.busy:
            return
        p = filedialog.askopenfilename(title="Choisir le fichier à compresser")
        if p:
            self._load(p)

    def _load(self, path):
        s = self.session
        s.load(path)
        self.file_lbl.config(text=f"{s.orig_name}  ·  {s.category}  ·  {E.fmt_size(s.orig_size)}")
        self._refresh_cards()
        self._reset_stats()
        self.s_orig.set(E.fmt_size(s.orig_size))
        self._show_preview(self.p_orig, path, s.category, s.orig_name, "Fichier original")
        self.p_rest.show("empty", "Le résultat apparaîtra ici\naprès la décompression")
        self.progress.set(0, "Prêt")
        self._buttons()

    def _reset_stats(self):
        for c in (self.s_orig, self.s_comp, self.s_dec, self.s_tc, self.s_td):
            c.set("—")
        for c in self.q_cards.values():
            c.set("—")

    def _show_preview(self, panel, path, cat, caption, label):
        try:
            caption = f"{caption} · {E.fmt_size(os.path.getsize(path))}"
        except OSError:
            pass

        def work():
            if cat in ("image", "video"):
                im = E.thumbnail(path, cat)
                res = ("image" if cat == "image" else "video", im) if im else ("empty", "Aperçu indisponible")
            elif cat == "audio":
                w = E.waveform(path)
                res = ("wave", w) if w is not None else ("empty", "Aperçu indisponible")
            else:
                res = ("text", E.text_preview(path))
            self.q.put(("preview", panel, res, caption, path))
        panel.show("empty", "Chargement de l'aperçu…")
        threading.Thread(target=work, daemon=True).start()

    # ---------------------------------------------------------------- actions
    def _run(self, fn, label, done):
        if self.busy:
            return
        self.busy = True
        self._buttons()
        self.progress.set(0, label)

        def cb(f):
            self.q.put(("progress", f, label))

        def work():
            try:
                self.q.put(("done", done, fn(cb), None))
            except Exception as e:
                self.q.put(("done", done, None, e))
        threading.Thread(target=work, daemon=True).start()

    def on_compress(self):
        key = self.selected
        t = E.TECH_BY_KEY[key]
        self.p_rest.show("empty", "Le résultat apparaîtra ici\naprès la décompression")
        for c in (self.s_comp, self.s_dec, self.s_tc, self.s_td):
            c.set("—")
        for c in self.q_cards.values():
            c.set("—")
        qual = None if t.lossless else self.qslider.value
        self._run(lambda cb: self.session.compress(key, cb, qual), f"Compression {t.label}…", self._after_compress)

    def _after_compress(self, r):
        s = self.session
        ratio = s.orig_size / max(1, r["size"])
        gain = (1 - r["size"] / max(1, s.orig_size)) * 100
        delta = f"−{gain:.1f} %" if gain >= 0 else f"+{-gain:.1f} %"
        self.s_comp.set(E.fmt_size(r["size"]), f"×{ratio:.2f}  ·  {delta}")
        self.s_tc.set(E.fmt_time(r["time"]))
        extra = f" · {E.quality_label(s.tech, s.quality)}" if s.quality is not None else ""
        self.progress.set(1, "Compression terminée ✓" + extra)

    def on_decompress(self):
        s = self.session
        t = E.TECH_BY_KEY[s.tech]
        self._run(s.decompress, f"Décompression {t.label}…", self._after_decompress)

    def _after_decompress(self, r):
        s = self.session
        self.s_td.set(E.fmt_time(r["time"]))
        rs = os.path.getsize(s.restored_path)
        ext = os.path.splitext(s.restored_path)[1]
        if s.identical:
            self.s_dec.set(E.fmt_size(rs), "identique à l'original ✓")
        else:
            d = (rs / max(1, s.orig_size) - 1) * 100
            self.s_dec.set(E.fmt_size(rs), f"fichier {ext}  ·  {d:+.0f} % vs original")
        if s.tech and s.comp_path:
            self.s_comp.set(E.fmt_size(os.path.getsize(s.comp_path)),
                            f"×{s.orig_size / max(1, os.path.getsize(s.comp_path)):.2f}")
            self.s_tc.set(E.fmt_time(s.t_comp))
        self.s_orig.set(E.fmt_size(s.orig_size))
        m = r["metrics"]
        for k, c in self.q_cards.items():
            if m and k in m:
                v = m[k]
                if k == "SSIM":
                    c.set(f"{v:.4f}", "identique" if v >= 0.99999 else "")
                elif k == "PSNR":
                    c.set("∞ dB" if v == float("inf") else f"{v:.2f} dB",
                          "sans perte" if v == float("inf") else "")
                else:
                    c.set(f"{v:.4g}")
            else:
                c.set("—")
        if s.identical:
            self.progress.set(1, "Décompression terminée · intégrité vérifiée ✓")
        elif m is None:
            self.progress.set(1, "Décompression terminée (original absent : pas de métriques)")
        else:
            self.progress.set(1, "Décompression terminée ✓")
        cat = s.category
        self._show_preview(self.p_rest, s.restored_path, cat,
                           os.path.basename(s.restored_path), "Résultat")
        # sans original (fichier .bin) on affiche aussi la taille
        if s.src is None:
            self.p_orig.show("empty", f"Original non chargé\n(restauré depuis .bin)\n{s.orig_name}")

    def on_save(self):
        s = self.session
        base = os.path.splitext(s.orig_name or "fichier")[0]
        p = filedialog.asksaveasfilename(title="Enregistrer dans un fichier .bin",
                                         defaultextension=".bin", initialfile=f"{base}.{s.tech}.bin",
                                         filetypes=[("Fichier binaire", "*.bin")])
        if not p:
            return
        try:
            n = s.save_bin(p)
            self.progress.set(1, f"Enregistré : {os.path.basename(p)} ({E.fmt_size(n)}) ✓")
        except Exception as e:
            messagebox.showerror("Erreur", str(e))

    def on_open_bin(self):
        if self.busy:
            return
        p = filedialog.askopenfilename(title="Ouvrir un .bin CompressLab",
                                       filetypes=[("Fichier binaire", "*.bin"), ("Tous", "*.*")])
        if not p:
            return
        try:
            h = self.session.open_bin(p)
        except Exception as e:
            messagebox.showerror("Erreur", str(e))
            return
        self.selected = h["tech"]
        self.file_lbl.config(text=f"{h['name']}  ·  {h['category']}  ·  .bin ({E.TECH_BY_KEY[h['tech']].label})")
        self._refresh_cards()
        self.qslider.set_value(h.get("quality"))
        self._reset_stats()
        self.s_orig.set(E.fmt_size(h["size"]))
        self.s_comp.set(E.fmt_size(h["payload_size"]), f"×{h['size'] / max(1, h['payload_size']):.2f}")
        self.s_tc.set(E.fmt_time(h.get("t_comp")))
        self.s_dec.set("—")
        self.p_orig.show("empty", f"Original non chargé\n{h['name']}")
        self.p_rest.show("empty", "Cliquez sur « Décompresser »")
        self.progress.set(0, ".bin chargé")
        self._buttons()

    # ---------------------------------------------------------------- boucle d'événements
    def _poll(self):
        try:
            while True:
                m = self.q.get_nowait()
                if m[0] == "progress":
                    self.progress.set(m[1], m[2])
                elif m[0] == "load":
                    self._load(m[1])
                elif m[0] == "preview":
                    _, panel, (mode, data), cap, path = m
                    panel.show(mode, data, cap, path if mode != "empty" else None)
                elif m[0] == "done":
                    _, done, res, err = m
                    self.busy = False
                    if err:
                        self.progress.set(0, "Erreur")
                        messagebox.showerror("Erreur", str(err))
                    else:
                        done(res)
                    self._buttons()
        except queue.Empty:
            pass
        self.after(50, self._poll)

    def _on_play(self, panel):
        for p in (self.p_orig, self.p_rest):
            if p is not panel:
                p.pause()

    def _close(self):
        self.p_orig.stop_player()
        self.p_rest.stop_player()
        self.session.cleanup()
        self.destroy()


if __name__ == "__main__":
    App().mainloop()
