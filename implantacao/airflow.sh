#!/bin/bash
# Liga as três partes obrigatórias do Airflow num contêiner só: tela, agendador e leitor de DAGs.
# Se uma cair, o contêiner termina e o Docker liga tudo de novo.
set -e
umask 077 # os dados e a senha só interessam a quem roda o programa

# Instalações antigas guardavam os arquivos em outras pastas. Mover aqui evita baixar tudo de novo.
mover() {
  if [ -e "$1" ] && [ ! -e "$2" ]; then mv -v "$1" "$2"; fi
}
if [ -d dados/originais ]; then
  mkdir -p dados/prefeituras dados/ceis dados/cnep
  for arquivo in dados/originais/nacional/*; do
    lista=${arquivo##*/}
    mover "$arquivo" "dados/${lista%%-*}/$lista"
  done
  for pasta in dados/originais/[0-9]*; do mover "$pasta" "dados/prefeituras/${pasta##*/}"; done
  rmdir --ignore-fail-on-non-empty dados/originais/nacional dados/originais || true
fi
mover dados/receita dados/receita-federal

airflow db migrate
airflow dags reserialize
airflow dags trigger preparar_banco

trap 'trap - TERM; kill 0' TERM INT
airflow api-server &
airflow scheduler &
airflow dag-processor &
wait -n || true
echo "Uma parte do Airflow parou. Reiniciando." >&2
kill 0
