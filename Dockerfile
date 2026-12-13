FROM python:3.11-slim AS runtime
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 TEIP_DATA_DIR=/data
WORKDIR /app
RUN useradd --create-home energy && mkdir /data && chown energy /data && apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-fra tesseract-ocr-ara \
    && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
RUN --mount=type=secret,id=pip_ca,target=/run/secrets/pip_ca if [ -f /run/secrets/pip_ca ]; then export PIP_CERT=/run/secrets/pip_ca; fi; python -m pip install --no-cache-dir -r requirements.txt
RUN --mount=type=bind,target=/src cp -r /src/backend /src/frontend /src/main.py /src/run_app.py ./ && chmod -R a+rX /app
USER energy
EXPOSE 8765
CMD ["python","run_app.py","--host","0.0.0.0"]

FROM runtime AS test
USER root
COPY requirements-test.txt .
RUN --mount=type=secret,id=pip_ca,target=/run/secrets/pip_ca if [ -f /run/secrets/pip_ca ]; then export PIP_CERT=/run/secrets/pip_ca; fi; python -m pip install --no-cache-dir -r requirements-test.txt
COPY --chown=energy tests tests
USER energy
CMD ["python","-m","pytest","-p","no:cacheprovider","-q"]

FROM runtime AS app
