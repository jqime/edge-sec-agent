FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 5000

# Nota: Diseñado como entorno de simulación/QA agnóstico.
CMD ["gunicorn", "--bind", "127.0.0.1:5000", "wsgi:app"]
