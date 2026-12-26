# fiscaliza-municipios

Coleta dados de transparência de prefeituras, guarda num banco SQLite local e prepara o cruzamento em
busca de inconsistências. Um cruzamento aponta **indícios a verificar**, não prova irregularidade.

## O que já funciona

| Prefeitura | Provedor | Dados |
| --- | --- | --- |
| Canoas/RS | Ábaco | Contratos do ano, com CNPJ e link direto, e folha de servidores do mês |

As regras de cruzamento e o site ainda não foram feitos. O banco já tem as tabelas para eles.

## Como usar

Com Docker:

```sh
docker compose run --rm app coletar canoas --ano 2026 --mes 2026-10
docker compose run --rm app resumo
```

`--ano` traz os contratos numerados naquele ano e `--mes`, a folha de servidores. Use um ou os dois.
A folha sai em segundos. A primeira coleta de um ano de contratos leva cerca de 15 a 20 minutos, porque o programa abre a página
de cada um com uma pausa de um segundo, para não sobrecarregar o portal.

Sem Docker, com Python 3.12 ou mais novo:

```sh
pip install -e ".[dev]"
playwright install chromium
python -m fiscaliza coletar canoas --ano 2026
pytest
```

Tudo fica em `dados/`: o banco `fiscaliza.db` e os arquivos originais. A pasta não vai para o Git, porque
contém dados pessoais. Os arquivos originais podem trazer CPF inteiro. No banco, o CPF entra mascarado.

## Rodar toda semana

Repita o mesmo comando. O programa baixa a lista atual, compara com o banco e abre só as páginas dos
contratos novos ou alterados. A versão anterior fica guardada em `contrato_versao`, e o que saiu do portal
recebe a data em `contrato.sumiu_em`. A folha do mês é baixada inteira, mas só é regravada se mudou.

Uma mudança que aparece só na página do contrato, como um anexo novo, não é percebida pela lista. Para
conferir todas as páginas, use `--completo` de tempos em tempos, por exemplo uma vez por mês.

## Fonte de cada informação

Cada registro guarda o link da página onde pode ser conferido (`registro_bruto.url_fonte`), e o arquivo de
origem guarda a data da coleta. Quando a página não abre direto no registro, `consulta` diz quais filtros
preencher. Um indício só chega ao site se for aprovado e tiver ao menos uma fonte.

## Mudar o banco

As tabelas são classes do SQLAlchemy em `fiscaliza/modelos.py`, e cada mudança é uma migration do Alembic
em `fiscaliza/migracoes/versions/`. O programa aplica as migrations pendentes sempre que abre o banco.

Para mudar uma tabela, altere a classe e gere a migration a partir de um banco atualizado:

```sh
python -m fiscaliza resumo
alembic revision --autogenerate --rev-id 0002 -m "o que mudou"
```

Leia o arquivo gerado antes de usar. O Alembic não percebe mudanças em views nem em `CHECK`.

## Como incluir uma prefeitura

Se o portal for de um provedor já atendido, acrescente uma entrada em `prefeituras.toml`. Os nomes das
páginas podem variar. Se for de outro provedor, crie um módulo em `fiscaliza/coletores/` com as funções
descritas em `fiscaliza/coletores/__init__.py`.
