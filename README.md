# Dashboard
## Setup

### 1. Install dependencies
```bash
pip install -r requirements.txt
```

### 2. Download & build frontend assets (one-time)
```bash
bash scripts/download_assets.sh
```
This downloads Lucide icons, Plus Jakarta Sans, JetBrains Mono, and builds the
Tailwind CSS bundle. Without this step the app will load but look unstyled.

### 3. Run locally
```bash
docker-compose up
```
Or without Docker:
```bash
flask --app personalhq db upgrade
flask --app personalhq run
```

### 4. Run the tests
```bash
python -m pytest
```
They use a throwaway SQLite file. To run them on Postgres, set `TEST_DATABASE_URL` to an
empty database. The tables in it are dropped after every test.
