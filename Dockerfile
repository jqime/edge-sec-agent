FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY src/ src/
COPY scripts/sec-agent scripts/sec-agent
COPY wsgi.py pyproject.toml ./
RUN chmod 755 scripts/sec-agent && mkdir data reports && chown 65534:65534 data reports
ENV HOME=/tmp
USER 65534:65534

EXPOSE 5000

# Nota: Diseñado como entorno de simulación/QA agnóstico.
CMD ["gunicorn", "--bind", "127.0.0.1:5000", "wsgi:app"]
