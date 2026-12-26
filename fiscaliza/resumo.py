"""O que há no banco, em poucas linhas."""

from collections.abc import Iterator

from sqlalchemy import Engine, func, select
from sqlalchemy.orm import Session

from fiscaliza.modelos import Coleta, Contrato, Pessoa, Prefeitura, ServidorMes


def resumir(banco: Engine) -> Iterator[str]:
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
            yield "Nenhum dado coletado ainda"
        for linha in sessao.execute(contratos):
            yield (
                f"{linha.nome}: {linha.total} contratos,"
                f" {linha.sem_inicio} sem data de início, {linha.sem_valor} sem valor,"
                f" {linha.sem_documento} sem CNPJ ou CPF"
            )
        for linha in sessao.execute(servidores):
            yield f"{linha.nome}: {linha.total} servidores em {linha.mes}"
