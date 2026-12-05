"""Pomiar: jak długi link „Zgłoś problem” dociera do przeglądarki (krok A0 planu zgłoszeń błędów).

Aplikacja otwiera stronę zgłoszeń przez ``QDesktopServices.openUrl`` (na Windows: ShellExecute → przeglądarka
domyślna). Raport jedzie we fragmencie adresu (``#zgloszenie=v1.…``), a po drodze adres może zostać obcięty
(ShellExecute, wiersz poleceń przeglądarki). Skrypt to mierzy:

1. uruchamia lokalny serwer HTTP na 127.0.0.1 (losowy port) ze stroną, która odsyła długość ``location.hash``,
2. dla każdej długości otwiera ``http://127.0.0.1:<port>/#zgloszenie=v1.<N znaków>`` tak jak aplikacja,
3. czeka na odpowiedź karty i zapisuje, ile znaków fragmentu dotarło (i czy końcówka jest nienaruszona).

Każdą przeglądarkę mierzy się osobno: ustaw ją jako domyślną w Ustawieniach Windows (Aplikacje → Aplikacje
domyślne) i uruchom skrypt ponownie. Wynik → ``REPORT_URL_BUDGET`` w ``studio_hd/report_link.py``.

Użycie:

    python tools/report_url_limit.py                          # 2000, 8000, 16000, 32000
    python tools/report_url_limit.py --lengths 2000,2100,4000,8000 --timeout 20 --report wynik.json

Otwiera po jednej karcie na długość (zamknij je potem ręcznie). Nic nie wychodzi poza ten komputer.

Wyniki (Windows 11 26300):

* 2026-12-05, Chrome 158 jako domyślna: adres do 32 600 znaków dociera w całości, od 33 000 karta się w ogóle
  nie otwiera (limit wiersza poleceń procesu, 32 767 znaków) – adres nie jest obcinany po cichu.
* Edge, Firefox: do zmierzenia.
"""
from __future__ import annotations

import argparse
import json
import platform
import secrets
import string
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

PAGE = """<!doctype html><meta charset="utf-8"><title>Studio-HD – pomiar linku</title>
<body style="font:16px system-ui;padding:2em"><p id="o">…</p><script>
const h = location.hash, m = h.match(/^#zgloszenie=v1\\.([A-Za-z0-9_-]*)/), id = m ? m[1].slice(0, 12) : '';
const n = m ? m[1].length : -1, tail = m ? m[1].slice(-12) : '';
fetch('/got?id=' + id + '&n=' + n + '&tail=' + tail + '&ua=' + encodeURIComponent(navigator.userAgent))
  .finally(() => { document.getElementById('o').textContent = 'Dotarło znaków: ' + n + ' – możesz zamknąć kartę.'; });
</script>"""

ALPHABET = string.ascii_letters + string.digits + "-_"


class _Results:
    def __init__(self):
        self.got: dict[str, dict] = {}
        self.event = threading.Condition()


def _handler(results: _Results):
    class H(BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802 - nazwa z BaseHTTPRequestHandler
            url = urlparse(self.path)
            if url.path == "/got":
                q = {k: v[0] for k, v in parse_qs(url.query).items()}
                with results.event:
                    results.got[q.get("id", "")] = q
                    results.event.notify_all()
                body, ctype = b"ok", "text/plain"
            else:
                body, ctype = PAGE.encode("utf-8"), "text/html; charset=utf-8"
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_a):
            pass
    return H


def _payload(n: int) -> str:
    """``n`` znaków base64url; pierwsze 12 to identyfikator próby, ostatnie 12 – znacznik końca."""
    return "".join(secrets.choice(ALPHABET) for _ in range(n))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--lengths", default="2000,8000,16000,32000",
                    help="długości CAŁEGO adresu w znakach, po przecinku")
    ap.add_argument("--timeout", type=float, default=15.0, help="ile sekund czekać na kartę")
    ap.add_argument("--report", help="zapisz wynik do pliku JSON")
    args = ap.parse_args()
    try:
        sys.stdout.reconfigure(encoding="utf-8")   # polskie znaki także w Git Bash / przekierowaniu do pliku
    except (AttributeError, ValueError):
        pass

    from PySide6.QtCore import QUrl
    from PySide6.QtGui import QDesktopServices, QGuiApplication
    app = QGuiApplication.instance() or QGuiApplication(sys.argv[:1])  # noqa: F841 - openUrl potrzebuje aplikacji Qt

    results = _Results()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(results))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_address[1]}/#zgloszenie=v1."
    rows = []
    print(f"System: {platform.system()} {platform.release()} ({platform.version()})")
    for total in (int(x) for x in args.lengths.split(",") if x.strip()):
        n = max(24, total - len(base))
        data = _payload(n)
        rid, tail = data[:12], data[-12:]
        url = base + data
        ok = QDesktopServices.openUrl(QUrl(url))
        got = None
        deadline = time.monotonic() + args.timeout
        with results.event:
            while rid not in results.got and time.monotonic() < deadline:
                results.event.wait(0.5)
            got = results.got.get(rid)
        row = {"url_length": len(url), "fragment_sent": n, "openUrl": ok,
               "fragment_received": int(got["n"]) if got else None,
               "tail_intact": bool(got and got.get("tail") == tail and int(got["n"]) == n),
               "browser": got.get("ua") if got else None}
        rows.append(row)
        state = ("brak odpowiedzi (adres obcięty przed przeglądarką albo karta się nie otworzyła)" if not got else
                 "OK" if row["tail_intact"] else f"OBCIĘTY do {row['fragment_received']} znaków fragmentu")
        print(f"adres {len(url):>6} znaków: {state}")
    server.shutdown()
    if rows and rows[0]["browser"]:
        print(f"Przeglądarka: {rows[0]['browser']}")
    passed = [r["url_length"] for r in rows if r["tail_intact"]]
    print(f"Najdłuższy nienaruszony adres: {max(passed) if passed else 'żaden'}")
    if args.report:
        with open(args.report, "w", encoding="utf-8") as f:
            json.dump({"system": platform.platform(), "results": rows}, f, ensure_ascii=False, indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
