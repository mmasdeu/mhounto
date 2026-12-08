# suunto-local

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
| Entrenament | **Resum** (calendari anual, hores per setmana o mes) · **Entrenaments** (llista i detall: canals de 1 s, voltes, parcials per km, zones de FC, traçat, llargs de piscina, JSON en brut) · **Progrés** (CTL/ATL/TSB, VO2max, estadístiques i acumulats per any) · **Rècords** (millors marques de 400 m a 100 km i màxims) · **Comparar** (dos entrenaments superposats) · **Mapa de calor** |
| Benestar | **Dia** (FC, passes i recursos, amb les franges de son i d'entrenament) · **Activitat 24/7** · **Recuperació i son** |
| Sistema | **Sincronització** |

Les millors marques es calculen a partir de la distància filtrada: s'aplica una
mediana mòbil, un límit de velocitat segons l'esport i, en els esports a peu,
un límit de cadència × gambada. Així els salts del GPS i els trams en vehicle
no generen rècords falsos.

## Arquitectura

```
suuntool (Go)          només el login: és l'única operació que necessita la signatura de l'app
   │  ~/.config/suunto-local/session.json   (0600)
   ▼
suunto_local.client    lectures GET, ≥1 s entre peticions, redireccions bloquejades
suunto_local.sync      llistat complet de metadades → SML/FIT nous o modificats → 24/7 incremental
   │
   ├─ ~/.local/share/suunto-local/raw/workouts/<key>/{meta.json, sml.json.gz, workout.fit}
   └─ ~/.local/share/suunto-local/suunto.sqlite   (0600; columnes `raw` = JSON original)
           ▲
suunto_local.dashboard  Streamlit a 127.0.0.1, connexió SQLite de només lectura
```

Les dades en brut són la còpia sense pèrdua. Les taules tipades se'n deriven, i
`suunto-local reparse` les regenera a partir dels SML desats.

## Instal·lació

Requisits: Go ≥ 1.26 (per a suuntool), [uv](https://docs.astral.sh/uv/) i Python ≥ 3.11.

```bash
# 1. suuntool, compilat des d'un commit revisat
git clone https://github.com/tajchert/suuntool && cd suuntool
git checkout 4c2ae3d
CGO_ENABLED=0 go build -trimpath -o ~/.local/bin/suuntool .
cd -

# 2. suunto-local
uv venv --python 3.12 .venv
uv pip install -p .venv/bin/python -e '.[fit]'
```

## Ús

```bash
./scripts/login.sh                 # al teu terminal; la contrasenya no es desa
.venv/bin/suunto-local sync --all  # còpia inicial completa (~1 h per a ~900 entrenaments)
.venv/bin/suunto-local status
.venv/bin/suunto-local dashboard   # http://127.0.0.1:8501
```

`suunto-local analyze` recalcula les millors marques i `suunto-local reparse`
regenera totes les taules derivades a partir dels SML desats.

`sync` sense `--all` baixa com a màxim 25 entrenaments nous per execució
(`--max-downloads N`). Codis de sortida: `0` correcte o parcial, `4` sessió
caducada, `1` error.

### Sincronització automàtica

```bash
.venv/bin/suunto-local install-systemd              # temporitzador cada 3 h
.venv/bin/suunto-local install-systemd --dashboard  # + tauler permanent
loginctl enable-linger $USER                        # opcional: també amb la sessió tancada
systemctl --user list-timers suunto-local-sync.timer
journalctl --user -u suunto-local-sync.service
```

Per desactivar-la: `systemctl --user disable --now suunto-local-sync.timer`.

**La sessió caduca cap als 30 dies** i no es pot renovar sense la contrasenya.
Quan passa, el servei acaba amb el codi 4, envia una notificació d'escriptori
(com a màxim una cada 24 h) i n'hi ha prou amb tornar a executar `./scripts/login.sh`.
El tauler avisa a partir del dia 25.

## Privadesa i seguretat

- Directoris de dades i configuració amb permisos 0700 i fitxers amb 0600. El
  client es nega a funcionar si `session.json` és llegible per altres usuaris.
- El tauler només escolta a `127.0.0.1` i té la telemetria de Streamlit
  desactivada (`--browser.gatherUsageStats false`).
- El traçat GPS es dibuixa sense cap connexió externa. El mapa amb tessel·les
  d'OpenStreetMap s'ha d'activar explícitament, perquè revela la zona al servidor de tessel·les.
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
