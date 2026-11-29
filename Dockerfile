FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1
ENV PYTHONUNBUFFERED=1

RUN pip install --no-cache-dir "fastapi[standard]" uvicorn sqlalchemy psycopg2-binary pyyaml pytest httpx

COPY app ./app
COPY tests ./tests

EXPOSE 9000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "9000"]
