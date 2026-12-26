FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    RAFIQ_DB=/data/rafiq.db \
    PORT=8765

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

# Only the app files — never the local database, keys, logs or the Flutter prototype.
COPY server.py memory.py db.py llm.py prompts.py safety.py assessments.py guides.py report.py auth.py ./
COPY migrate_to_pg.py run_report_task.py wsgi.py ./
COPY index.html login.html guest.html ./

EXPOSE 8765

# /data must be a persistent volume (or bind mount) so the SQLite database survives restarts.
CMD ["sh", "-c", "uvicorn server:app --host 0.0.0.0 --port ${PORT:-8765} --proxy-headers --forwarded-allow-ips='*'"]
