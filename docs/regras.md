# Regras e dossiê

## O que é verificado

| Regra | O que aponta |
| --- | --- |
| `empresa-punida-contratada` | Contrato que começou enquanto o fornecedor estava proibido de contratar |
| `fornecedores-ligados` | Fornecedores diferentes da mesma prefeitura com sócio, endereço, telefone ou e-mail em comum na Receita |
| `ligados-na-mesma-licitacao` | Empresas ligadas por sócio ou contato que participaram da mesma licitação |

## Do indício ao tribunal de contas

1. No painel, abra o caso, confira os links e aprove ou descarte cada indício, anotando o motivo.
2. Gere o dossiê. Ele traz só os aprovados, com valores, links, ressalvas, uma imagem da página de cada contrato e o código
   que identifica cada arquivo coletado.
3. Leia o PDF inteiro e envie você mesmo pelo site do órgão.
4. Registre no painel a data, o protocolo e, depois, a resposta.

Duas páginas ficam sem imagem: a da CGU, que bloqueia acesso automático, e a de contrato com pessoa física, que mostra o
CPF inteiro.

Todo registro guarda o link de onde pode ser conferido. Quando a página não abre direto nele, o painel diz quais filtros
preencher.

## As duas notas

Cada caso tem duas notas, de 0 a 100, e o painel mostra a conta. De 70 para cima é alta, e abaixo de 40, baixa. A fila segue a
multiplicação das duas, com os casos descartados no fim.

**As notas só ordenam a fila.** Não são a chance de haver irregularidade e não vão para o dossiê.

- **Confiança:** o quanto os dados sustentam o indício. Os fatores são de cada regra, e vale o indício mais forte que não foi
  descartado.
- **Relevância:** o quanto vale investigar primeiro. A conta é a mesma para todas as regras, em `fiscaliza/notas.py`:

| Parte da relevância | Pontos |
| --- | --- |
| Gravidade da regra | 35 para empresa punida, 30 para ligadas na mesma licitação, 15 para fornecedores ligados |
| Valor somado dos contratos, ou do que as empresas venceram na licitação | 10 com qualquer valor, 20 a partir de R$ 65 mil, 35 a partir de R$ 500 mil, 50 a partir de R$ 5 milhões |
| Outras regras que apontam um fornecedor do caso | 15 por regra, até 30 |
| Fornecedores ligados em que nenhum contrato veio de disputa | −30 |

## Tipo de contratação

O painel e o dossiê mostram de onde veio cada contrato, com o link da licitação no tribunal de contas. Quando
o tribunal não tem a licitação, o programa baixa o PDF do contrato e procura o tipo na abertura, por expressões fixas, sem
IA. Nesse caso, a tela mostra o trecho lido e o link leva à página do contrato: confira antes de usar.

"Não informado" quer dizer que nenhum dos dois trouxe o tipo. O motivo aparece ao lado: o PDF é uma imagem, ou a abertura não
diz o tipo ou diz dois que não combinam. O tipo que só o PDF informa pode ser menos exato: uma dispensa eletrônica às vezes
aparece só como "Dispensa", e por isso conta como não informada na disputa.

A ligação exige o mesmo número, ano e contratado. Em consórcio, ou quando o portal não informa o fornecedor, vale o mesmo
objeto no lugar do contratado. "De outro órgão" é a licitação feita por um consórcio público ou outra prefeitura, e usada por
esta: o tribunal informa só o tipo e o número dela, sem os participantes.

- **Com disputa:** pregão, concorrência, tomada de preços, convite, leilão e dispensa eletrônica.
- **Sem disputa:** credenciamento, chamamento público, inexigibilidade, dispensa comum e adesão a ata.

Em fornecedores ligados, a relevância só cai quando todos os contratos do caso são sem disputa. Basta um com disputa ou não
informado para ela não mudar. A confiança não muda, porque a ligação entre as empresas continua certa.

## Empresa punida contratada

| Fator da confiança | Pontos |
| --- | --- |
| Mesmo CNPJ no contrato e na punição | 60 |
| Punição de outra unidade da mesma empresa | 55 |
| Pessoa física com o mesmo nome e a mesma parte visível do CPF | 30 |
| Punição que vale em todo o país ou dada pela própria prefeitura | 35 |
| Suspensão da Lei 8.666 dada por outro órgão, ou punição sem alcance informado | 5 |
| Suspensão da Lei 8.666 que o próprio registro limita ao órgão ou ao ente que puniu | −25 |
| Contrato sem data de início, num ano inteiro coberto pela punição | −60 |

- O STJ entende que a suspensão da Lei 8.666 vale em todo o país (REsp 2.211.999), mas o TCU já a limitou ao órgão que puniu.
  Por isso a suspensão limitada pelo próprio registro continua na fila, mas com nota baixa.
- O painel mostra onde cada punição vale, a base legal, as observações da CGU e um aviso se o prazo passa do máximo da lei:
  2 anos na suspensão das Leis 8.666 e 13.303, 3 no impedimento da 14.133, 5 no da 10.520 e 6 na inidoneidade da 14.133.
- Punições restritas a outro órgão ou município não entram, porque não impedem o contrato.
- Uma punição que terminou antes da primeira carga não é vista, porque a CGU publica só as que estão em vigor.

## Fornecedores ligados

Compara o cadastro dos fornecedores da mesma prefeitura na Receita. Cada par de empresas é um indício, e matriz e filiais
contam como uma só. Um sócio em comum basta para gerar o indício, mesmo sem contato igual.

| Vínculo entre as empresas | Pontos |
| --- | --- |
| Uma é sócia da outra | 70 |
| Mesmo sócio nas duas, pessoa ou empresa | 60 |
| Mesma pessoa nas duas, mas em ao menos uma só como administrador, diretor ou presidente | 40 |
| Mesmo sócio ou dirigente, que participa de mais de 50 empresas ativas | 25 |
| Sócios diferentes com o mesmo sobrenome, pouco comum no país | 10 |

- Vale só o vínculo mais forte do par, somado aos contatos iguais. O painel lista todos os sócios e marca os que estão nas duas.
- A Receita publica o nome e os 6 números do meio do CPF. A regra exige os dois iguais. O sócio empresa é comparado pelo CNPJ.
- O sobrenome só reforça um par que já tem contato igual e não tem sócio em comum. Não vai para o dossiê, porque não prova
  parentesco. Pouco comum é ter até 10 mil registros de sócio no país, o que deixa de fora Silva, Santos e parecidos.
- Consórcio e empresa que faz parte dele não contam como ligados, porque ele existe para somar empresas.
- MEI e empresário individual não têm sócios na base, então o dono deles não é comparado.
- O quadro é o do mês da base. Quem já saiu da empresa não aparece.

Quanto mais empresas ativas no país usam o mesmo contato, menos ele vale. Prédio comercial, coworking e escritório de
contabilidade são divididos sem nada de errado.

| Contato igual | Até 3 empresas no país | 4 a 10 | 11 a 50 | Mais de 50 |
| --- | --- | --- | --- | --- |
| E-mail | 40 | 25 | 10 | 0 |
| Telefone | 30 | 15 | 5 | 0 |
| Endereço, com o complemento | 30 | 15 | 5 | 0 |
| Só o prédio | 10 | 5 | 0 | 0 |

- E-mail que parece de escritório de contabilidade tira 25 pontos.
- Só o prédio igual, ou só contatos usados por mais de 50 empresas, não gera indício.
- Endereço sem complemento usa a contagem do prédio inteiro. Sem número, só é comparado se o complemento localizar, como em
  "KM 5".
- A rua precisa estar escrita igual, fora acentos e maiúsculas. Uma abreviação diferente pode esconder uma ligação.

Ter o mesmo dono ou dividir um contato não é irregular. O que merece verificação é se as empresas disputaram a mesma
licitação como concorrentes, e disso cuida a próxima regra.

## Ligadas na mesma licitação

Compara todos os participantes de cada licitação, tenham vencido ou não. Cada par em cada licitação é um indício.

Sócios e contatos têm os mesmos pesos da regra anterior. A eles se soma o que as duas disputaram:

| O que as duas disputaram | Pontos |
| --- | --- |
| O mesmo lote ou item, ou uma licitação sem lotes | 20 |
| Não se sabe, porque a fonte não traz as propostas das duas | 0 |
| Lotes diferentes, pelas propostas registradas | −10 |

- Em pregão, o TCE-RS só exige as propostas vencedoras. Por isso há participantes sem proposta, e lotes diferentes não
  descartam o par.
- Credenciamento, chamamento, dispensa comum, inexigibilidade e adesão a ata ficam de fora, porque os participantes não
  disputam entre si. Dispensa eletrônica entra.
- O valor é o que o par venceu. Pode ser zero, e o indício continua valendo.

## Incluir uma regra

1. Crie um arquivo `.sql` em `fiscaliza/regras/`. O nome dele vira o da tarefa no Airflow.
2. Comece com estas linhas, com um `peso` para cada fator da confiança:

   ```sql
   -- titulo: O que a regra aponta
   -- fundamento: Lei e artigo
   -- ressalva: O que pode explicar o caso sem haver irregularidade
   -- precisa: contratos, CEIS, CNEP
   -- gravidade: 20
   -- peso nome_do_fator: 40
   ```

3. Devolva as colunas descritas no começo de `fiscaliza/cruzar.py`.
4. Rode `docker compose up -d --build`.

`precisa` aceita `contratos`, `licitacoes`, `servidores`, `CEIS`, `CNEP` e `receita`. A regra é pulada enquanto faltar algum.

Mudar a consulta de uma regra cria outra versão dela, e os indícios precisam de nova revisão. Se a consulta
nova acha tudo o que a anterior achava, com as mesmas chaves, inclua `-- continua: <sql_sha256 da versão anterior>` para manter
as revisões. Mudar só `precisa`, a gravidade ou os pesos refaz as notas e mantém as revisões.
