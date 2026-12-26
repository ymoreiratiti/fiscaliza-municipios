# fiscaliza-municipios

Coleta dados de transparência de prefeituras, cruza com listas nacionais e aponta contratos que merecem ser conferidos.
Tudo roda e fica no seu computador.

> **Aviso:** os resultados são indícios a verificar, não prova nem acusação. Quem usa responde pelo uso e pelo que
> publicar. Leia o [aviso legal](AVISO.md).

## Ligar

Você precisa de:

- [Docker Desktop](https://www.docker.com/products/docker-desktop/), ou Docker com Compose no Linux
- 6 GB de memória para o Docker. Num computador com 16 GB, o Docker Desktop já reserva 8 GB
- 50 GB livres em disco

1. Baixe e ligue. A primeira vez leva cerca de 5 minutos.

   ```sh
   git clone https://github.com/ymoreiratiti/fiscaliza-municipios
   cd fiscaliza-municipios
   docker compose up -d --build
   ```

2. Veja a senha, criada na primeira vez e diferente em cada instalação.

   ```sh
   cat dados/senha.json
   ```

   Em `{"admin": "abc123"}`, o usuário é `admin` e a senha é `abc123`. Se o arquivo não existe, espere um minuto.

3. Abra as telas. O login é o mesmo nas duas.

   | Tela | Endereço | Para quê |
   | --- | --- | --- |
   | Airflow | <http://localhost:8080> | Acompanhar, disparar e repetir as cargas |
   | Painel | <http://localhost:8000> | Revisar os casos e gerar o dossiê |

As cargas começam sozinhas. Os primeiros casos aparecem no painel em cerca de 20 minutos.

## Usar

1. No Airflow, confira se as DAGs estão verdes. Se uma tarefa ficar vermelha, clique nela e abra os logs.
2. No painel, abra um caso, confira os links e aprove ou descarte cada indício.
3. Gere o dossiê em PDF, leia inteiro e envie você mesmo ao tribunal de contas. O programa não envia nada.

| DAG | Quando | Primeira vez | Depois |
| --- | --- | --- | --- |
| CEIS e CNEP, listas de punidos | Segunda, 3h | 1 minuto | 1 minuto |
| Licitações no tribunal do estado, uma por cidade | Segunda, 3h30 | 1 minuto | 1 minuto |
| Prefeitura, uma por cidade | Segunda, 4h | 20 minutos | 1 minuto |
| Inconsistências, uma por cidade | Quando chega dado novo | Segundos | Segundos |
| CNPJ da Receita Federal | Domingo, 1h | 1 hora | 1 hora, uma vez por mês |

Se o computador estava desligado ou dormindo na hora, a carga roda uma vez quando ele voltar.

## Incluir uma cidade

Para um portal da Ábaco, copie `dags/prefeituras/canoas_4304606.py` e troque os dados:

```python
"""Cidade Exemplo/RS, portal da Ábaco."""

from fiscaliza.licitacoes import licitacoes_tce_rs
from fiscaliza.prefeituras import prefeitura_abaco

CIDADE = {
    "ibge": "0000000",  # código do IBGE, com 7 dígitos
    "nome": "Cidade Exemplo",
    "uf": "RS",
    "cnpj": "00000000000000",  # CNPJ da prefeitura, só números
}

licitacoes = licitacoes_tce_rs(**CIDADE, orgao="00000", agenda="30 4 * * 1")
carga, inconsistencias = prefeitura_abaco(
    **CIDADE,
    url="https://transparencia.exemplo.rs.gov.br/transparencia/servlet/",
    agenda="0 5 * * 1",  # segunda-feira, às 5h de Brasília
)
```

As três DAGs da cidade aparecem no Airflow em cerca de um minuto, sem reiniciar nada.

- **`orgao`** é o código da prefeitura no TCE-RS. Procure "Licitações PM DE" e o nome da cidade em
  [dados.tce.rs.gov.br](https://dados.tce.rs.gov.br/dataset). O número está no link do arquivo ZIP.
- **Fora do Rio Grande do Sul**, apague as linhas de licitações. Ainda não há conector para outros tribunais.

Para outro provedor de portal, veja
[Desenvolver](docs/desenvolver.md#incluir-um-provedor).

## Manter

- **Atualizar:** `git pull` e depois `docker compose up -d --build --remove-orphans`.
- **Desligar:** `docker compose down`. Os dados continuam em `dados/`.
- **Trocar a senha:** apague `dados/senha.json` e rode `docker compose restart airflow`.
- **Cópia de segurança:** copie a pasta `dados/` com tudo desligado. Ela tem dados pessoais, então guarde bem.
- **Abrir em outro computador da rede:** crie o arquivo `.env` com `FISCALIZA_ENDERECO=0.0.0.0`, rode
  `docker compose up -d` e troque `localhost` pelo IP desta máquina. Não use em rede com estranhos nem abra as portas no
  roteador, porque a conexão não é cifrada.

## Saber mais

- [Cargas e Airflow](docs/airflow.md): opções, novas tentativas e problemas comuns
- [Regras e dossiê](docs/regras.md): o que é verificado, a confiança e como incluir uma regra
- [Dados](docs/dados.md): pastas, bancos e modelo entidade-relacionamento
- [Desenvolver](docs/desenvolver.md): código, testes e conectores

## Licença

[GNU AGPL](LICENSE), versão 3 ou posterior. Quem distribui uma versão, ou a oferece modificada como serviço na rede,
precisa abrir o código dela com a mesma licença. Os dados coletados não fazem parte do projeto.
