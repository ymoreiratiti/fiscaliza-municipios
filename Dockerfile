# Uma imagem só, com o Airflow, o programa e o navegador que ele usa.
# Não parte da imagem oficial do Airflow porque os pacotes de sistema dela conflitam com os que o navegador exige.
FROM python:3.13-slim-trixie

WORKDIR /app
COPY pyproject.toml ./
COPY fiscaliza ./fiscaliza
COPY painel ./painel
# As versões testadas pelo Airflow valem para tudo, para o programa rodar no mesmo ambiente que ele.
ARG VERSOES=https://raw.githubusercontent.com/apache/airflow/constraints-3.4.1/constraints-3.13.txt
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/navegador
RUN pip install --no-cache-dir . -c "$VERSOES" \
    && apt-get update && apt-get install -y --no-install-recommends libatomic1 \
    && playwright install --with-deps --only-shell chromium \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -m 1777 /airflow
COPY dags ./dags
COPY implantacao/airflow.sh ./implantacao/

# USER dá um nome a quem roda o Airflow, mesmo quando o número do usuário não existe na imagem.
ENV HOME=/tmp USER=fiscaliza PYTHONUNBUFFERED=1 FISCALIZA_RAIZ=/app \
    AIRFLOW_HOME=/airflow \
    AIRFLOW__CORE__DAGS_FOLDER=/app/dags \
    AIRFLOW__CORE__DAGS_ARE_PAUSED_AT_CREATION=False \
    AIRFLOW__CORE__LOAD_EXAMPLES=False \
    AIRFLOW__CORE__DAG_DISCOVERY_SAFE_MODE=False \
    AIRFLOW__DAG_PROCESSOR__REFRESH_INTERVAL=60 \
    AIRFLOW__CORE__PARALLELISM=4 \
    AIRFLOW__CORE__SIMPLE_AUTH_MANAGER_PASSWORDS_FILE=/app/dados/senha.json \
    AIRFLOW__API__WORKERS=1 \
    AIRFLOW__DAG_PROCESSOR__PARSING_PROCESSES=1
CMD ["bash", "implantacao/airflow.sh"]
