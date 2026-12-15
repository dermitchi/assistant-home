#!/usr/bin/env python3
"""Assistant Home: liefert website/ aus und speichert Anfragen; Mitarbeiter-Bereich unter /admin.html.

Start:            python3 server.py              (Port 8794, nur 127.0.0.1)
Passwort setzen:  python3 server.py passwort <benutzer> ["Voller Name"]
Selbsttest:       python3 server.py test
"""
import hashlib, hmac, json, os, secrets, sys, threading, time
from datetime import datetime
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASIS = Path(__file__).resolve().parent
WEB = BASIS / "website"
DATEN = BASIS / "daten"
ANFRAGEN = DATEN / "anfragen.json"
MITARBEITER = DATEN / "mitarbeiter.json"
PORT = 8794
SITZUNG_DAUER = 8 * 3600
STATUS = ("neu", "in_bearbeitung", "termin", "erledigt")

sperre = threading.Lock()
sitzungen = {}      # token -> (benutzer, ablauf)
fehlversuche = {}   # benutzer -> (anzahl, gesperrt_bis)


def lade(pfad, leer):
    try:
        return json.loads(pfad.read_text("utf-8"))
    except FileNotFoundError:
        return leer


def speichere(pfad, daten):
    tmp = pfad.with_suffix(".tmp")  # erst temporär schreiben, damit nie eine halbe Datei entsteht
    tmp.write_text(json.dumps(daten, ensure_ascii=False, indent=1), "utf-8")
    os.replace(tmp, pfad)


def hash_pw(pw, salz):
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salz), 200_000).hex()


def pruefe_login(benutzer, pw):
    n, bis = fehlversuche.get(benutzer, (0, 0))
    if time.time() < bis:
        return False
    m = lade(MITARBEITER, {}).get(benutzer)
    ok = bool(m) and hmac.compare_digest(hash_pw(pw, m["salz"]), m["hash"])
    if ok:
        fehlversuche.pop(benutzer, None)
    else:
        n += 1
        fehlversuche[benutzer] = (n, time.time() + 60 if n >= 5 else 0)
        time.sleep(0.4)
    return ok


def text(v, maxlen):
    return str(v or "").strip()[:maxlen]


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=str(WEB), **kw)

    def log_message(self, *a):
        pass

    # ---------- Hilfen ----------
    def antwort(self, code, daten=None, kopf=None):
        body = json.dumps(daten if daten is not None else {}, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        for k, v in (kopf or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def json_body(self):
        if "application/json" not in self.headers.get("Content-Type", ""):
            return None  # nur JSON annehmen, damit fremde Formulare nichts abschicken können
        laenge = int(self.headers.get("Content-Length") or 0)
        if laenge > 20_000:
            return None
        try:
            d = json.loads(self.rfile.read(laenge) or b"{}")
            return d if isinstance(d, dict) else None
        except ValueError:
            return None

    def angemeldet(self):
        for teil in self.headers.get("Cookie", "").split(";"):
            k, _, v = teil.strip().partition("=")
            if k == "ah_sitzung" and v in sitzungen:
                benutzer, ablauf = sitzungen[v]
                if time.time() < ablauf:
                    return benutzer
                sitzungen.pop(v, None)
        return None

    def end_headers(self):
        if self.path.endswith((".html", "/")) or self.path.startswith("/api/"):
            self.send_header("Cache-Control", "no-store")
        super().end_headers()

    # ---------- GET ----------
    def do_GET(self):
        if not self.path.startswith("/api/"):
            return super().do_GET()
        benutzer = self.angemeldet()
        if not benutzer:
            return self.antwort(401, {"fehler": "Nicht angemeldet"})
        alle = lade(MITARBEITER, {})
        if self.path == "/api/ich":
            return self.antwort(200, {"benutzer": benutzer, "name": alle[benutzer]["name"]})
        if self.path == "/api/anfragen":
            return self.antwort(200, lade(ANFRAGEN, []))
        if self.path == "/api/mitarbeiter":
            return self.antwort(200, [{"benutzer": b, "name": m["name"]} for b, m in alle.items()])
        self.antwort(404, {"fehler": "Gibt es nicht"})

    # ---------- POST ----------
    def do_POST(self):
        d = self.json_body()
        if d is None:
            return self.antwort(400, {"fehler": "Ungültige Anfrage"})

        if self.path == "/api/anfrage":  # öffentlich: Kontaktformular
            name, kontakt = text(d.get("name"), 80), text(d.get("kontakt"), 120)
            if len(name) < 2 or len(kontakt) < 3:
                return self.antwort(400, {"fehler": "Name und Kontakt fehlen"})
            paket = text(d.get("paket"), 20)
            themen = [text(t, 20) for t in d.get("themen", []) if isinstance(t, str)][:8]
            neu = {"id": secrets.token_hex(4), "datum": datetime.now().isoformat(timespec="seconds"),
                   "name": name, "kontakt": kontakt, "paket": paket, "themen": themen,
                   "nachricht": text(d.get("nachricht"), 2000), "status": "neu", "zustaendig": "", "notizen": []}
            with sperre:
                liste = lade(ANFRAGEN, [])
                liste.insert(0, neu)
                speichere(ANFRAGEN, liste)
            return self.antwort(201, {"ok": True})

        if self.path == "/api/login":
            benutzer = text(d.get("benutzer"), 40).lower()
            if not pruefe_login(benutzer, str(d.get("passwort", ""))):
                return self.antwort(401, {"fehler": "Benutzername oder Passwort falsch"})
            token = secrets.token_urlsafe(32)
            sitzungen[token] = (benutzer, time.time() + SITZUNG_DAUER)
            return self.antwort(200, {"ok": True}, {"Set-Cookie": f"ah_sitzung={token}; HttpOnly; SameSite=Strict; Path=/; Max-Age={SITZUNG_DAUER}"})

        if self.path == "/api/logout":
            for teil in self.headers.get("Cookie", "").split(";"):
                k, _, v = teil.strip().partition("=")
                if k == "ah_sitzung":
                    sitzungen.pop(v, None)
            return self.antwort(200, {"ok": True}, {"Set-Cookie": "ah_sitzung=; HttpOnly; SameSite=Strict; Path=/; Max-Age=0"})

        benutzer = self.angemeldet()
        if not benutzer:
            return self.antwort(401, {"fehler": "Nicht angemeldet"})

        # /api/anfragen/<id>  bzw.  /api/anfragen/<id>/loeschen
        teile = self.path.strip("/").split("/")
        if len(teile) in (3, 4) and teile[:2] == ["api", "anfragen"]:
            with sperre:
                liste = lade(ANFRAGEN, [])
                a = next((x for x in liste if x["id"] == teile[2]), None)
                if not a:
                    return self.antwort(404, {"fehler": "Anfrage nicht gefunden"})
                if len(teile) == 4 and teile[3] == "loeschen":
                    liste.remove(a)
                else:
                    if d.get("status") in STATUS:
                        a["status"] = d["status"]
                    if "zustaendig" in d and (d["zustaendig"] == "" or d["zustaendig"] in lade(MITARBEITER, {})):
                        a["zustaendig"] = d["zustaendig"]
                    notiz = text(d.get("notiz"), 1000)
                    if notiz:
                        a["notizen"].append({"von": benutzer, "zeit": datetime.now().isoformat(timespec="seconds"), "text": notiz})
                speichere(ANFRAGEN, liste)
            return self.antwort(200, a)

        self.antwort(404, {"fehler": "Gibt es nicht"})


def setze_passwort(benutzer, pw, name=None):
    alle = lade(MITARBEITER, {})
    salz = secrets.token_hex(16)
    alle[benutzer] = {"name": name or alle.get(benutzer, {}).get("name") or benutzer, "salz": salz, "hash": hash_pw(pw, salz)}
    speichere(MITARBEITER, alle)


def selbsttest():
    global ANFRAGEN, MITARBEITER
    import tempfile, urllib.request
    tmp = Path(tempfile.mkdtemp())
    ANFRAGEN, MITARBEITER = tmp / "a.json", tmp / "m.json"
    setze_passwort("test", "geheim123", "Test")
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    url = f"http://127.0.0.1:{srv.server_port}"

    def post(pfad, daten, cookie=""):
        r = urllib.request.Request(url + pfad, json.dumps(daten).encode(), {"Content-Type": "application/json", "Cookie": cookie})
        try:
            with urllib.request.urlopen(r) as res:
                return res.status, json.loads(res.read()), res.headers.get("Set-Cookie", "")
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read()), ""

    assert post("/api/anfrage", {"name": "A"})[0] == 400
    assert post("/api/anfrage", {"name": "Anna", "kontakt": "anna@x.de", "paket": "Start"})[0] == 201
    assert post("/api/login", {"benutzer": "test", "passwort": "falsch"})[0] == 401
    code, _, keks = post("/api/login", {"benutzer": "test", "passwort": "geheim123"})
    assert code == 200 and "ah_sitzung=" in keks
    keks = keks.split(";")[0]
    aid = lade(ANFRAGEN, [])[0]["id"]
    assert post(f"/api/anfragen/{aid}", {"status": "termin"})[0] == 401  # ohne Login
    code, a, _ = post(f"/api/anfragen/{aid}", {"status": "termin", "notiz": "Anruf", "zustaendig": "test"}, keks)
    assert code == 200 and a["status"] == "termin" and a["notizen"][0]["von"] == "test" and a["zustaendig"] == "test"
    assert post(f"/api/anfragen/{aid}", {"status": "quatsch"}, keks)[1]["status"] == "termin"
    assert post(f"/api/anfragen/{aid}/loeschen", {}, keks)[0] == 200 and lade(ANFRAGEN, []) == []
    srv.shutdown()
    print("Selbsttest ok")


if __name__ == "__main__":
    if sys.argv[1:2] == ["test"]:
        selbsttest()
    elif sys.argv[1:2] == ["passwort"] and len(sys.argv) >= 3:
        import getpass
        pw = getpass.getpass(f"Neues Passwort für {sys.argv[2]}: ")
        if len(pw) < 8:
            sys.exit("Mindestens 8 Zeichen.")
        DATEN.mkdir(exist_ok=True)
        setze_passwort(sys.argv[2].lower(), pw, sys.argv[3] if len(sys.argv) > 3 else None)
        print("Gespeichert.")
    else:
        DATEN.mkdir(exist_ok=True)
        print(f"Assistant Home läuft auf http://localhost:{PORT}")
        ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
