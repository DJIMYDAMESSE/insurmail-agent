FROM python:3.12-slim

WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir .

COPY data ./data

# Utilisateur non root
RUN useradd --create-home agent && mkdir -p output && chown -R agent /app
USER agent

EXPOSE 8000
CMD ["insurmail", "serve", "--host", "0.0.0.0", "--port", "8000"]
