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
| OpenSSL (libssl, libcrypto – moduł `ssl` Pythona i wtyczka TLS Qt) | 3.x | Apache-2.0 | https://www.openssl.org |
| SQLite (biblioteka assetów) | 3.x | domena publiczna | https://sqlite.org |
| libffi | 3.4 | MIT | https://sourceware.org/libffi |
| Microsoft Visual C++ Runtime (VCRUNTIME140, MSVCP140) | 14.x | licencja redystrybucyjna Microsoft (Visual Studio) | https://learn.microsoft.com/cpp/windows/redistributing-visual-cpp-files |
| rembg (opcjonalnie, nie w instalatorze) | – | MIT | https://github.com/danielgatis/rembg |

## Tryb Wideo (Studio-HD 2.0)

| Komponent | Wersja (testowana) | Licencja | Źródło |
|---|---|---|---|
| PyAV | 19.0.2 | BSD-3-Clause | https://github.com/PyAV-Org/PyAV |
| Qt Multimedia (`Qt6Multimedia`, wtyczka `windowsmediaplugin` – tylko wyjście dźwięku) | 6.12 | LGPL-3.0 | https://code.qt.io/cgit/qt/qtmultimedia.git |
| FFmpeg (libavcodec, libavformat, libavfilter, libavutil, libswscale, libswresample, libavdevice) | 9.0.2 | LGPL-3.0-or-later (z x264/x265 całość – GPL) | https://ffmpeg.org |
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

Biblioteki FFmpeg i kodeków pochodzą z wheela PyAV z PyPI (`pip install av==19.0.2`, katalog `av.libs` w instalacji)
i są używane bez zmian. Kod źródłowy każdej z nich jest dostępny pod podanym adresem; skrypty budowania wheela –
w repozytorium PyAV (`scripts/`). Biblioteki FFmpeg same deklarują licencję LGPL-3.0-or-later (`av._core.library_meta`),
ale są połączone z kodekami x264 i x265 (GPL-2.0-or-later), więc rozpowszechniany zestaw podlega GPL – zgodnie z
licencją Studio-HD (GPL-3.0-or-later). Konfiguracja FFmpeg z wheela (`av._core.library_meta["libavcodec"]`):

```
--disable-static --enable-shared --disable-programs --disable-doc --disable-libxml2 --disable-lzma
--disable-libtheora --disable-libfreetype --disable-libfontconfig --disable-libbluray --disable-libopenjpeg
--enable-mediafoundation --enable-version3 --disable-alsa --disable-gnutls --enable-libdav1d --enable-libmp3lame
--enable-libopus --enable-libsvtav1 --enable-libvmaf --enable-libvpx --enable-libwebp --disable-libxcb --enable-zlib
--enable-libx265 --enable-libx264 --enable-nvenc --enable-nvdec --enable-amf --enable-libvpl
--disable-encoder='avui,dca,mlp,opus,s302m,sonic,sonic_ls,truehd' --disable-decoder=sonic --disable-libjack
--disable-indev=jack --disable-filter=gfxcapture
```

Kodery sprzętowe (NVENC, AMF, Quick Sync, Media Foundation) korzystają ze sterowników karty graficznej i bibliotek
systemu Windows zainstalowanych na komputerze – nie są dołączane do programu.

Instalator nie zawiera backendu FFmpeg z Qt Multimedia ani programowego OpenGL (`opengl32sw.dll`) – program ich nie
używa (patrz `packaging/studio_hd.spec`).

## Rozpoznawanie mowy (Studio-HD 2.2.9)

| Komponent | Wersja (testowana) | Licencja | Źródło |
|---|---|---|---|
| faster-whisper | 1.2.1 | MIT | https://github.com/SYSTRAN/faster-whisper |
| CTranslate2 (`ctranslate2.dll`, moduł `_ext`) | 4.9.1 | MIT | https://github.com/OpenNMT/CTranslate2 |
| Intel OpenMP (`libiomp5md.dll`, z wheela CTranslate2) | – | Intel Simplified Software License | https://www.intel.com/content/www/us/en/developer/articles/license/onemkl-license-faq.html |
| NVIDIA cuDNN – nakładka `cudnn64_9.dll` (z wheela CTranslate2, bez reszty cuDNN) | 9.x | NVIDIA cuDNN Software License Agreement (redystrybucja dozwolona) | https://docs.nvidia.com/deeplearning/cudnn/latest/reference/eula.html |
| Hugging Face Tokenizers | 0.23 | Apache-2.0 | https://github.com/huggingface/tokenizers |
| huggingface_hub (wymagany przez faster-whisper; program nie pobiera nim plików) | 2.5 | Apache-2.0 | https://github.com/huggingface/huggingface_hub |
| tqdm | 4.70 | MPL-2.0 AND MIT | https://github.com/tqdm/tqdm |
| httpx2, httpcore2 | 2.17 | BSD-3-Clause | https://github.com/encode/httpx |
| anyio, h11, filelock, PyYAML | – | MIT | PyPI |
| fsspec, idna, click | – | BSD-3-Clause | PyPI |
| packaging | – | Apache-2.0 OR BSD-2-Clause | https://github.com/pypa/packaging |
| typing_extensions | – | PSF-2.0 | https://github.com/python/typing_extensions |

**Modele Whisper nie są w instalatorze** – użytkownik pobiera je w Ustawieniach → Mowa i napisy z Hugging Face
(adresy przypięte do commita, sumy SHA-256 w `studio_hd/resources/stt/models.json`) do
`%LOCALAPPDATA%\StudioHD\models`. Wagi Whisper (OpenAI) są na licencji **MIT**
(https://github.com/openai/whisper/blob/main/LICENSE); konwersje do formatu CTranslate2:
`Systran/faster-whisper-*` (MIT) i `dropbox-dash/faster-whisper-large-v3-turbo` (MIT).

**Pakiet przyspieszenia NVIDIA** (opcjonalny, ok. 1,2 GB pobierania) też nie jest w instalatorze: program pobiera
z PyPI oficjalne wheele NVIDIA `nvidia-cublas-cu12` 12.9.2.10 i `nvidia-cudnn-cu12` 9.10.2.21 (sumy SHA-256
w manifeście) i wypakowuje z nich biblioteki DLL wraz z plikami licencji (`LICENSE-*.txt` w folderze pakietu).
Biblioteki te są objęte licencjami NVIDIA (CUDA Toolkit EULA, cuDNN SLA), nie GPL – Studio-HD tylko je ładuje
(`os.add_dll_directory`), jak sterowniki systemowe, i nie rozpowszechnia ich.

Instalator nie zawiera `faster_whisper/assets` (model Silero VAD) ani `onnxruntime` – program wykrywa mowę własnym
algorytmem (`studio_hd/video/stt.py`), ani `hf_xet`.

## Czcionki

Instalator nie zawiera czcionek – program używa czcionek zainstalowanych w systemie. Folder
`studio_hd/resources/fonts/` jest pusty (tylko `README.txt`); czcionki, które użytkownik tam dorzuci, mają własne licencje.

## Kod źródłowy Studio-HD

Pełny kod źródłowy każdej wersji (także skrypty budowania instalatora: `packaging/`) jest dostępny w repozytorium
https://github.com/develoakment/studio-hd (tag wersji, np. `v2.0.0`).

## Efekty dźwiękowe

Pliki `studio_hd/resources/sfx/*.wav` (whoosh, swish, pop, click, ding, bass_drop, riser, impact, glitch, notification,
shutter, error, coin, level_up) są w całości syntezowane przez `tools/make_sfx.py` (szum, sinusy, filtry) – nie zawierają
nagrań ani próbek osób trzecich. Licencja: **CC0 1.0** (domena publiczna), szczegóły w `studio_hd/resources/sfx/LICENSE.txt`.
