# Dados: pastas e bancos

São dois bancos. O `fiscaliza.db` (SQLite) guarda o que foi coletado das prefeituras e da CGU, os indícios e as suas
decisões. O da Receita (DuckDB) é uma cópia nacional, trocada inteira a cada mês. Nada em `dados/` vai para o Git.

## A pasta `dados/`

```text
dados/
├── fiscaliza.db                              banco principal
├── senha.json                                login do Airflow e do painel, criado na primeira vez
├── prefeituras/<código do IBGE>/             arquivos dos portais como vieram, para comprovar a origem
│   ├── contratos-<ano>-coleta<n>.zip         planilha, lista e páginas dos contratos novos ou alterados
│   ├── contratos-pdf-coleta<n>.zip           PDF dos contratos que o tribunal não informa, e o índice
│   └── servidores-<ano-mês>-coleta<n>.xls
├── ceis/                                     empresas e pessoas proibidas de contratar, da CGU
│   └── ceis-<data>-coleta<n>.zip
├── cnep/                                     punições da Lei Anticorrupção, da CGU
│   └── cnep-<data>-coleta<n>.zip
├── licitacon/<código do IBGE>/               licitações do TCE-RS, com participantes e contratos
│   └── licitacoes-<data>-coleta<n>.zip       os dois pacotes do tribunal, como vieram
├── receita-federal/
│   ├── atual.txt                             nome do arquivo em uso
│   ├── cnpj-<ano-mês>-<geração>.duckdb       base de CNPJ
│   ├── historico.duckdb                      o que mudou de um mês para o outro
│   ├── fornecedores/                         cadastro dos fornecedores consultados, para comprovar a origem
│   │   └── <código do IBGE>-<ano-mês>-coleta<n>.json
│   └── zips/<ano-mês>/                       só durante a carga; .part é um download pela metade
└── dossies/<código do IBGE>/
    └── dossie-<n>.pdf
```

- **Não apague** `prefeituras/`, `licitacon/`, `ceis/`, `cnep/` nem `receita-federal/fornecedores/`. O dossiê cita o SHA-256 de cada
  arquivo, que só comprova a origem com o arquivo guardado. Eles podem trazer CPF inteiro.
- **Não apague** `receita-federal/historico.duckdb`. A base nova não traz os meses anteriores.
- **Pode apagar** o resto de `receita-federal/`. A próxima carga refaz.
- O número em `coleta<n>` é o `id` da tabela `coleta`.
- Pastas de versões antigas são reorganizadas sozinhas quando o Airflow liga.

## Banco principal: `fiscaliza.db`

Convenções: dinheiro em centavos, datas em texto no formato AAAA-MM-DD, CNPJ completo e CPF mascarado. As classes estão em
`fiscaliza/modelos.py`, e as mudanças, em `fiscaliza/migracoes/versions/`.

Nos diagramas, o texto na linha é a coluna que faz a ligação. Uma tabela sem colunas está detalhada em outro diagrama.

### Origem

Cada coleta guarda o arquivo baixado, e cada registro aponta para a linha do arquivo e para a página pública onde pode
ser conferido.

<!-- diagrama origem -->

```mermaid
erDiagram
    provedor {
        integer id PK
        text codigo
        text nome
    }
    prefeitura {
        text ibge PK
        text nome
        text uf
        text cnpj
    }
    fonte {
        integer id PK
        text codigo
        text prefeitura_ibge FK
        integer provedor_id FK
        text url_base
        text config_json
    }
    coleta {
        integer id PK
        integer fonte_id FK
        text conjunto
        text periodo
        text inicio
        text fim
        text situacao
        text erro
    }
    arquivo_origem {
        integer id PK
        integer coleta_id FK
        text url
        text caminho
        text sha256
        text baixado_em
    }
    registro_bruto {
        integer id PK
        integer arquivo_id FK
        integer linha
        text dados_json
        text url_fonte
        text consulta
    }
    prefeitura |o--o{ fonte : "prefeitura_ibge"
    provedor |o--o{ fonte : "provedor_id"
    fonte ||--o{ coleta : "fonte_id"
    coleta ||--o{ arquivo_origem : "coleta_id"
    arquivo_origem ||--o{ registro_bruto : "arquivo_id"
```

<!-- fim -->

### Dados padronizados

As tabelas são as mesmas para qualquer provedor. Quando um contrato muda, `registro_id` passa a apontar para o conteúdo
novo, e `contrato_versao` guarda todos. `sancao_versao` e `licitacao_versao` fazem o
mesmo com as punições e as licitações.

`empresa` e `contato` trazem o cadastro dos fornecedores na Receita, copiado da base nacional a cada mês novo.
`contato.busca` é o valor num formato que permite comparar, e `contato.empresas` conta quantas empresas ativas no país usam
o mesmo. Uma `empresa` sem `situacao` é um CNPJ que não está na base.

`socio` traz os sócios e dirigentes desses fornecedores, e `socio.empresas` conta de quantas empresas ativas cada um
participa. `empresa.socios` é quantos a base informa. Se for nulo, o cadastro foi copiado por uma versão antiga do programa, e
a próxima execução busca de novo.

<!-- diagrama dados -->

```mermaid
erDiagram
    pessoa {
        integer id PK
        text tipo
        text documento
        text nome
        text nome_busca
    }
    sancao {
        integer id PK
        integer pessoa_id FK
        text lista
        text codigo
        text tipo
        text abrangencia
        text fundamento
        text orgao
        text orgao_uf
        text orgao_esfera
        text inicio
        text fim
        integer ultima_coleta_id FK
        text sumiu_em
        integer registro_id FK
    }
    sancao_versao {
        integer sancao_id PK, FK
        integer registro_id PK, FK
        integer coleta_id FK
    }
    contrato {
        integer id PK
        text prefeitura_ibge FK
        integer fonte_id FK
        text chave_fonte
        text numero
        integer licitacao_id FK
        integer fornecedor_id FK
        text objeto
        text ramo
        text inicio
        text fim
        integer valor_centavos
        text situacao
        integer ultima_coleta_id FK
        text sumiu_em
        integer registro_id FK
    }
    contrato_versao {
        integer contrato_id PK, FK
        integer registro_id PK, FK
        integer coleta_id FK
    }
    servidor_mes {
        integer id PK
        text prefeitura_ibge FK
        integer fonte_id FK
        text mes
        text nome
        text nome_busca
        integer pessoa_id FK
        text cargo
        text tipo
        text lotacao
        integer basico_centavos
        integer bruto_centavos
        integer liquido_centavos
        integer registro_id FK
    }
    empresa {
        integer pessoa_id PK, FK
        text abertura
        text situacao
        text cnae
        text referencia
        integer socios
        integer registro_id FK
    }
    contato {
        integer empresa_id PK, FK
        text tipo PK
        text busca PK
        text texto
        integer empresas
    }
    socio {
        integer empresa_id PK, FK
        text busca PK
        text tipo
        text nome
        text documento
        text qualificacao
        text entrada
        integer empresas
        text sobrenome
        integer sobrenome_socios
    }
    pessoa ||--o{ sancao : "pessoa_id"
    coleta ||--o{ sancao : "ultima_coleta_id"
    registro_bruto ||--o{ sancao : "registro_id"
    sancao ||--o{ sancao_versao : "sancao_id"
    registro_bruto ||--o{ sancao_versao : "registro_id"
    coleta ||--o{ sancao_versao : "coleta_id"
    prefeitura ||--o{ contrato : "prefeitura_ibge"
    fonte ||--o{ contrato : "fonte_id"
    licitacao |o--o{ contrato : "licitacao_id"
    pessoa |o--o{ contrato : "fornecedor_id"
    coleta ||--o{ contrato : "ultima_coleta_id"
    registro_bruto ||--o{ contrato : "registro_id"
    contrato ||--o{ contrato_versao : "contrato_id"
    registro_bruto ||--o{ contrato_versao : "registro_id"
    coleta ||--o{ contrato_versao : "coleta_id"
    prefeitura ||--o{ servidor_mes : "prefeitura_ibge"
    fonte ||--o{ servidor_mes : "fonte_id"
    pessoa |o--o{ servidor_mes : "pessoa_id"
    registro_bruto ||--o{ servidor_mes : "registro_id"
    pessoa ||--o| empresa : "pessoa_id"
    registro_bruto ||--o{ empresa : "registro_id"
    empresa ||--o{ contato : "empresa_id"
    empresa ||--o{ socio : "empresa_id"
```

<!-- fim -->

### Licitações

`licitacao` também guarda dispensa, inexigibilidade e credenciamento. `competitiva` é 1 quando os participantes disputam entre
si. `proposta.lote` é o lote, o item ou `global`, quando a licitação é julgada inteira. `contrato.licitacao_id` liga o
contrato do portal à licitação de onde saiu.

Quando o tribunal não tem a licitação, há uma linha com o que foi lido no PDF do contrato. A `chave_fonte` começa por `pdf-`, a
fonte é o portal, e o trecho fica em `registro_bruto`. Sem `modalidade`, o PDF foi lido e não trouxe o tipo.

<!-- diagrama licitacoes -->

```mermaid
erDiagram
    licitacao {
        integer id PK
        text prefeitura_ibge FK
        integer fonte_id FK
        text chave_fonte
        text numero
        text modalidade
        integer competitiva
        text amparo
        text objeto
        text ramo
        text data
        integer valor_centavos
        integer ultima_coleta_id FK
        text sumiu_em
        integer registro_id FK
    }
    licitacao_versao {
        integer licitacao_id PK, FK
        integer registro_id PK, FK
        integer coleta_id FK
    }
    participante {
        integer licitacao_id PK, FK
        integer pessoa_id PK, FK
        integer venceu
        text habilitacao
    }
    proposta {
        integer licitacao_id PK, FK
        integer pessoa_id PK, FK
        text lote PK
        integer valor_centavos
        integer venceu
    }
    prefeitura ||--o{ licitacao : "prefeitura_ibge"
    fonte ||--o{ licitacao : "fonte_id"
    coleta ||--o{ licitacao : "ultima_coleta_id"
    registro_bruto ||--o{ licitacao : "registro_id"
    licitacao ||--o{ licitacao_versao : "licitacao_id"
    registro_bruto ||--o{ licitacao_versao : "registro_id"
    coleta ||--o{ licitacao_versao : "coleta_id"
    licitacao ||--o{ participante : "licitacao_id"
    pessoa ||--o{ participante : "pessoa_id"
    licitacao ||--o{ proposta : "licitacao_id"
    pessoa ||--o{ proposta : "pessoa_id"
```

<!-- fim -->

### Regras, indícios e dossiês

Uma regra gera indícios, e cada indício aponta os registros que o sustentam em `evidencia`. A nota de confiança fica em
`confianca`, e a conta dela, em `confianca_json`. A de relevância é do caso e é calculada na hora de mostrar, porque
depende das outras regras e do que você descartou. Vale a revisão mais recente.
O dossiê leva só os aprovados.

<!-- diagrama indicios -->

```mermaid
erDiagram
    regra {
        integer id PK
        text codigo
        integer versao
        text titulo
        text fundamento
        text ressalva
        integer gravidade
        text sql_sha256
        integer ativa
    }
    execucao {
        integer id PK
        integer regra_id FK
        text prefeitura_ibge FK
        text inicio
        text fim
        integer achados
        integer nao_avaliados
    }
    indicio {
        integer id PK
        integer regra_id FK
        text chave
        text prefeitura_ibge FK
        integer pessoa_id FK
        text resumo
        integer valor_centavos
        integer confianca
        text confianca_json
        integer primeira_execucao_id FK
        integer ultima_execucao_id FK
    }
    evidencia {
        integer indicio_id PK, FK
        integer registro_id PK, FK
    }
    revisao {
        integer id PK
        integer indicio_id FK
        text data
        text decisao
        text motivo
    }
    dossie {
        integer id PK
        text regra_codigo
        text prefeitura_ibge FK
        integer pessoa_id FK
        text criado_em
        text caminho
        text sha256
    }
    dossie_indicio {
        integer dossie_id PK, FK
        integer indicio_id PK, FK
    }
    envio {
        integer dossie_id PK, FK
        text orgao
        text enviado_em
        text protocolo
        text respondido_em
        text resposta
    }
    regra ||--o{ execucao : "regra_id"
    prefeitura |o--o{ execucao : "prefeitura_ibge"
    regra ||--o{ indicio : "regra_id"
    prefeitura ||--o{ indicio : "prefeitura_ibge"
    pessoa |o--o{ indicio : "pessoa_id"
    execucao ||--o{ indicio : "primeira_execucao_id"
    execucao ||--o{ indicio : "ultima_execucao_id"
    indicio ||--o{ evidencia : "indicio_id"
    registro_bruto ||--o{ evidencia : "registro_id"
    indicio ||--o{ revisao : "indicio_id"
    prefeitura ||--o{ dossie : "prefeitura_ibge"
    pessoa ||--o{ dossie : "pessoa_id"
    dossie ||--o{ dossie_indicio : "dossie_id"
    indicio ||--o{ dossie_indicio : "indicio_id"
    dossie ||--o| envio : "dossie_id"
```

<!-- fim -->

Duas views ajudam nas consultas: `indicio_fonte` junta cada indício aos links e arquivos de origem, e
`indicio_publicavel` traz só os aprovados, ainda válidos e com fonte. Apesar do nome, nada é publicado.

### Previstas, ainda vazias

Já existem no banco, mas nenhum coletor as preenche.

<!-- diagrama previstas -->

```mermaid
erDiagram
    aditivo {
        integer id PK
        integer contrato_id FK
        text data
        text tipo
        integer valor_centavos
        text novo_fim
        integer registro_id FK
    }
    despesa {
        integer id PK
        text prefeitura_ibge FK
        integer fonte_id FK
        text empenho
        text fase
        text data
        text orgao
        integer credor_id FK
        integer contrato_id FK
        integer valor_centavos
        integer registro_id FK
    }
    identificacao {
        integer id PK
        integer de_pessoa_id FK
        integer para_pessoa_id FK
        text metodo
        text confianca
        integer revisado
    }
    parametro {
        text codigo PK
        text inicio PK
        text fim
        integer valor
        text fundamento
    }
    contrato ||--o{ aditivo : "contrato_id"
    registro_bruto |o--o{ aditivo : "registro_id"
    prefeitura ||--o{ despesa : "prefeitura_ibge"
    fonte ||--o{ despesa : "fonte_id"
    pessoa |o--o{ despesa : "credor_id"
    contrato |o--o{ despesa : "contrato_id"
    registro_bruto ||--o{ despesa : "registro_id"
    pessoa ||--o{ identificacao : "de_pessoa_id"
    pessoa ||--o{ identificacao : "para_pessoa_id"
```

<!-- fim -->

## Base da Receita: DuckDB

Fica num arquivo à parte porque tem mais de 200 milhões de linhas e é trocada inteira a cada mês. Não há ligação física
com o `fiscaliza.db`: o caminho entre os dois é o CNPJ, comparando os 8 primeiros caracteres de `pessoa.documento` com
`cnpj_basico`.

- O CNPJ completo é `cnpj_basico || cnpj_ordem || cnpj_dv`, em `estabelecimentos`.
- `socios.documento` traz o CPF mascarado ou, se o sócio for empresa, só os 8 primeiros caracteres do CNPJ dela.
- `municipio` é o código da Receita, não o do IBGE.
- MEI e empresário individual não têm linha em `socios`. O dono aparece só na razão social.
- `socios_por_nome` repete os sócios ordenados por nome, sem acento, para a busca ser rápida.
- `carga` diz o mês e a fonte da base. `arquivos` diz quantas linhas vieram de cada zip.
- O DuckDB não declara chaves. As linhas do diagrama são as ligações usadas nas consultas, e alguns códigos não têm
  descrição nas tabelas da Receita.

<!-- diagrama receita -->

```mermaid
erDiagram
    arquivos {
        varchar nome
        bigint tamanho
        varchar modificado
        bigint linhas
        bigint rejeitadas
    }
    carga {
        varchar referencia
        varchar fonte
        timestamp gerada_em
    }
    cnaes {
        varchar codigo
        varchar descricao
    }
    empresas {
        varchar cnpj_basico
        varchar razao_social
        varchar natureza_juridica
        varchar qualificacao_responsavel
        decimal capital_social
        varchar porte
        varchar ente_federativo
    }
    estabelecimentos {
        varchar cnpj_basico
        varchar cnpj_ordem
        varchar cnpj_dv
        varchar matriz_filial
        varchar nome_fantasia
        varchar situacao
        date data_situacao
        varchar motivo_situacao
        varchar cidade_exterior
        varchar pais
        date data_inicio
        varchar cnae_principal
        varchar cnaes_secundarios
        varchar tipo_logradouro
        varchar logradouro
        varchar numero
        varchar complemento
        varchar bairro
        varchar cep
        varchar uf
        varchar municipio
        varchar ddd1
        varchar telefone1
        varchar ddd2
        varchar telefone2
        varchar ddd_fax
        varchar fax
        varchar email
        varchar situacao_especial
        date data_situacao_especial
    }
    linhas_rejeitadas {
        varchar arquivo
        bigint linha
        varchar erro
    }
    motivos {
        varchar codigo
        varchar descricao
    }
    municipios {
        varchar codigo
        varchar descricao
    }
    naturezas {
        varchar codigo
        varchar descricao
    }
    paises {
        varchar codigo
        varchar descricao
    }
    qualificacoes {
        varchar codigo
        varchar descricao
    }
    simples {
        varchar cnpj_basico
        varchar opcao_simples
        date data_opcao_simples
        date data_exclusao_simples
        varchar opcao_mei
        date data_opcao_mei
        date data_exclusao_mei
    }
    socios {
        varchar cnpj_basico
        varchar tipo
        varchar nome
        varchar documento
        varchar qualificacao
        date data_entrada
        varchar pais
        varchar representante_cpf
        varchar representante_nome
        varchar representante_qualificacao
        varchar faixa_etaria
    }
    socios_por_nome {
        varchar nome_busca
        varchar documento
        varchar cnpj_basico
        varchar qualificacao
        date data_entrada
    }
    empresas ||--|{ estabelecimentos : "cnpj_basico"
    empresas ||--o{ socios : "cnpj_basico"
    empresas ||--o| simples : "cnpj_basico"
    empresas ||--o{ socios_por_nome : "cnpj_basico"
    naturezas ||--o{ empresas : "natureza_juridica"
    qualificacoes ||--o{ empresas : "qualificacao_responsavel"
    qualificacoes ||--o{ socios : "qualificacao"
    cnaes ||--o{ estabelecimentos : "cnae_principal"
    motivos |o--o{ estabelecimentos : "motivo_situacao"
    municipios |o--o{ estabelecimentos : "municipio"
    paises |o--o{ estabelecimentos : "pais"
    paises |o--o{ socios : "pais"
    arquivos ||--o{ linhas_rejeitadas : "arquivo"
```

<!-- fim -->

## Histórico da Receita: `historico.duckdb`

Antes de trocar a base, a carga compara os dois meses e guarda só as diferenças. A primeira carga é o ponto de partida, e o
histórico começa na segunda. Empresa nova não conta como mudança.

| Tabela | O que guarda |
| --- | --- |
| `mudancas` | Uma linha por campo alterado: `mes`, `cnpj`, `campo`, `antes` e `depois` |
| `socios` | Uma linha por sócio que entrou ou saiu: `mes`, `cnpj_basico`, `movimento`, `nome`, `documento` e `qualificacao` |
| `comparacoes` | Os meses comparados e quando |

- Os campos são `nome`, `natureza`, `capital`, `nome_fantasia`, `situacao`, `atividade`, `atividades_secundarias`, `endereco`,
  `telefone` e `email`. Nos três primeiros, `cnpj` traz só os 8 primeiros caracteres.
- Situação, atividade, natureza, município e qualificação são os códigos da Receita.
- `mes` é o mês da base em que a mudança apareceu, não o dia em que ela aconteceu.
- Um sócio que muda de qualificação aparece como saída e entrada.

## Atualizar esta página

Depois de mudar uma tabela, rode `python docs/gerar_diagramas.py`. Um teste avisa se os diagramas ficarem diferentes do
código.
