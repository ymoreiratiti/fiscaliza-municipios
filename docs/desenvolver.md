# Desenvolver

## Preparar

Com Python 3.13, instale as mesmas versões da imagem e rode os testes, que não usam a internet:

```sh
pip install -e ".[dev]" -c https://raw.githubusercontent.com/apache/airflow/constraints-3.4.1/constraints-3.13.txt
playwright install chromium
pytest
```

## Onde fica cada coisa

| Pasta | O que tem |
| --- | --- |
| `dags/prefeituras/` | Um arquivo por cidade |
| `dags/nacionais/` | CEIS, CNEP e Receita |
| `fiscaliza/` | O trabalho das tarefas: conectores, regras, banco e os moldes das DAGs |
| `painel/` | Telas de revisão e dossiê |
| `tests/portais/` | Portais simulados, com dados inventados |

As DAGs só definem ordem, agenda e tentativas. Baixar e gravar são tarefas separadas: a primeira guarda o arquivo original, e
a segunda pode ser repetida a partir dele.

O painel lê o mesmo banco e grava só as suas decisões, em tabelas que as DAGs não mudam.

Mudanças em `dags/` valem em um minuto. As outras pedem `docker compose up -d --build`.

## Incluir um provedor

1. Crie um módulo em `fiscaliza/coletores/` com as funções descritas em `fiscaliza/coletores/__init__.py`.
2. Registre-o ali e em `fiscaliza/cadastro.py`.
3. Crie a função `prefeitura_<provedor>` em `fiscaliza/prefeituras.py`.
4. Crie um portal simulado em `tests/portais/`.
5. Rode `pytest tests/test_conectores.py`.

Todos os conectores passam pelos mesmos testes, com a mesma cidade inventada, e precisam entregar os mesmos dados. É o que
garante que um conector novo não quebre os outros.

## Incluir um tribunal de contas

Hoje só o TCE-RS tem conector de licitações. Para outro:

1. Crie um módulo em `fiscaliza/coletores/` que devolva os mesmos campos de `licitacon.py`.
2. Crie uma função como `licitacoes_tce_rs` em `fiscaliza/licitacoes.py`, com a mesma saída `licitacoes_<ibge>`.
3. Crie um site simulado em `tests/portais/` e repita os testes de `tests/test_licitacon.py`.

O PNCP não substitui o tribunal: a API pública dele traz os vencedores de cada item, e não os outros participantes.

## Mudar uma tabela

1. Altere a classe em `fiscaliza/modelos.py`.
2. Gere a migration e refaça os diagramas:

   ```sh
   alembic upgrade head
   alembic revision --autogenerate --rev-id 0008 -m "o que mudou"
   python docs/gerar_diagramas.py
   ```

3. Leia o arquivo gerado. O Alembic não percebe mudanças em views nem em `CHECK`.

A DAG **Preparar o banco** aplica a migration quando o Airflow liga.

## Antes de enviar

O repositório é público. Não inclua nomes apontados em indícios, CPF, dados coletados nem senhas, em código, testes,
commits ou issues.
