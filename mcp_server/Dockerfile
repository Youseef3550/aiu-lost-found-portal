FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /srv

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY server.py .

RUN groupadd --system --gid 10001 mcpapp \
    && useradd --system --uid 10001 --gid mcpapp --home-dir /srv --shell /usr/sbin/nologin mcpapp \
    && chown -R mcpapp:mcpapp /srv

USER mcpapp
EXPOSE 8080

CMD ["uvicorn", "server:app", "--host", "0.0.0.0", "--port", "8080"]
