# MhoUnto

Còpia local **completa** de les dades d'un rellotge Suunto (provat amb un
Suunto 9 Baro) en un ordinador Linux, amb tauler de visualització i
sincronització automàtica.

- **Entrenaments**: les metadades completes (JSON en brut), les sèries temporals
  segon a segon (SML) i el fitxer FIT original.
- **24/7**: activitat cada 10 min (FC, passes, energia), recursos i estrès
  cada 30 min, i un resum de cada son.
- **SQLite** per a les consultes, **Streamlit + Plotly** per al tauler i
  **temporitzadors systemd d'usuari** per a la sincronització.

L'estudi de viabilitat, la revisió de seguretat i el detall de les dades
disponibles són a [docs/FEASIBILITY.md](docs/FEASIBILITY.md).

> ⚠️ Fa servir l'API **no oficial** de Suunto/Sports-Tracker a través de
> [suuntool](https://github.com/tajchert/suuntool). Pot deixar de funcionar
> sense avís i pot contravenir els termes de servei de Suunto. És només per a
> les teves pròpies dades, i el codi no fa mai peticions d'escriptura.

## Tauler

| Secció | Pàgines |
|---|---|
| Entrenament | **Resum** · **Calendari** (vista de mes i d'any a l'estil de l'app de Suunto; un clic obre la fitxa) · **Entrenaments** · **Diari** · **Progrés** · **Rècords** · **Comparar** · **Mapa de calor** |
| Benestar | **Dia** · **Activitat 24/7** · **Recuperació i son** |
| Sistema | **Sincronització** |

Funcions que, segons els fòrums de Suunto, els usuaris més demanen o van perdre en tancar Movescount:

- **Fitxa d'activitat:**
  - Gràfics de 1 s amb selecció d'un tram i les seves mitjanes (ritme, GAP, FC, desnivell, VAM, cadència).
  - Traçat acolorit per FC, velocitat, altitud o pendent.
  - Voltes i anàlisi d'intervals (treball/descans, comparació de repeticions) i parcials per km.
  - Zones de FC del rellotge i zones pròpies de FC i de ritme.
  - Pujades detectades i VAM.
  - Llargs de piscina per estil.
  - Notes, etiquetes i material.
  - Exportació GPX, CSV i FIT original.
- **Rècords:**
  - Millors marques per distància i corbes de millor mitjana per durada (FC, velocitat, GAP).
  - Millors pujades.
  - Possibilitat d'excloure activitats amb errors del GPS.
- **Mapa de calor:** recorreguts acolorits per activitat sobre OpenStreetMap (per defecte si hi ha connexió), enquadrament automàtic i clic per obrir l'activitat.
- **Progrés:** forma física, fatiga i frescor (CTL/ATL/TSB) amb anotacions de malaltia, lesió o viatge, desnivell setmanal per família i VO2max.
- **Diari:** cerca per notes i etiquetes, quilometratge del material, anotacions de dies i definició de zones pròpies.
- **Son:** regularitat (hora d'anar a dormir i de llevar-se, variabilitat, jet lag social).

**Colors i noms.** Per defecte, cada activitat té el color de la paleta de Suunto/Sports Tracker,
extreta del CSS públic de l'aplicació web de Sports Tracker, que fa servir els mateixos
identificadors d'activitat. Les activitats sense color propi en aquella paleta (ciclisme indoor,
alpinisme, entrenament en circuit…) fan servir un to derivat de l'activitat més propera. A
*Diari → Preferències* es pot triar una paleta **accessible** de 7 famílies d'activitat, validada
per a daltonisme. Els noms dels 120 tipus d'activitat són en català.

Les notes, les etiquetes, el material, les anotacions i les zones es desen **només a la base de dades local**: MhoUnto no modifica mai res al compte de Suunto.

Les millors marques es calculen a partir de la distància filtrada: s'aplica una
mediana mòbil, un límit de velocitat segons l'esport i, en els esports a peu,
un límit de cadència × gambada. Així els salts del GPS i els trams en vehicle
no generen rècords falsos.

## Arquitectura

```
suuntool (Go)          només el login: és l'única operació que necessita la signatura de l'app
   │  ~/.config/mhounto/session.json   (0600)
   ▼
mhounto.client    lectures GET, ≥1 s entre peticions, redireccions bloquejades
mhounto.sync      llistat complet de metadades → SML/FIT nous o modificats → 24/7 incremental
   │
   ├─ ~/.local/share/mhounto/raw/workouts/<key>/{meta.json, sml.json.gz, workout.fit}
   └─ ~/.local/share/mhounto/suunto.sqlite   (0600; columnes `raw` = JSON original)
           ▲
mhounto.dashboard  Streamlit a 127.0.0.1, connexió SQLite de només lectura
```

Les dades en brut són la còpia sense pèrdua. Les taules tipades se'n deriven, i
`mhounto reparse` les regenera a partir dels SML desats.

## Instal·lació

Requisits: Go ≥ 1.26 (per a suuntool), [uv](https://docs.astral.sh/uv/) i Python ≥ 3.11.

```bash
# 1. suuntool, compilat des d'un commit revisat
git clone https://github.com/tajchert/suuntool && cd suuntool
git checkout 4c2ae3d
CGO_ENABLED=0 go build -trimpath -o ~/.local/bin/suuntool .
cd -

# 2. MhoUnto
uv venv --python 3.12 .venv
uv pip install -p .venv/bin/python -e '.[fit]'
```

## Ús

```bash
./scripts/login.sh                 # al teu terminal; la contrasenya no es desa
.venv/bin/mhounto sync --all  # còpia inicial completa (~1 h per a ~900 entrenaments)
.venv/bin/mhounto status
.venv/bin/mhounto dashboard   # http://127.0.0.1:8501
```

`mhounto analyze` recalcula les dades derivades (millors marques, corbes i pujades) i `mhounto reparse`
regenera totes les taules derivades a partir dels SML desats.

`sync` sense `--all` baixa com a màxim 25 entrenaments nous per execució
(`--max-downloads N`). Codis de sortida: `0` correcte o parcial, `4` sessió
caducada, `1` error.

### Sincronització automàtica

```bash
.venv/bin/mhounto install-systemd              # temporitzador cada 3 h
.venv/bin/mhounto install-systemd --dashboard  # + tauler permanent
loginctl enable-linger $USER                        # opcional: també amb la sessió tancada
systemctl --user list-timers mhounto-sync.timer
journalctl --user -u mhounto-sync.service
```

Per desactivar-la: `systemctl --user disable --now mhounto-sync.timer`.

**La sessió caduca cap als 30 dies** i no es pot renovar sense la contrasenya.
Quan passa, el servei acaba amb el codi 4, envia una notificació d'escriptori
(com a màxim una cada 24 h) i n'hi ha prou amb tornar a executar `./scripts/login.sh`.
El tauler avisa a partir del dia 25.

## Privadesa i seguretat

- Directoris de dades i configuració amb permisos 0700 i fitxers amb 0600. El
  client es nega a funcionar si `session.json` és llegible per altres usuaris.
- El tauler només escolta a `127.0.0.1` i té la telemetria de Streamlit
  desactivada (`--browser.gatherUsageStats false`).
- Els mapes fan servir el fons d'OpenStreetMap per defecte quan hi ha connexió. El navegador
  demana les tessel·les de la zona visible, i això la revela al servidor de tessel·les. Amb el
  commutador «Mapa OSM» desactivat, el traçat es dibuixa sense cap connexió externa; sense
  xarxa, es fa així automàticament.
- `.gitignore` exclou les bases de dades, els fitxers FIT/SML/NDJSON i les sessions.

## Desenvolupament

```bash
uv pip install -p .venv/bin/python -e '.[dev,fit]'
.venv/bin/python -m pytest
```

Els tests fan servir un servidor HTTP simulat amb dades sintètiques i no
contacten mai amb Suunto.

`scripts/probe.py` és el sondeig de viabilitat: genera un informe estructural
de les dades disponibles al compte, sense valors personals.
