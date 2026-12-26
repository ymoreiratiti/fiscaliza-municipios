"""Linha de comando: python -m fiscaliza coletar 4304606 --ano 2026 --mes 2026-10"""

import argparse
import re
import sys
from datetime import date
from pathlib import Path

from sqlalchemy import Engine, case, func, select
from sqlalchemy.orm import Session

from fiscaliza import banco as bd
from fiscaliza import cadastro, carga, cruzar
from fiscaliza.coletores import COLETORES, cgu
from fiscaliza.modelos import (
    Coleta,
    Contrato,
    Evidencia,
    Indicio,
    Pessoa,
    Prefeitura,
    RegistroBruto,
    ServidorMes,
)
from fiscaliza.painel import criar as criar_painel


def _mes(valor: str) -> str:
    if not re.fullmatch(r"20\d\d-(0[1-9]|1[0-2])", valor):
        raise argparse.ArgumentTypeError("use o formato AAAA-MM, por exemplo 2026-10")
    return valor


def _ano(valor: str) -> str:
    if not re.fullmatch(r"20\d\d", valor):
        raise argparse.ArgumentTypeError("use o formato AAAA, por exemplo 2026")
    return valor


def main(argumentos: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="fiscaliza")
    parser.add_argument("--dados", type=Path, default=Path("dados"), help="pasta do banco e das planilhas")
    parser.add_argument("--cadastro", type=Path, default=Path("prefeituras.toml"))
    comandos = parser.add_subparsers(dest="comando", required=True)
    coletar = comandos.add_parser("coletar", help="baixa os dados do portal e grava no banco")
    coletar.add_argument("prefeitura", metavar="ibge", help="código do IBGE da prefeitura, com 7 dígitos")
    coletar.add_argument("--ano", type=_ano, help="contratos do ano, em AAAA")
    coletar.add_argument("--mes", type=_mes, help="folha de servidores do mês, em AAAA-MM")
    coletar.add_argument(
        "--completo",
        action="store_true",
        help="abre de novo a página de todos os contratos, mesmo sem mudança",
    )
    atualizar = comandos.add_parser(
        "atualizar", help="faz tudo em ordem: coletar, sancoes, cruzar e resumo; para na primeira falha"
    )
    atualizar.add_argument("prefeitura", metavar="ibge", help="código do IBGE da prefeitura, com 7 dígitos")
    atualizar.add_argument("--ano", type=_ano, help="o padrão é o ano mais recente com contratos no portal")
    atualizar.add_argument("--mes", type=_mes, help="o padrão é o último mês com folha publicada")
    comandos.add_parser("sancoes", help="baixa as listas nacionais de empresas e pessoas punidas")
    comandos.add_parser("cruzar", help="executa as regras e mostra os indícios a verificar")
    painel = comandos.add_parser("painel", help="abre o painel local para revisar os casos")
    painel.add_argument("--endereco", default="127.0.0.1", help="o padrão só aceita acesso deste computador")
    painel.add_argument("--porta", type=int, default=8000)
    comandos.add_parser("resumo", help="mostra o que há no banco")
    opcoes = parser.parse_args(argumentos)

    banco = bd.abrir(opcoes.dados / "fiscaliza.db")
    try:
        if opcoes.comando == "resumo":
            return _resumo(banco)
        if opcoes.comando == "sancoes":
            return _sancoes(banco, opcoes.dados / "originais")
        if opcoes.comando == "cruzar":
            return _cruzar(banco)
        if opcoes.comando == "painel":
            criar_painel(banco, opcoes.dados.resolve()).run(opcoes.endereco, opcoes.porta)
            return 0
        prefeituras = cadastro.carregar(opcoes.cadastro)
        if opcoes.prefeitura not in prefeituras:
            opcoes_validas = ", ".join(f"{p.ibge} ({p.nome}/{p.uf})" for p in prefeituras.values())
            parser.error(f"use o código do IBGE de uma prefeitura cadastrada: {opcoes_validas}")
        if opcoes.comando == "atualizar":
            return _atualizar(banco, prefeituras[opcoes.prefeitura], opcoes)
        return _coletar(parser, banco, prefeituras[opcoes.prefeitura], opcoes)
    finally:
        banco.dispose()


def _coletar(parser, banco, prefeitura, opcoes) -> int:
    periodos = {"ano": opcoes.ano, "mes": opcoes.mes}
    if not any(periodos.values()):
        parser.error("informe --ano, --mes ou os dois")
    conjuntos = [
        (conjunto, periodos[tipo])
        for conjunto, tipo in COLETORES[prefeitura.provedor].CONJUNTOS.items()
        if conjunto in prefeitura.paginas and periodos[tipo]
    ]
    falhas = 0
    for conjunto, periodo in conjuntos:
        try:
            _coletar_conjunto(banco, prefeitura, conjunto, periodo, opcoes.dados, opcoes.completo)
        except Exception as erro:
            falhas += 1
            print(
                f"{prefeitura.nome}, {conjunto} {periodo}: falhou ({type(erro).__name__}: {erro})",
                file=sys.stderr,
            )
    return 1 if falhas else 0


def _coletar_conjunto(banco, prefeitura, conjunto, periodo, dados: Path, completo=False) -> int:
    r = carga.coletar(banco, prefeitura, conjunto, periodo, dados / "originais", completo)
    print(
        f"{prefeitura.nome}, {conjunto} {periodo}: {r.total} registros,"
        f" {r.novos} novos, {r.alterados} alterados, {r.sumidos} sumidos"
    )
    return 0


def _atualizar(banco: Engine, prefeitura: Prefeitura, opcoes) -> int:
    coletor = COLETORES[prefeitura.provedor]
    escolhidos = {"ano": opcoes.ano, "mes": opcoes.mes}

    def coletar(conjunto: str, tipo: str) -> int:
        periodo = escolhidos[tipo] or coletor.ultimo_periodo(prefeitura, conjunto, date.today())
        return _coletar_conjunto(banco, prefeitura, conjunto, periodo, opcoes.dados)

    etapas = [
        (f"coletar {conjunto}", lambda conjunto=conjunto, tipo=tipo: coletar(conjunto, tipo))
        for conjunto, tipo in coletor.CONJUNTOS.items()
        if conjunto in prefeitura.paginas
    ]
    etapas += [
        ("sancoes", lambda: _sancoes(banco, opcoes.dados / "originais")),
        ("cruzar", lambda: _cruzar(banco)),
        ("resumo", lambda: _resumo(banco)),
    ]
    for numero, (nome, executar) in enumerate(etapas, start=1):
        print(f"\n[{numero}/{len(etapas)}] {nome}", flush=True)
        try:
            falhou = executar() != 0
        except Exception as erro:
            falhou = True
            print(f"{type(erro).__name__}: {erro}", file=sys.stderr)
        if falhou:
            print(
                f"Parou na etapa {numero} de {len(etapas)}: {nome}. As seguintes não rodaram."
                " Pode repetir o comando, porque ele não duplica dados.",
                file=sys.stderr,
            )
            return 1
    return 0


def _sancoes(banco: Engine, pasta: Path) -> int:
    falhas = 0
    for lista in cgu.LISTAS:
        try:
            periodo, r = carga.coletar_sancoes(banco, lista, pasta)
        except Exception as erro:
            falhas += 1
            print(f"{lista}: falhou ({type(erro).__name__}: {erro})", file=sys.stderr)
            continue
        if r is None:
            print(f"{lista}: a lista de {periodo} já estava no banco")
        else:
            print(
                f"{lista} de {periodo}: {r.total} registros,"
                f" {r.novos} novos, {r.alterados} alterados, {r.sumidos} sumidos"
            )
    return 1 if falhas else 0


def _cruzar(banco: Engine) -> int:
    with Session(banco) as sessao:
        coletadas = set(sessao.scalars(select(Coleta.conjunto).where(Coleta.situacao == "ok")))
    if faltam := {"contratos", *cgu.LISTAS} - coletadas:
        print(f"Colete antes: {', '.join(sorted(faltam))}", file=sys.stderr)
        return 1
    for regra in cruzar.carregar():
        r = cruzar.cruzar(banco, regra)
        print(
            f"{regra.titulo}: {r.achados} indícios a verificar, {r.novos} novos;"
            f" {r.nao_avaliados} casos sem dados para avaliar"
        )
        print(f"Atenção: {regra.ressalva}")
        with Session(banco) as sessao:
            indicios = (
                select(Indicio)
                .filter_by(ultima_execucao_id=r.execucao_id)
                .order_by(case({"alta": 0, "media": 1}, value=Indicio.confianca, else_=2), Indicio.chave)
            )
            for indicio in sessao.scalars(indicios):
                valor = f"{(indicio.valor_centavos or 0) / 100:_.2f}".replace(".", ",").replace("_", ".")
                print(f"\n[{indicio.confianca}] {indicio.resumo} Valor: R$ {valor}")
                fontes = select(RegistroBruto).join(Evidencia).where(Evidencia.indicio_id == indicio.id)
                for fonte in sessao.scalars(fontes.order_by(RegistroBruto.id)):
                    print(f"  {fonte.url_fonte}" + (f" ({fonte.consulta})" if fonte.consulta else ""))
    return 0


def _resumo(banco: Engine) -> int:
    contratos = (
        select(
            Prefeitura.nome,
            func.count().label("total"),
            func.count().filter(Contrato.inicio.is_(None)).label("sem_inicio"),
            func.count().filter(func.coalesce(Contrato.valor_centavos, 0) == 0).label("sem_valor"),
            func.count().filter(Pessoa.documento.is_(None)).label("sem_documento"),
        )
        .select_from(Contrato)
        .join(Prefeitura, Prefeitura.ibge == Contrato.prefeitura_ibge)
        .outerjoin(Contrato.fornecedor)
        .group_by(Prefeitura.ibge)
    )
    servidores = (
        select(Prefeitura.nome, ServidorMes.mes, func.count().label("total"))
        .join(Prefeitura, Prefeitura.ibge == ServidorMes.prefeitura_ibge)
        .group_by(Prefeitura.ibge, ServidorMes.mes)
        .order_by(Prefeitura.nome, ServidorMes.mes)
    )
    with Session(banco) as sessao:
        if not sessao.scalar(select(Coleta.id).where(Coleta.situacao == "ok").limit(1)):
            print("Nenhum dado coletado ainda")
        for linha in sessao.execute(contratos):
            print(
                f"{linha.nome}: {linha.total} contratos,"
                f" {linha.sem_inicio} sem data de início, {linha.sem_valor} sem valor,"
                f" {linha.sem_documento} sem CNPJ ou CPF"
            )
        for linha in sessao.execute(servidores):
            print(f"{linha.nome}: {linha.total} servidores em {linha.mes}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
