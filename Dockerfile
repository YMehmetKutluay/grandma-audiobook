FROM python:3.12-slim

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

ENV PYTHONUTF8=1 \
    LANG=C.UTF-8 \
    PIP_NO_CACHE_DIR=1 \
    AUDIOBOOK_OUTPUT=/output

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install ".[dev]"
COPY tests ./tests
COPY tools ./tools

# Books are mounted at /books, results appear in /output.
WORKDIR /work
ENTRYPOINT ["audiobook"]
