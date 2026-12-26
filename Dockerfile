# A versão da imagem precisa ser a mesma do playwright em pyproject.toml.
FROM mcr.microsoft.com/playwright/python:v1.66.1-noble

# O Airflow fica num ambiente separado, porque exige outra versão do SQLAlchemy.
ARG AIRFLOW=3.4.1
RUN virtualenv -q /opt/airflow \
    && /opt/airflow/bin/pip install --no-cache-dir "apache-airflow[postgres]==$AIRFLOW" \
       -c "https://raw.githubusercontent.com/apache/airflow/constraints-$AIRFLOW/constraints-3.12.txt" \
    && ln -s /opt/airflow/bin/airflow /usr/local/bin/airflow \
    && mkdir -m 1777 /airflow

WORKDIR /app
COPY pyproject.toml ./
COPY fiscaliza ./fiscaliza
RUN pip install --no-cache-dir .
COPY dags ./dags
COPY prefeituras.toml ./

# USER dá um nome a quem roda o Airflow, mesmo quando o número do usuário não existe na imagem.
ENV HOME=/tmp USER=fiscaliza PYTHONUNBUFFERED=1 FISCALIZA_PYTHON=/usr/bin/python3
ENTRYPOINT ["python3", "-m", "fiscaliza"]
CMD ["resumo"]
