"""Painel local: revisar os casos, gerar o dossiê e registrar o envio. Não deve ser exposto na internet."""

import json
import secrets
from datetime import UTC, date, datetime
from pathlib import Path

from flask import Flask, abort, flash, redirect, render_template, request, send_file, url_for
from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from fiscaliza import banco as bd
from fiscaliza.formatos import FILTROS
from fiscaliza.modelos import Coleta, Contrato, Dossie, Envio, Execucao, Prefeitura, Regra, Revisao
from fiscaliza.orquestracao import BANCO, DADOS
from painel import casos, dossie

DECISOES = {"aprovado": "Aprovado", "descartado": "Descartado", "em_analise": "Em análise"}
SITUACOES = {"pendente": "A revisar", **DECISOES}
CASO = "/caso/<regra>/<ibge>/<int:pessoa_id>"


def criar(banco: Engine, dados: Path, senhas: Path | None = None) -> Flask:
    """`senhas` é o arquivo de usuários do Airflow. Sem ele, o painel só responde a este computador."""
    app = Flask(__name__)
    if senhas is None:
        # Recusar outro nome de servidor impede que um site aberto no navegador leia o painel.
        app.config["TRUSTED_HOSTS"] = ["localhost", "127.0.0.1"]
    app.secret_key = secrets.token_bytes()  # assina só os avisos na tela; não há sessão
    app.jinja_env.filters.update(FILTROS)
    app.jinja_env.globals.update(situacoes=SITUACOES)

    @app.before_request
    def recusar_envio_de_outro_site():
        request.host  # noqa: B018 - confere TRUSTED_HOSTS
        if request.method == "POST" and request.headers.get("Origin") != request.host_url.rstrip("/"):
            abort(403)

    @app.before_request
    def pedir_senha():
        if senhas is None:
            return None
        # O Airflow cria o arquivo quando liga. É lido a cada pedido, para uma troca de senha valer na hora.
        if not senhas.exists():
            return "O Airflow ainda está ligando e vai criar a senha. Tente de novo em um minuto.", 503
        if login := request.authorization:
            esperada = json.loads(senhas.read_text()).get(login.username or "")
            if esperada and secrets.compare_digest((login.password or "").encode(), esperada.encode()):
                return None
        return (
            "Usuário ou senha incorretos",
            401,
            {"WWW-Authenticate": 'Basic realm="Painel", charset="UTF-8"'},
        )

    @app.before_request
    def esperar_banco():
        if not app.config.get("BANCO_PRONTO"):
            if not bd.pronto(banco):
                return "O banco ainda está sendo preparado. Veja a DAG “Preparar o banco” no Airflow.", 503
            app.config["BANCO_PRONTO"] = True
        return None

    @app.after_request
    def proteger(resposta):
        resposta.headers["Content-Security-Policy"] = "default-src 'self'; frame-ancestors 'none'"
        resposta.headers["Referrer-Policy"] = "same-origin"
        return resposta

    @app.get("/")
    def inicio():
        with Session(banco) as sessao:
            return render_template(
                "inicio.html",
                casos=casos.listar(sessao),
                coletas=sessao.execute(
                    select(
                        Coleta.conjunto, Coleta.periodo, Prefeitura.nome, func.max(Coleta.fim).label("fim")
                    )
                    .join(Coleta.fonte)
                    .outerjoin(Prefeitura)
                    .where(Coleta.situacao == "ok")
                    .group_by(Coleta.fonte_id, Coleta.conjunto, Coleta.periodo)
                    .order_by(func.max(Coleta.fim).desc())
                ).all(),
                regras=sessao.execute(
                    select(Regra, Execucao)
                    .join(Execucao, Execucao.regra_id == Regra.id)
                    .where(
                        Regra.ativa == 1,
                        Execucao.id.in_(
                            select(func.max(Execucao.id))
                            .where(Execucao.fim.is_not(None))
                            .group_by(Execucao.regra_id)
                        ),
                    )
                ).all(),
                contratos=sessao.scalar(select(func.count(Contrato.id))),
            )

    def _caso(sessao: Session, regra: str, ibge: str, pessoa_id: int) -> casos.Caso:
        return casos.obter(sessao, regra, ibge, pessoa_id) or abort(404)

    @app.get(CASO)
    def caso(regra, ibge, pessoa_id):
        with Session(banco) as sessao:
            atual = _caso(sessao, regra, ibge, pessoa_id)
            return render_template(
                "caso.html", caso=atual, tribunal=dossie.tribunal(atual.prefeitura.uf), hoje=date.today()
            )

    @app.post(CASO + "/revisao")
    def revisar(regra, ibge, pessoa_id):
        decisao, motivo = request.form.get("decisao"), request.form.get("motivo", "").strip()
        escolhidos = set(request.form.getlist("indicio", type=int))
        with Session(banco) as sessao, sessao.begin():
            do_caso = {item.indicio.id for item in _caso(sessao, regra, ibge, pessoa_id).itens}
            if decisao not in DECISOES or not escolhidos <= do_caso:
                abort(400)
            if not escolhidos:
                flash("Marque ao menos um indício.", "erro")
            elif not motivo:
                flash("Escreva o que você conferiu ou por que decidiu assim.", "erro")
            else:
                sessao.add_all(
                    Revisao(indicio_id=i, data=_agora(), decisao=decisao, motivo=motivo) for i in escolhidos
                )
                flash(f"{DECISOES[decisao]}: {len(escolhidos)}.", "ok")
        return redirect(url_for("caso", regra=regra, ibge=ibge, pessoa_id=pessoa_id))

    @app.post(CASO + "/dossie")
    def gerar_dossie(regra, ibge, pessoa_id):
        with Session(banco) as sessao, sessao.begin():
            atual = _caso(sessao, regra, ibge, pessoa_id)
            if atual.contar("aprovado"):
                sem_imagem = dossie.gerar(sessao, atual, dados)
                flash("Dossiê gerado. Leia o PDF inteiro antes de enviar.", "ok")
                if sem_imagem:
                    flash(
                        f"Páginas de contrato que não abriram: {sem_imagem}. O PDF traz no lugar os"
                        " dados coletados. Para tentar de novo, gere outro dossiê.",
                        "erro",
                    )
            else:
                flash("Aprove ao menos um indício antes de gerar o dossiê.", "erro")
        return redirect(url_for("caso", regra=regra, ibge=ibge, pessoa_id=pessoa_id) + "#dossies")

    @app.get("/dossie/<int:dossie_id>.pdf")
    def baixar_dossie(dossie_id):
        with Session(banco) as sessao:
            registro = sessao.get(Dossie, dossie_id) or abort(404)
            return send_file(dados / registro.caminho, mimetype="application/pdf")

    @app.post("/dossie/<int:dossie_id>/envio")
    def registrar_envio(dossie_id):
        with Session(banco) as sessao, sessao.begin():
            registro = sessao.get(Dossie, dossie_id) or abort(404)
            destino = url_for(
                "caso",
                regra=registro.regra_codigo,
                ibge=registro.prefeitura_ibge,
                pessoa_id=registro.pessoa_id,
            )
            campos = {
                nome: request.form.get(nome, "").strip() or None
                for nome in ("orgao", "enviado_em", "protocolo", "respondido_em", "resposta")
            }
            try:
                datas = [date.fromisoformat(campos[n]) for n in ("enviado_em", "respondido_em") if campos[n]]
            except ValueError:
                abort(400)
            if not campos["orgao"] or not campos["enviado_em"]:
                flash("Informe o órgão e a data do envio.", "erro")
            elif datas != sorted(datas):
                flash("A resposta não pode ser anterior ao envio.", "erro")
            else:
                sessao.merge(Envio(dossie_id=dossie_id, **campos))
                flash("Envio registrado.", "ok")
        return redirect(destino + "#dossies")

    return app


def na_rede() -> Flask:
    """Painel do Docker Compose. Usa o login do Airflow e espera ele preparar o banco."""
    return criar(bd.criar_motor(BANCO), DADOS, DADOS / "senha.json")


def _agora() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
