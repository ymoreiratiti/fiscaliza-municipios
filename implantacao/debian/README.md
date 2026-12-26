# Instalar numa LXC com Debian 13

Funciona numa LXC sem privilégios do Proxmox, sem Docker. Use Debian 13, porque o Debian 12 traz um Python antigo
demais. Reserve ao menos 2 GB de memória e 8 GB de disco.

## Instalar

Como root, dentro da LXC:

```sh
apt update && apt install -y git python3-venv libatomic1
useradd --system --create-home --shell /bin/bash fiscaliza
git clone https://github.com/ymoreiratiti/fiscaliza-municipios /opt/fiscaliza
chown -R fiscaliza:fiscaliza /opt/fiscaliza
cd /opt/fiscaliza
runuser -u fiscaliza -- python3 -m venv .venv
runuser -u fiscaliza -- .venv/bin/pip install -e .
.venv/bin/playwright install-deps chromium
runuser -u fiscaliza -- .venv/bin/playwright install chromium
```

Faça a primeira coleta à mão. A de contratos leva de 15 a 20 minutos:

```sh
runuser -u fiscaliza -- .venv/bin/python -m fiscaliza coletar canoas --ano 2026 --mes 2026-10
runuser -u fiscaliza -- .venv/bin/python -m fiscaliza sancoes
runuser -u fiscaliza -- .venv/bin/python -m fiscaliza cruzar
```

## Deixar ligado

```sh
cp implantacao/debian/fiscaliza-* /etc/systemd/system/
systemctl daemon-reload
systemctl enable --now fiscaliza-painel.service fiscaliza-semanal.timer
```

O painel fica sempre ligado, e a coleta roda toda segunda-feira de madrugada. Ela traz os contratos do ano, as listas
de punidos e roda as regras. A folha de servidores continua manual, porque depende de o mês já estar publicado.

Para ver como foi a última coleta: `journalctl -u fiscaliza-semanal -n 50`.

## Abrir o painel de outro computador

O painel não tem senha, então ele só aceita acesso de dentro da LXC. Do seu computador, abra um túnel SSH:

```sh
ssh -N -L 8000:localhost:8000 usuario@IP-DA-LXC
```

Enquanto o comando estiver rodando, acesse <http://localhost:8000>. Só quem tem acesso SSH à LXC consegue abrir o
painel. Use um usuário comum com a sua chave SSH, porque o Debian recusa senha para o root. Não crie redirecionamento
de porta para a LXC no roteador.

Se a porta 8000 já estiver em uso no seu computador, troque só o primeiro número, por exemplo `-L 8010:localhost:8000`,
e acesse <http://localhost:8010>.

## Atualizar

```sh
cd /opt/fiscaliza
runuser -u fiscaliza -- git pull
runuser -u fiscaliza -- .venv/bin/pip install -e .
.venv/bin/playwright install-deps chromium
runuser -u fiscaliza -- .venv/bin/playwright install chromium
systemctl restart fiscaliza-painel
```

## Cópia de segurança

Tudo o que importa está em `/opt/fiscaliza/dados/`: banco, arquivos originais e dossiês. O backup da LXC no Proxmox já
inclui essa pasta. Ela contém dados pessoais, então guarde o backup num lugar seguro.
