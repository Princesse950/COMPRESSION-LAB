# Test sans interface : python selftest.py
import os, subprocess, sys, tempfile
import numpy as np
from PIL import Image
import engine as E

d = tempfile.mkdtemp()
wav = os.path.join(d, "t.wav"); vid = os.path.join(d, "t.mp4")
img = os.path.join(d, "t.png"); txt = os.path.join(d, "t.txt")
subprocess.run([E.FFMPEG, "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                "sine=frequency=440:duration=4", "-f", "lavfi", "-i", "sine=frequency=880:duration=4",
                "-filter_complex", "amerge=inputs=2", "-ar", "44100", wav])
subprocess.run([E.FFMPEG, "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                "testsrc=duration=2:size=320x240:rate=15", "-f", "lavfi", "-i", "sine=duration=2",
                "-shortest", "-pix_fmt", "yuv420p", vid])
x, y = np.meshgrid(np.arange(320), np.arange(240))
Image.fromarray(np.stack([x % 256, y % 256, (x + y) % 256], -1).astype("uint8")).save(img)
open(txt, "w").write("Bonjour CompressLab\n" * 5000)

cases = [("zstd", txt), ("zlib", txt), ("lzip", txt), ("zlib", vid), ("lzip", wav),
         ("avif", img), ("djvu", img), ("wma", wav), ("dts", wav), ("eac3", wav), ("vp8", vid)]
for tech, f in cases:
    s = E.Session(); s.load(f)
    try:
        c = s.compress(tech, lambda p: None)
        r = s.decompress(lambda p: None)
        print(f"OK  {tech:5s} {s.category:6s} {E.fmt_size(s.orig_size):>10s} -> {E.fmt_size(c['size']):>10s} "
              f"tc={E.fmt_time(s.t_comp)} td={E.fmt_time(s.t_decomp)} {s.metrics}")
        b = os.path.join(d, "x.bin"); s.save_bin(b)
        s2 = E.Session(); s2.open_bin(b); s2.decompress(lambda p: None)
    except Exception as e:
        print(f"ERR {tech:5s} {os.path.basename(f)}: {str(e)[:200]}")
    s.cleanup()
