FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir '.[homing]'

USER 65534:65534

EXPOSE 8890 8891 8892 8893

ENTRYPOINT ["ptz-bridge"]
CMD ["serve", "-c", "/config/config.yaml"]
