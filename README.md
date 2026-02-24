# Learning Insight Loop

Learning Insight Loop è un prototipo web per la scuola italiana, pensato per analizzare verifiche studentesche e trasformare le risposte grezze in azioni didattiche per il docente.

Il repository contiene:

- Una API Django che salva le analisi, estrae la struttura della verifica e genera report.
- Un frontend Vite + React che gestisce caricamento, revisione e consultazione degli insight.
- Fixture di esempio e PDF campione per il flusso dimostrativo.

## Cosa Fa

1. Carica uno o più PDF di verifiche studentesche.
2. Estrae la struttura in una bozza JSON revisionabile.
3. Conferma o modifica la verifica estratta.
4. Avvia la pipeline di analisi.
5. Mostra il livello di comprensione della classe, i cluster di misconcezioni e le azioni suggerite.
6. Esporta un report in formato markdown.

## Struttura Del Progetto

- `backend/` Django project and API.
- `frontend/` React app built with Vite.
- `Prove Studenti/` materiale di esempio usato nel flusso dimostrativo.

## Requisiti

- Python 3.11+
- Node.js 20+
- `npm`

## Configurazione

### 1. Configura le variabili d'ambiente

Copia il file di esempio e modifica i valori necessari:

```bash
cp .env.example backend/.env
```

### 2. Backend

```bash
cd backend
python manage.py migrate
python manage.py runserver 0.0.0.0:8000
```

### 3. Frontend

```bash
cd frontend
npm install
npm run dev
```

## Variabili D'Ambiente

Il backend legge le variabili da `backend/.env`.

- `SECRET_KEY`: chiave segreta Django usata dall'app.
- `DEBUG`: `1` per sviluppo locale, `0` per configurazioni più vicine alla produzione.
- `ALLOWED_HOSTS`: lista di host separati da virgola.
- `FRONTEND_DEV_URL`: URL del frontend in sviluppo locale.
- `BACKEND_URL`: URL del backend usato dal proxy Vite, se impostato.
- `VITE_API_BASE`: base path usato dal client API del frontend in fase di build.
- `OPENAI_API_KEY`: chiave API OpenAI opzionale usata dalla pipeline di analisi.
- `DEMO_FALLBACK_TO_FIXTURE`: impostare a `1` per abilitare il comportamento dimostrativo basato su fixture.

## Flusso Demo

1. Carica un PDF di verifica oppure usa la fixture di esempio.
2. Rivedi la struttura estratta.
3. Avvia il ciclo di analisi.
4. Consulta la dashboard ed esporta il report markdown.

## Note Per Lo Sviluppo Locale

- Il frontend fa proxy di `/api` e `/media` verso il backend durante lo sviluppo.
- Il backend usa SQLite come database predefinito.
- `frontend/package-lock.json` è versionato, quindi le installazioni npm sono riproducibili.

## Note Di Distribuzione

Questo progetto è attualmente pensato per uso locale e dimostrativo. Per una distribuzione reale dovresti:

- Sostituire la secret key di sviluppo e i valori predefiniti degli host.
- Servire il frontend compilato tramite un host statico o un reverse proxy adeguato.
- Usare PostgreSQL o un altro database adatto alla produzione.
- Disattivare il fallback su fixture di demo, salvo necessità specifiche.

## Licenza

MIT. See [LICENSE](LICENSE).
