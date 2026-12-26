"""Linha de comando: python -m fiscaliza coletar canoas --ano 2026 --mes 2026-10"""

import argparse
import re
import sys
from pathlib import Path

from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from fiscaliza import banco as bd
from fiscaliza import cadastro, carga
from fiscaliza.coletores import COLETORES
from fiscaliza.modelos import Coleta, Contrato, Pessoa, Prefeitura, ServidorMes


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
    coletar.add_argument("prefeitura")
    coletar.add_argument("--ano", type=_ano, help="contratos do ano, em AAAA")
    coletar.add_argument("--mes", type=_mes, help="folha de servidores do mês, em AAAA-MM")
    coletar.add_argument(
        "--completo",
        action="store_true",
        help="abre de novo a página de todos os contratos, mesmo sem mudança",
    )
    comandos.add_parser("resumo", help="mostra o que há no banco")
    opcoes = parser.parse_args(argumentos)

    banco = bd.abrir(opcoes.dados / "fiscaliza.db")
    try:
        if opcoes.comando == "resumo":
            return _resumo(banco)
        prefeituras = cadastro.carregar(opcoes.cadastro)
        if opcoes.prefeitura not in prefeituras:
            parser.error(f"prefeitura não cadastrada; opções: {', '.join(prefeituras)}")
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
            r = carga.coletar(
                banco, prefeitura, conjunto, periodo, opcoes.dados / "originais", opcoes.completo
            )
            print(
                f"{prefeitura.nome}, {conjunto} {periodo}: {r.total} registros,"
                f" {r.novos} novos, {r.alterados} alterados, {r.sumidos} sumidos"
            )
        except Exception as erro:
            falhas += 1
            print(
                f"{prefeitura.nome}, {conjunto} {periodo}: falhou ({type(erro).__name__}: {erro})",
                file=sys.stderr,
            )
    return 1 if falhas else 0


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
