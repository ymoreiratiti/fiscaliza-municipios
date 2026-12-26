# A versão da imagem precisa ser a mesma do playwright em pyproject.toml.
FROM mcr.microsoft.com/playwright/python:v1.66.1-noble

WORKDIR /app
COPY pyproject.toml ./
COPY fiscaliza ./fiscaliza
RUN pip install --no-cache-dir .
COPY prefeituras.toml ./

ENV HOME=/tmp PYTHONUNBUFFERED=1
ENTRYPOINT ["python", "-m", "fiscaliza"]
CMD ["resumo"]
