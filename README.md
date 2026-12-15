# Assistant Home

Website der (ausgedachten) Firma **Assistant Home**: Profis richten dein Smart Home ein.
Schulprojekt, gebaut im Apple-Stil in Weiß und Blau.

**Ansehen:** https://dermitchi.github.io/assistant-home/

Auf GitHub Pages läuft nur die Anzeige. Kontaktformular und Mitarbeiter-Bereich brauchen den kleinen Server.

## Mit Server starten (alles inklusive Mitarbeiter-Login)

Braucht nur Python 3, keine weiteren Pakete.

```sh
python3 server.py passwort "kai sommer" "Kai Sommer"   # Zugang anlegen
python3 server.py                                     # http://localhost:8794
```

Mitarbeiter-Bereich: http://localhost:8794/admin.html
Anfragen landen in `daten/anfragen.json`. Selbsttest: `python3 server.py test`.
