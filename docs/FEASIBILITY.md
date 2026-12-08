# Prova de viabilitat: suunto-local sobre suuntool

Estat: **prova completada amb el compte real (2026-12-08). Resultat: satisfactori.**
Aquest document no conté cap dada personal. Els resultats reals del compte es
desen només a `~/.local/share/suunto-local/probe-report.json`.

## 1. Revisió del repositori

- Repositori: <https://github.com/tajchert/suuntool>, commit revisat `4c2ae3d`.
- CLI en Go (~13,8k línies) per a l'API **no oficial** de Suunto/Sports-Tracker,
  la mateixa que fa servir l'app mòbil. Llicència MIT.
- Només es connecta a `api.sports-tracker.com` i `247.sports-tracker.com`. No
  executa processos externs, no desactiva la verificació TLS i no envia telemetria.

## 2. Compilació i instal·lació

- `go vet ./...` net. `go test ./...`: tots els paquets passen.
- Binari estàtic (`CGO_ENABLED=0`, `-trimpath`) compilat des del commit revisat
  i instal·lat a `~/.local/bin/suuntool`. Recomanació: no fer servir
  `go install …@latest`, sinó recompilar sempre des d'un commit revisat.
- `govulncheck`: cap vulnerabilitat abastable des del codi.

## 3. Diagnòstic i connectivitat (proves reals)

| Prova | Resultat |
|---|---|
| `suuntool doctor` (`/v1/servertime`) | OK, desfasament de rellotge ~24 ms |
| Endpoint autenticat sense sessió | exit 4 (`AUTH_EXPIRED`), tal com estava previst |
| `247.sports-tracker.com` sense sessió | HTTP 401 (el servei respon) |
| Login amb compte inexistent | HTTP 403 amb sobre JSON de l'API |
| Login amb signatura falsa (curl) | HTTP 403 **sense cos** |

Les dues respostes 403 són diferents. Això indica que la signatura i el TOTP
de suuntool superen la primera barrera i que la petició arriba fins a la
validació de credencials. És un indici que les claus incrustades encara són
vàlides; la confirmació definitiva arribarà amb el login real.

## 4. Seguretat del mecanisme d'autenticació

**Com funciona.** `POST /v1/login2` envia el correu i la contrasenya per HTTPS
en un formulari. El formulari va signat amb SHA-256 sobre els paràmetres més un
secret extret de l'APK Android (v6.8.13) i acompanyat d'un TOTP derivat amb
PBKDF2 d'un segon secret incrustat i del correu. El servidor retorna una
`sessionkey`, que després s'envia a cada petició a la capçalera `STTAuthorization`.

| # | Observació | Risc | Mitigació a suunto-local |
|---|---|---|---|
| 1 | Els «secrets» identifiquen l'aplicació, no l'usuari; són públics al repositori. El client es fa passar per l'app oficial (User-Agent `com.stt.android.suunto/6008013`). | Possible incompliment dels termes de servei; quan Suunto rota les claus amb una versió nova de l'app, el login deixa de funcionar. | Ús personal, només lectura, peticions espaiades. El sistema avisa en lloc de reintentar. |
| 2 | La contrasenya no passa mai per la línia d'ordres: es llegeix d'un TTY sense eco o de stdin i no es desa. | Baix. | `scripts/login.sh` interactiu; la contrasenya no passa per cap altre procés. |
| 3 | La `sessionkey` és un testimoni de portador de llarga durada (~30 dies segons l'autor) que es desa en clar en un JSON amb permisos 0600, juntament amb el correu i el `userKey`. No té àmbit: dona accés complet al compte, inclosa l'escriptura i l'esborrat. No hi ha testimoni de refresc. | Mitjà: qui obtingui el fitxer controla el compte. | Fitxer en un directori dedicat amb permisos 0700/0600. El codi de suunto-local mai envia peticions d'escriptura. Quan la sessió caduca, es demana un login manual. |
| 4 | Els clients HTTP de Go i de `urllib` reenvien capçaleres personalitzades com `STTAuthorization` quan segueixen una redirecció, fins i tot cap a un altre domini. | Baix (cal una redirecció maliciosa des de Suunto). | Les redireccions es bloquegen al client Python. |
| 5 | En mode no-TTY, `suuntool login` escriu la sessió completa (amb la clau) a stdout. | Pot quedar als registres. | `login.sh` descarta stdout. |
| 6 | `SUUNTOOL_BASE_URL` pot redirigir la contrasenya a qualsevol servidor. | Depèn de la confiança en l'entorn. | No es defineix mai. |
| 7 | El login no calcula el desfasament horari (`OffsetMS = 0`). | Només afecta les escriptures amb TOTP. | No n'hi ha cap. |
| 8 | El servidor MCP permet escriptures si s'activa `--allow-write`. | Un LLM podria modificar el compte. | No es fa servir. |

**Decisió de disseny.** suuntool només s'usa per al **login**, que és l'única
operació que necessita la signatura. Les lectures es fan directament en Python
amb la `sessionkey`, per dues raons:
1. Els tipus Go de `workouts list/get` **descarten els camps desconeguts**, de
   manera que una còpia completa feta amb suuntool perdria informació.
2. Ens permet controlar el ritme, els reintents, la sincronització incremental i
   el bloqueig de redireccions.

## 5. Automatització

- Un temporitzador systemd d'usuari transitori ha executat `suuntool doctor` amb
  èxit (Result=success). El mecanisme funciona.
- `Linger=no`: els temporitzadors d'usuari només funcionen amb la sessió oberta.
  Per sincronitzar també amb la sessió tancada cal
  `loginctl enable-linger $USER` (decisió de l'usuari).
- Límit estructural: com que no hi ha testimoni de refresc, cal tornar a fer
  login manualment quan la sessió caduca (~30 dies). El sincronitzador hi ha de
  respondre amb un avís, no amb errors repetits.

## 6. Dades recuperables (verificat amb el compte real)

Les dades s'han obtingut amb `scripts/probe.py` i proves de paginació addicionals.
Aquí només hi ha característiques tècniques, no valors.

### Entrenaments

| Font | Contingut | Resolució | Profunditat |
|---|---|---|---|
| `GET /v1/workouts` | 57 camps de metadades (temps per zones de FC, TSS, extensions de resum, fitness, intensitat i meteorologia, cadència, altitud mínima i màxima…) | 1 registre per entrenament | **Tot l'historial**, des del primer entrenament sincronitzat |
| `GET /v1/workouts/{key}/sml` | Sèrie temporal JSON: FC, altitud baromètrica, pressió absoluta i a nivell del mar, temperatura, velocitat, velocitat vertical, distància, cadència, potència (si n'hi ha), lat/lon, precisió del GPS (EHPE/EVPE, satèl·lits), bateria, esdeveniments (voltes, pauses) | **1 s** (FC i baròmetre); GPS cada 1–3 s; 10 s en mode d'estalvi | Tot l'historial (comprovat amb els entrenaments més antics) |
| `GET /v1/workout/exportFit/{key}` | FIT vàlid (protocol 2.0): `record`, `lap`, `session`, `event`, `device_info` | Igual que l'SML | Tot l'historial |

Unitats SML: FC i cadència en Hz (×60), temperatura en K, pressió en Pa,
lat/lon en radians, velocitat en m/s.

### Fluxos 24/7 (`247.sports-tracker.com`)

| Flux | Camps | Resolució | Notes |
|---|---|---|---|
| `activity` | `hr` (Hz), `stepCount`, `energyConsumption` (J) | **10 min** | Des de l'inici d'ús del rellotge |
| `recovery` | `balance` (0..1, «recursos»), `stressState` (1–4) | **30 min** | |
| `sleep` | `duration`, `deepSleepDuration` (s), `hrAvg`, `hrMin` (Hz), `quality` (0..1) | 1 per son o migdiada | Hi ha **duplicats idèntics** que cal descartar per timestamp |
| `sleepstages` | — | — | HTTP 204: el Suunto 9 Baro no registra fases del son |

Els timestamps inclouen el desfasament horari local (p. ex. `+02:00`).

### Què no està disponible

- **Intervals R-R / HRV**: no apareixen ni a l'SML ni al FIT (cap missatge `hrv`).
- **SpO2 i fases del son**: el dispositiu no en té.
- `POST /v1/workout/extensions/{key}` retorna HTTP 500, però les extensions ja
  arriben incloses al llistat d'entrenaments.

### Errors i peculiaritats trobats a suuntool o a l'API

1. **`workouts list --stream` només recupera la primera pàgina.** El camp
   `metadata.until` no és cap cursor: és l'hora actual del servidor. La
   paginació correcta és amb `offset` (ordre del més nou al més antic).
2. El llistat i el detall de suuntool descarten 37 dels 57 camps de metadades.
3. `since` filtra per timestamp tant als entrenaments com als fluxos 24/7, de
   manera que la sincronització incremental és viable.

## 7. Conclusió

La viabilitat és **satisfactòria**:
- Còpia completa de tot l'historial a resolució original.
- Sincronització automàtica: el llistat complet de metadades costa ~9 peticions
  (permet detectar canvis i esborrats), més l'SML i el FIT dels entrenaments
  nous i els fluxos 24/7 incrementals.
- Limitacions: dependència d'una API no oficial; login manual cada ~30 dies;
  sense HRV.
