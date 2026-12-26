# Instalar numa LXC com Debian 13

O Docker Compose liga o painel e o Airflow, que faz as coletas sozinho. Este guia usa os pacotes do próprio Debian 13.

## Preparar a LXC

No Proxmox, crie um contêiner sem privilégios com Debian 13:

- **Memória:** 6 GB. Parado, o conjunto usa cerca de 1,5 GB. A carga da Receita usa mais 2 GB, e a coleta abre um
  navegador.
- **Disco:** 80 GB. A imagem do programa ocupa 4,5 GB e a base da Receita, 10 GB. Durante a carga mensal, a base nova e
  os arquivos baixados pedem 45 GB livres.
- **Processador:** 2 núcleos.
- **Opções > Recursos:** ligue `nesting` e `keyctl`, sem os quais o Docker não funciona na LXC.

O Proxmox recomenda uma máquina virtual para rodar Docker. A LXC costuma funcionar, mas, se o Docker der erro depois de
uma atualização do Proxmox, uma VM com Debian 13 segue este mesmo guia.

## Instalar

Como root, dentro da LXC:

```sh
apt update && apt install -y git docker.io docker-cli docker-compose
git clone https://github.com/ymoreiratiti/fiscaliza-municipios /opt/fiscaliza
cd /opt/fiscaliza
chown 1000:1000 dados
echo 'FISCALIZA_ENDERECO=0.0.0.0' > .env
docker compose up -d --build
```

A linha do `.env` permite abrir o painel e o Airflow de outros computadores da sua rede. Sem ela, só a própria LXC
acessa.

As coletas começam sozinhas assim que o Airflow liga. A primeira de contratos leva de 15 a 20 minutos, e a da
Receita, cerca de uma hora e meia.

## Abrir

Cada instalação cria as próprias senhas na primeira vez. Para ver as duas:

```sh
cat dados/senha-do-painel.txt
docker compose exec airflow cat /airflow/simple_auth_manager_passwords.json.generated
```

| Endereço | Usuário | O que é |
| --- | --- | --- |
| `http://IP-DA-LXC:8000` | qualquer nome | Painel, para revisar os casos |
| `http://IP-DA-LXC:8080` | `admin` | Airflow, para acompanhar e repetir as coletas |

Não crie redirecionamento de porta para a LXC no roteador. A conexão não é cifrada, então as senhas protegem o acesso
numa rede de confiança, mas não servem para a internet nem para uma rede compartilhada com estranhos. Nesse caso, apague
a linha do `.env`, rode `docker compose up -d` e use um túnel SSH:

```sh
ssh -N -L 8000:localhost:8000 -L 8080:localhost:8080 usuario@IP-DA-LXC
```

Para trocar a senha do painel, apague `dados/senha-do-painel.txt` e rode `docker compose restart painel`.

## Atualizar

```sh
cd /opt/fiscaliza
git pull
docker compose up -d --build
docker image prune -f
```

## Cópia de segurança

Tudo o que importa está em `/opt/fiscaliza/dados/`: banco, arquivos originais e dossiês. O backup da LXC no Proxmox já
inclui essa pasta. Ela contém dados pessoais, então guarde o backup num lugar seguro. O histórico do Airflow fica nos
volumes do Docker e pode ser perdido sem prejuízo aos dados.
