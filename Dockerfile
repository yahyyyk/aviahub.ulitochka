FROM python:3.12-slim-bookworm

WORKDIR /app

COPY requirements.txt ./
RUN python -m pip install --no-cache-dir -r requirements.txt

COPY app/ ./app/
COPY assets/ ./assets/
COPY data/ ./data/
COPY docs/ ./docs/
COPY index.html ./

RUN install -d -o 10001 -g 10001 /app/output

USER 10001:10001
EXPOSE 8765

CMD ["python", "-u", "-B", "app/main.py", "serve", "--host", "0.0.0.0", "--port", "8765", "--output-root", "/app/output"]
