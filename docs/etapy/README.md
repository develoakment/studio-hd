# Etapy Trybu Wideo – osobne czaty

Każdy etap prowadzimy w **osobnym czacie**, żeby nie tracić kontekstu. Nowy czat czyta dwa pliki:
`00-KONTEKST.md` (wspólne: architektura, zasady, testy, pułapki) i plik swojego etapu. Na końcu każdego
pliku etapu jest gotowy prompt startowy do wklejenia.

| Etap | Plik | Wymaga | Szacunek |
|---|---|---|---|
| 5 – Animacje, zoom, prędkość | `ETAP-05-animacje.md` | 0–4 ✅ | 2,5 tyg. |
| 6 – Audio | `ETAP-06-audio.md` | 5 | 2 tyg. |
| 7 – Przejścia i efekty | `ETAP-07-przejscia-efekty.md` | 5 | 2 tyg. |
| 8 – Highlighty i Shortsy seryjnie | `ETAP-08-highlighty-shortsy.md` | 2–4 ✅ | 1,5 tyg. |
| 9 – Długie filmy YouTube | `ETAP-09-dlugie-filmy.md` | 5–8 | 2 tyg. |
| 10 – Inne karty, słabsze PC, proxy | `ETAP-10-sprzet-proxy.md` | 9 | 1 tydz. |
| 11 – Pakowanie i wydanie 2.0.0 | `ETAP-11-wydanie.md` | 5–10 | 1 tydz. |

**Kolejność:** etapy robimy **po kolei, jeden naraz** – wszystkie pracują na tej samej gałęzi
`development/studio-hd` i w dużej części na tych samych plikach (`compositor.py`, `workspace.py`,
`inspector.py`, `timeline_view.py`). Etap 8 nie zależy od 5–7, więc może iść wcześniej, ale też nie
równolegle z innym etapem.

**Po zakończeniu etapu** czat aktualizuje swoją sekcję w `docs/PLAN-montaz-wideo.md` i **dopisuje do
`00-KONTEKST.md`** to, co zmieniło się w architekturze (nowe moduły, pola modelu, zasady) – następny czat
musi to wiedzieć. Jeśli coś z pliku kolejnego etapu się zdezaktualizowało, popraw też ten plik.
