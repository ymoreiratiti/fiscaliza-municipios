# fiscaliza-municipios

Coleta dados de transparência de prefeituras, guarda num banco SQLite local e prepara o cruzamento em
busca de inconsistências. Um cruzamento aponta **indícios a verificar**, não prova irregularidade.

## O que já funciona

| Prefeitura | Provedor | Dados |
| --- | --- | --- |
| Canoas/RS | Ábaco | Contratos do ano, com CNPJ e link direto, e folha de servidores do mês |
| Todas | CGU | Empresas e pessoas punidas no país (CEIS e CNEP) |

| Regra | O que aponta |
| --- | --- |
| `empresa-punida-contratada` | Contrato que começou enquanto o fornecedor estava proibido de contratar |

O resultado aparece num painel que só abre no seu computador. Nada é publicado na internet.

## Como usar

Com Docker:

```sh
docker compose run --rm app atualizar 4304606
```

`4304606` é o código do IBGE de Canoas. O comando `atualizar` faz tudo na ordem certa: `coletar`, `sancoes`, `cruzar` e
`resumo`. Sem `--ano` e `--mes`, usa o ano mais recente com contratos e o último mês com folha publicada. Se uma etapa
falha, ele para e diz qual. Rodar de novo não duplica dados.

Para revisar os casos, abra o painel e acesse <http://localhost:8000>:

```sh
docker compose up painel
```

Cada etapa também é um comando separado, útil para trazer outros períodos:

```sh
docker compose run --rm app coletar 4304606 --ano 2025 --mes 2025-12
docker compose run --rm app cruzar
```

Em `coletar`, `--ano` traz os contratos numerados naquele ano e `--mes`, a folha de servidores. Use um ou os dois.
A folha sai em segundos. A primeira coleta de um ano de contratos leva cerca de 15 a 20 minutos, porque o programa abre a página
de cada um com uma pausa de um segundo, para não sobrecarregar o portal.

Sem Docker, com Python 3.12 ou mais novo:

```sh
pip install -e ".[dev]"
playwright install chromium
python -m fiscaliza atualizar 4304606
pytest
```

Para deixar rodando num servidor de casa, como uma LXC do Proxmox, veja
[Instalar numa LXC com Debian 13](implantacao/debian/README.md).

Tudo fica em `dados/`: o banco `fiscaliza.db` e os arquivos originais, em
`originais/<código do IBGE>/` para cada prefeitura (Canoas é `4304606`) e `originais/nacional/` para as listas
da CGU. A pasta não vai para o Git, porque
contém dados pessoais. Os arquivos originais podem trazer CPF inteiro. No banco, o CPF entra mascarado.

## Rodar toda semana

Repita o comando `atualizar`. O programa baixa a lista atual, compara com o banco e abre só as páginas dos
contratos novos ou alterados. A versão anterior fica guardada em `contrato_versao`, e o que saiu do portal
recebe a data em `contrato.sumiu_em`. A folha do mês é baixada inteira, mas só é regravada se mudou.

Uma mudança que aparece só na página do contrato, como um anexo novo, não é percebida pela lista. Para
conferir todas as páginas, use `--completo` de tempos em tempos, por exemplo uma vez por mês.

## Fonte de cada informação

Cada registro guarda o link da página onde pode ser conferido (`registro_bruto.url_fonte`), e o arquivo de
origem guarda a data da coleta. Quando a página não abre direto no registro, `consulta` diz quais filtros
preencher. Um indício só entra no dossiê se for aprovado.

## Do indício ao tribunal de contas

1. No painel, abra o caso, confira os links e aprove ou descarte cada indício, anotando o motivo.
2. Gere o dossiê em PDF. Ele traz só os indícios aprovados, com valores, links, ressalvas, uma imagem atual da
   página de cada contrato e o código que identifica cada arquivo coletado. Os PDFs ficam em `dados/dossies/`.
3. Leia o PDF inteiro e envie você mesmo pelo site do órgão. O programa não envia nada.
4. Registre no painel a data, o protocolo e, depois, a resposta.

A página da CGU não é fotografada, porque bloqueia acesso automático. O anexo traz os dados da lista oficial. A
página de contrato com pessoa física também não, porque mostra o CPF inteiro.

O painel não tem senha. Não o exponha na rede nem na internet.

## Regras

Cada regra é um arquivo SQL em `fiscaliza/regras/`. As primeiras linhas trazem `titulo`, `fundamento` e
`ressalva`, e a consulta devolve as colunas descritas em `fiscaliza/cruzar.py`. Para incluir uma regra,
acrescente um arquivo. Se uma regra muda, ela vira outra versão e seus indícios precisam de nova revisão.

A confiança diz o quanto os dados sustentam o indício, não a gravidade dele. Em `empresa-punida-contratada`:

- **alta:** inidoneidade ou punição válida em todo o país, ou aplicada pela própria prefeitura;
- **média:** suspensão da Lei 8.666 dada por outro órgão, ou punição sem alcance informado. O STJ entende que
  a suspensão vale em todo o país (REsp 2.211.999), mas o TCU já a limitou ao órgão que puniu;
- **baixa:** o contrato não informa a data de início, mas a punição cobria o ano inteiro.

Punições restritas a outro órgão ou município não entram, porque não impedem o contrato. As listas da CGU
trazem só o que está vigente no dia. Uma punição que terminou antes da primeira coleta não é vista.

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

Se o portal for de um provedor já atendido, acrescente uma entrada em `prefeituras.toml`, com o código do IBGE. Os nomes das
páginas podem variar. Se for de outro provedor, crie um módulo em `fiscaliza/coletores/` com as funções
descritas em `fiscaliza/coletores/__init__.py`.

## Licença

[GNU AGPL](LICENSE), versão 3 ou posterior. Você pode usar, mudar e distribuir. Quem distribui uma versão, ou
oferece uma versão modificada como serviço na rede, precisa abrir o código dela com a mesma licença.

Os dados coletados não fazem parte do projeto. Não publique aqui a pasta `dados/`, dossiês, nem nomes de empresas ou
pessoas apontadas em indícios, nem mesmo em issues e exemplos.
