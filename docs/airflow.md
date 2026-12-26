# Cargas e Airflow

## Disparar na hora

1. Abra a DAG no Airflow e clique em **Trigger**.
2. Escolha as opções ou deixe em branco para usar o mais recente.

| DAG | Opção | Efeito |
| --- | --- | --- |
| Prefeitura | Ano dos contratos | Traz os contratos numerados naquele ano |
| Prefeitura | Mês da folha | Traz a folha de servidores daquele mês |
| Prefeitura | Coleta completa | Abre de novo a página de todos os contratos |
| Receita | Mês da base | Carrega aquele mês |
| Receita | Refazer | Gera a base de novo, mesmo com o mês já carregado |

## Quando algo falha

O Airflow tenta de novo sozinho, com espera entre as tentativas. Se a tarefa ficar vermelha:

1. Clique nela e abra os logs. A última linha diz o motivo.
2. Clique em **Clear** para repetir só essa tarefa e as seguintes. Repetir não duplica dados.

| O que aparece | O que fazer |
| --- | --- |
| Tarefa rosa, "já está no banco" ou "já está no mês" | Nada. Não havia dado novo |
| Tarefa rosa, "Falta coletar" | Nada. A regra roda quando a carga que falta terminar |
| "O portal mudou" ou "Colunas mudaram" | O portal mudou de formato, e o conector precisa de ajuste. Abra uma issue sem dados pessoais |
| "mudou na Receita depois de listado" | Use **Clear** em **Listar os arquivos** |
| "Não estão mais em", com nomes de zips | A pasta `dados/` foi trocada ou apagada no meio da carga. Use **Clear** nas tarefas com esses nomes, com **Downstream** marcado |
| "A Receita mudou os arquivos" ou "meses mais novos estão incompletos" | A Receita trocou os nomes ou a quantidade. É preciso ajustar `fiscaliza/receita/layout.py` |
| Tarefa da Receita morre sem mensagem | Faltou memória ou disco. Veja abaixo |
| `dados/senha.json` não aparece | Veja `docker compose logs airflow` |

## O que cada carga traz

- **Prefeitura:** contratos do ano e folha do mês. Depois da primeira vez, abre só a página dos contratos novos ou
  alterados, com pausa de um segundo para não sobrecarregar o portal.
- **Licitações:** o arquivo semanal do LicitaCon, do TCE-RS, com licitações, dispensas, inexigibilidades e
  credenciamentos de 2025 em diante, e todos os participantes. Traz as mais antigas que ainda geraram contrato desde 2025. Também liga cada contrato do portal à licitação de onde
  saiu. Para trazer anos anteriores, use `desde=2020`, por exemplo, no arquivo da cidade.
- **CEIS e CNEP:** a lista nacional do dia, com as punições em vigor. As que saem da lista continuam no banco.
- **Inconsistências:** busca o cadastro dos fornecedores e dos participantes de licitação na base da Receita e executa cada regra. Roda de novo quando chegam
  contratos, licitações, listas ou um mês novo da Receita. No grupo **tipos**, baixa o PDF dos contratos que o tribunal de
  contas não tem e procura o tipo de contratação. Cada PDF é baixado uma vez, a uns 5 segundos por contrato. Um que falhar é
  tentado na próxima execução, e as regras não esperam por isso.
- **Receita:** 37 arquivos, 8 GB. Confere toda semana e só baixa quando há um mês novo completo, com uma tarefa
  para cada arquivo e três downloads por vez. Se o download cai,
  continua de onde parou. A base em uso só é trocada depois que a nova foi conferida.

A lista de contratos não mostra mudanças que só aparecem na página de cada um, como um anexo novo. Para pegá-las, use
**Coleta completa** cerca de uma vez por mês.

As versões antigas não se perdem:

- Um contrato, uma licitação ou uma punição que muda guarda a versão anterior, e o que sai da fonte recebe a data em que saiu.
- A Receita guarda, a cada mês novo, as mudanças de sócios, endereço, contato, situação, capital e atividade.

## Trocar a pasta do projeto

O histórico do Airflow fica num volume do Docker, e os dados ficam em `dados/`. Ao clonar de novo ou mudar de pasta, leve
`dados/` junto. Sem ela, o Airflow acha que já coletou o que não está mais lá. Para começar do zero, rode
`docker compose down -v` antes de ligar.

## Memória e disco

- **Memória:** reserve 6 GB para o Docker. Parado, o programa usa cerca de 1 GB, e a carga da Receita chega a 3 GB.
- **Disco:** a base da Receita ocupa 10 GB, e a carga precisa de 45 GB livres. A imagem ocupa 2 GB.
- **Adiar a Receita:** desligue a DAG dela na tela do Airflow. Só as regras `fornecedores-ligados` e
  `ligados-na-mesma-licitacao` dependem dela.

No Docker Desktop, a memória fica em **Settings > Resources**.

## No Mac

- Para as cargas da madrugada rodarem ao ligar o computador, marque **Start Docker Desktop when you sign in** nas
  configurações do Docker Desktop.
- Não abra `dados/fiscaliza.db` em outro programa com o Airflow ligado. Para explorar os dados, use uma cópia.

## No Linux

O programa roda como o usuário 1000. Se o seu for outro (`id -u`), ponha `UID=` e `GID=` com os seus números no `.env`. Se
instalar como root, rode `chown 1000:1000 dados` antes de ligar.

## O que o Docker liga

| Serviço | Para quê |
| --- | --- |
| `airflow` | Tela, agenda e execução das cargas |
| `airflow-banco` | PostgreSQL com o histórico das execuções |
| `painel` | Revisão dos casos e dossiê |
