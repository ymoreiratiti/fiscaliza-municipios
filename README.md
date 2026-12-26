# fiscaliza-municipios

Coleta dados de transparência de prefeituras, guarda num banco SQLite local e cruza tudo em busca de
inconsistências. O Apache Airflow executa e mostra todas as etapas.

> **Aviso:** os resultados são indícios a verificar, não prova nem acusação. Os dados podem ter erros, atrasos e pessoas
> com o mesmo nome. O projeto é independente, sem vínculo com órgãos públicos, e não oferece garantia nem aconselhamento
> jurídico. Quem usa responde pelo uso e pelo que publicar. Leia o [aviso legal](AVISO.md).

## Ligar e acessar

Com Docker e Docker Compose instalados, na pasta do projeto:

```sh
docker compose up -d --build
```

| Tela | Endereço | Para quê |
| --- | --- | --- |
| Airflow | <http://localhost:8080> | Acompanhar, disparar e repetir as coletas e os cruzamentos |
| Painel | <http://localhost:8000> | Revisar os indícios e gerar o dossiê |

As duas telas usam o mesmo login. O usuário é `admin`, e a senha é criada na primeira vez que o Airflow liga, diferente em
cada instalação. Para ver a senha:

```sh
cat dados/senha.json
```

A saída tem este formato, e a senha é o texto depois dos dois pontos, sem as aspas:

```json
{"admin": "a-senha-aparece-aqui"}
```

Se o arquivo ainda não existe, o Airflow está ligando. Espere um minuto e tente de novo. Se continuar assim, veja o motivo
com `docker compose logs airflow`. Para trocar a senha, apague `dados/senha.json` e rode
`docker compose restart airflow`.

**De outro computador da rede:** por padrão, só o computador onde o programa roda abre as telas. Para liberar na rede de
casa, crie o arquivo `.env` com a linha abaixo, rode `docker compose up -d` e troque `localhost` pelo IP da máquina, como
em `http://192.168.0.10:8080`.

```sh
FISCALIZA_ENDERECO=0.0.0.0
```

Não redirecione essas portas no roteador nem use assim numa rede com estranhos, porque a conexão não é cifrada.

## O que a máquina precisa

- **Memória:** 6 GB. Parado, o conjunto usa cerca de 1 GB. A carga da Receita usa mais 2,2 GB, e a coleta abre um
  navegador.
- **Disco:** 80 GB. A imagem ocupa cerca de 2 GB e a base da Receita, 10 GB. Durante a carga mensal, a base nova e os
  arquivos baixados pedem 45 GB livres.
- **LXC do Proxmox:** ligue `nesting` e `keyctl` em **Opções > Recursos**, sem os quais o Docker não funciona.
- **Pasta `dados/`:** precisa pertencer ao usuário que roda o programa, que é o 1000. Se você instalar como root, rode
  `chown 1000:1000 dados` antes de ligar.

Para atualizar, rode `git pull` e `docker compose up -d --build --remove-orphans`. Para a cópia de segurança, basta a pasta
`dados/`. Ela contém dados pessoais, então guarde num lugar seguro.

## O que já funciona

| Prefeitura | Provedor | Dados |
| --- | --- | --- |
| Canoas/RS | Ábaco | Contratos do ano, com CNPJ e link direto, e folha de servidores do mês |
| Todas | CGU | Empresas e pessoas punidas no país (CEIS e CNEP) |
| Todas | Receita Federal | Empresas, estabelecimentos e sócios de todo o país |

| Regra | O que aponta |
| --- | --- |
| `empresa-punida-contratada` | Contrato que começou enquanto o fornecedor estava proibido de contratar |
| `fornecedores-ligados` | Fornecedores diferentes da mesma prefeitura com o mesmo endereço, telefone ou e-mail na Receita |

O resultado aparece num painel com senha, que roda na sua máquina. Nada é publicado na internet.

## O que o Airflow roda

Tudo o que baixa, grava ou cruza dados é uma tarefa do Airflow, e não há outra forma de executar. As coletas começam
sozinhas na primeira vez e se repetem toda semana.

| DAG | Quando | Etapas |
| --- | --- | --- |
| Uma por prefeitura, como Canoas/RS (4304606) | Segunda, 4h, e quando há base nova da Receita | Contratos, folha, listas de punidos, cadastro dos fornecedores, regras e resumo |
| Base de CNPJ da Receita Federal | Domingo, 1h | Escolhe o mês, baixa cada arquivo, gera a base e a põe em uso |
| Preparar o banco | Sempre que o Airflow liga | Cria o banco ou atualiza as tabelas |

Os horários são de Brasília. Na primeira vez, a prefeitura termina antes da carga da Receita, e a regra
`fornecedores-ligados` ainda não avalia ninguém. Quando a carga acaba, a DAG da prefeitura roda de novo sozinha.

Uma tarefa que falha é tentada de novo sozinha, com espera entre as tentativas, e fica
vermelha se não der certo. Para ver o motivo, clique nela e abra os logs. Para repetir só o que falhou, use **Clear** na
tarefa. Rodar de novo não duplica dados.

**Disparar na hora:** abra a DAG e clique em **Trigger**. O formulário aceita opções, e em branco vale o mais recente:

| DAG | Opção | Efeito |
| --- | --- | --- |
| Prefeitura | Ano dos contratos | Traz os contratos numerados naquele ano |
| Prefeitura | Mês da folha | Traz a folha de servidores daquele mês |
| Prefeitura | Coleta completa | Abre de novo a página de todos os contratos |
| Receita | Mês da base | Carrega aquele mês |
| Receita | Refazer | Gera a base de novo, mesmo com o mês já carregado |

A primeira coleta de um ano de contratos leva de 15 a 20 minutos, porque o programa abre a página de cada um com uma pausa
de um segundo, para não sobrecarregar o portal. A primeira carga da Receita são 8 GB de download, que levam cerca de uma
hora, e a máquina precisa de 45 GB livres durante a carga. Para deixar para depois, desligue essa DAG na tela do Airflow.

O Docker Compose liga três serviços: `airflow`, com a tela, o agendador e o leitor de DAGs; `airflow-banco`, um PostgreSQL
que guarda só o histórico das execuções; e `painel`.

## Onde ficam os dados

Tudo fica em `dados/`, com uma pasta por origem:

| Pasta | O que tem |
| --- | --- |
| `fiscaliza.db` | Banco principal, com o que foi coletado, os indícios e as suas decisões |
| `prefeituras/<código do IBGE>/` | Arquivos originais de cada portal |
| `ceis/` e `cnep/` | Listas de punidos da CGU, como vieram |
| `receita-federal/` | Base de CNPJ, o cadastro dos fornecedores consultados e, durante a carga, os zips |
| `dossies/` | PDFs gerados no painel |

A [documentação dos dados](docs/dados.md) descreve as pastas, os dois bancos e o modelo entidade-relacionamento.

A pasta não vai para o Git, porque contém dados pessoais. Os arquivos originais podem trazer CPF inteiro. No banco, o CPF
entra mascarado, e os sócios já vêm mascarados pela Receita.

## O que muda a cada coleta

O programa baixa a lista atual, compara com o banco e abre só as páginas dos
contratos novos ou alterados. A versão anterior fica guardada em `contrato_versao`, e o que saiu do portal
recebe a data em `contrato.sumiu_em`. A folha do mês é baixada inteira, mas só é regravada se mudou.

Uma mudança que aparece só na página do contrato, como um anexo novo, não é percebida pela lista. Para
conferir todas as páginas, dispare a DAG com **Coleta completa** de tempos em tempos, por exemplo uma vez por mês.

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

## Regras

Cada regra é um arquivo SQL em `fiscaliza/regras/`. As primeiras linhas trazem `titulo`, `fundamento`, `ressalva`, a
`gravidade` e os pesos da nota, e a consulta devolve as colunas descritas em `fiscaliza/cruzar.py`. Para incluir uma
regra, acrescente um arquivo e rode `docker compose up -d --build`. Ela vira uma tarefa a mais na DAG. Se a consulta de
uma regra muda, ela vira outra versão e seus indícios precisam de nova revisão. Mudar só a gravidade ou os pesos refaz as
notas e mantém as revisões.

### Notas de confiança e de relevância

Cada caso tem duas notas, de 0 a 100, e o painel mostra a conta de cada uma. De 70 para cima é alta, e abaixo de 40,
baixa. A fila é ordenada pela multiplicação das duas, com os casos descartados no fim. As notas só ordenam a fila: não são
a chance de haver irregularidade, e não vão para o dossiê.

**Confiança** é o quanto os dados sustentam o indício. Cada regra tem os próprios fatores, e o caso fica com a nota do
indício mais forte que não foi descartado.

**Relevância** é o quanto vale investigar primeiro. A conta é a mesma para todas as regras, em `fiscaliza/notas.py`:

| Parte | Pontos |
| --- | --- |
| Gravidade da regra | 35 para empresa punida, 15 para fornecedores ligados |
| Valor somado dos contratos | 10 com qualquer valor, 20 a partir de R$ 65 mil, 35 a partir de R$ 500 mil, 50 a partir de R$ 5 milhões |
| Outras regras que apontam um fornecedor do caso | 15 por regra, até 30 |

### `empresa-punida-contratada`

| Fator da confiança | Pontos |
| --- | --- |
| Mesmo CNPJ no contrato e na punição | 60 |
| Punição de outra unidade da mesma empresa | 55 |
| Pessoa física com o mesmo nome e a mesma parte visível do CPF | 30 |
| Punição que vale em todo o país ou dada pela própria prefeitura | 35 |
| Suspensão da Lei 8.666 dada por outro órgão, ou punição sem alcance informado | 5 |
| Contrato sem data de início, num ano inteiro coberto pela punição | −60 |

O STJ entende que a suspensão da Lei 8.666 vale em todo o país (REsp 2.211.999), mas o TCU já a limitou ao órgão que puniu.
Punições restritas a outro órgão ou município não entram, porque não impedem o contrato. As listas da CGU
trazem só o que está vigente no dia. Uma punição que terminou antes da primeira coleta não é vista.

### `fornecedores-ligados`

Compara o cadastro dos fornecedores da mesma prefeitura na base da Receita. Matriz e filiais contam como uma empresa só.
Cada par de empresas é um indício. Quanto mais empresas ativas no país usam o mesmo contato, menos ele vale, porque prédio
comercial, coworking e escritório de contabilidade são divididos sem nada de errado:

| Contato igual | Até 3 empresas no país | 4 a 10 | 11 a 50 | Mais de 50 |
| --- | --- | --- | --- | --- |
| E-mail | 40 | 25 | 10 | 0 |
| Telefone | 30 | 15 | 5 | 0 |
| Endereço, com o complemento | 30 | 15 | 5 | 0 |
| Só o prédio | 10 | 5 | 0 | 0 |

- Se o e-mail parece ser de um escritório de contabilidade, a nota perde 25.
- Só o prédio igual, ou só contatos usados por mais de 50 empresas, não gera indício.
- Endereço sem complemento usa a contagem do prédio inteiro. Endereço sem número só é comparado se o complemento localizar,
  como em "KM 5".
- A rua precisa estar escrita igual, fora acentos e maiúsculas. Uma abreviação diferente pode esconder uma ligação.

Dividir um contato não é irregular. O que merece verificação é se as empresas disputaram a mesma licitação ou cotação como
concorrentes, o que os dados coletados ainda não mostram.

## Mexer no código

O ambiente de desenvolvimento usa as mesmas versões da imagem, com Python 3.13:

```sh
pip install -e ".[dev]" -c https://raw.githubusercontent.com/apache/airflow/constraints-3.4.1/constraints-3.13.txt
playwright install chromium
pytest
```

| Pasta | O que tem |
| --- | --- |
| `dags/` | As DAGs: uma por prefeitura, em `dags/prefeituras/`, a da Receita e a que prepara o banco |
| `fiscaliza/` | O trabalho de cada tarefa: conectores, regras, banco e o molde das prefeituras |
| `painel/` | As telas de revisão e o dossiê |

O painel lê as coletas e os cruzamentos no mesmo banco SQLite, e grava só as suas decisões, em tabelas que as DAGs não mudam.

Baixar e gravar são tarefas separadas: a primeira guarda o arquivo original, e a segunda pode ser repetida a partir dele. Para usar
uma mudança, rode `docker compose up -d --build`.

As tabelas são classes do SQLAlchemy em `fiscaliza/modelos.py`, e cada mudança é uma migration do Alembic em
`fiscaliza/migracoes/versions/`, aplicada pela DAG **Preparar o banco**. Para mudar uma tabela, altere a classe, gere a
migration a partir de um banco atualizado e refaça os diagramas:

```sh
alembic upgrade head
alembic revision --autogenerate --rev-id 0007 -m "o que mudou"
python docs/gerar_diagramas.py
```

Leia o arquivo gerado antes de usar. O Alembic não percebe mudanças em views nem em `CHECK`.

## Como incluir uma prefeitura

Cada prefeitura é um arquivo Python em `dags/prefeituras/`, com agenda, histórico e falhas próprios no Airflow. Se o portal
for de um provedor já atendido, copie `dags/prefeituras/canoas_4304606.py` e troque os dados:

```python
"""Cidade Exemplo/RS, portal da Ábaco."""

from fiscaliza.prefeituras import prefeitura_abaco

dag = prefeitura_abaco(
    ibge="0000000",  # código do IBGE, com 7 dígitos
    nome="Cidade Exemplo",
    uf="RS",
    cnpj="00000000000000",  # CNPJ da prefeitura, só números
    url="https://transparencia.exemplo.rs.gov.br/transparencia/servlet/",
    agenda="0 5 * * 1",  # segunda-feira, às 5h de Brasília
)
```

A DAG aparece no Airflow em cerca de um minuto, sem reiniciar nada, e o painel e os cruzamentos passam a incluir a cidade
depois da primeira coleta. Se os nomes das páginas forem outros, informe `pagina_contratos` e `pagina_servidores`.

**Provedor novo:**

1. Crie um módulo em `fiscaliza/coletores/` com as funções descritas em `fiscaliza/coletores/__init__.py`, e inclua-o lá e em
   `fiscaliza/cadastro.py`.
2. Crie a função `prefeitura_<provedor>` em `fiscaliza/prefeituras.py`.
3. Crie um portal simulado em `tests/portais/`. Todos os conectores passam pelos mesmos testes, em
   `tests/test_conectores.py`, e o provedor novo é cobrado assim que entra na lista.

## Licença

[GNU AGPL](LICENSE), versão 3 ou posterior. Você pode usar, mudar e distribuir. Quem distribui uma versão, ou
oferece uma versão modificada como serviço na rede, precisa abrir o código dela com a mesma licença.

Os dados coletados não fazem parte do projeto e não devem ser publicados aqui. Veja o [aviso legal](AVISO.md).
