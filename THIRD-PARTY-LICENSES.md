# Licencje komponentów zewnętrznych

Studio-HD jest rozpowszechniane na licencji **GNU General Public License v3.0 lub nowszej** (plik `LICENSE`).
Poniżej komponenty dołączane do programu (wersja z instalatora) albo instalowane jako zależności.
Wszystkie są zgodne z GPL-3.0.

| Komponent | Wersja (testowana) | Licencja | Źródło |
|---|---|---|---|
| Qt for Python (PySide6, Shiboken6) | 6.12 | LGPL-3.0 (do wyboru: GPL-2.0 / GPL-3.0) | https://code.qt.io/cgit/pyside/pyside-setup.git |
| Qt (biblioteki uruchomieniowe dołączone do PySide6) | 6.12 | LGPL-3.0 | https://code.qt.io |
| Pillow | 13.0 | MIT-CMU (HPND) | https://github.com/python-pillow/Pillow |
| NumPy | 2.5 | BSD-3-Clause (oraz 0BSD, MIT, Zlib, CC0-1.0 w częściach) | https://github.com/numpy/numpy |
| Python (interpreter w instalatorze) | 3.13 | PSF License | https://www.python.org |
| PyInstaller (bootloader w `Studio-HD.exe`) | 6.22 | GPL-2.0-or-later z wyjątkiem dla bootloadera | https://github.com/pyinstaller/pyinstaller |
| rembg (opcjonalnie, nie w instalatorze) | – | MIT | https://github.com/danielgatis/rembg |

## Tryb Wideo (Studio-HD 2.0)

| Komponent | Wersja (testowana) | Licencja | Źródło |
|---|---|---|---|
| PyAV | 19.0 | BSD-3-Clause | https://github.com/PyAV-Org/PyAV |
| FFmpeg (libavcodec, libavformat, libavfilter, libavutil, libswscale, libswresample, libavdevice) | 9.0 | LGPL-3.0-or-later | https://ffmpeg.org |
| x264 | – | GPL-2.0-or-later | https://code.videolan.org/videolan/x264 |
| x265 | – | GPL-2.0-or-later | https://bitbucket.org/multicoreware/x265_git |
| dav1d | – | BSD-2-Clause | https://code.videolan.org/videolan/dav1d |
| SVT-AV1 | – | BSD-3-Clause-Clear + patent grant AOM | https://gitlab.com/AOMediaCodec/SVT-AV1 |
| libvpx | – | BSD-3-Clause | https://chromium.googlesource.com/webm/libvpx |
| Opus | – | BSD-3-Clause | https://opus-codec.org |
| LAME (libmp3lame) | – | LGPL-2.0-or-later | https://lame.sourceforge.io |
| libwebp | – | BSD-3-Clause | https://chromium.googlesource.com/webm/libwebp |
| libvmaf | – | BSD-2-Clause-Patent | https://github.com/Netflix/vmaf |
| oneVPL (libvpl) | – | MIT | https://github.com/intel/libvpl |
| libiconv | – | LGPL-2.1-or-later | https://www.gnu.org/software/libiconv |
| zlib | – | Zlib | https://zlib.net |
| GCC runtime (libgcc, libstdc++), winpthreads | – | GPL-3.0 z wyjątkiem GCC Runtime Library / MIT | https://gcc.gnu.org |

Biblioteki FFmpeg i kodeków pochodzą z wheela PyAV z PyPI (`pip install av`) i są używane bez zmian.
Kod źródłowy każdej z nich jest dostępny pod podanym adresem.

## Efekty dźwiękowe

Pliki `studio_hd/resources/sfx/*.wav` (whoosh, swish, pop, click, ding, bass_drop, riser, impact, glitch, notification,
shutter, error, coin, level_up) są w całości syntezowane przez `tools/make_sfx.py` (szum, sinusy, filtry) – nie zawierają
nagrań ani próbek osób trzecich. Licencja: **CC0 1.0** (domena publiczna), szczegóły w `studio_hd/resources/sfx/LICENSE.txt`.
