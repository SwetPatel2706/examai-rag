FROM python:3.14-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 HF_HOME=/opt/models
WORKDIR /srv

# The CPU build of torch: the default Linux wheel brings gigabytes of CUDA.
COPY requirements.txt .
RUN pip install --no-cache-dir --extra-index-url https://download.pytorch.org/whl/cpu \
        "torch==$(sed -n 's/^torch==//p' requirements.txt)+cpu" -r requirements.txt

# Bake the embedding model in, so a cold start neither waits for the download
# nor depends on it.
RUN python -c "from sentence_transformers import SentenceTransformer; SentenceTransformer('all-MiniLM-L6-v2')"
ENV HF_HUB_OFFLINE=1

COPY . .
RUN useradd --system app
USER app

# The host's proxy is the only way in, so its forwarded client address is
# trusted; without it all users would share one login rate limit.
# One worker: rate limits and ingestion locks live in process memory.
EXPOSE 8000
CMD ["sh", "-c", "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips '*'"]
