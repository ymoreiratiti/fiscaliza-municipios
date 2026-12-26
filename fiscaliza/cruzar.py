"""Executa as regras de cruzamento e grava os indícios.

Cada regra é um arquivo em `regras/`. As primeiras linhas trazem titulo, fundamento e ressalva, e o SQL
devolve as colunas de COLUNAS. `confianca` nula significa que faltou um dado para decidir: a linha entra na
contagem de não avaliados e não vira indício. O SQL pode usar a função nome_busca().
"""

import hashlib
import json
import re
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import Engine, case, delete, func, insert, or_, select
from sqlalchemy.orm import Session

from fiscaliza.coletores import cgu
from fiscaliza.formatos import reais
from fiscaliza.modelos import Coleta, Evidencia, Execucao, Fonte, Indicio, RegistroBruto, Regra

PASTA = Path(__file__).with_name("regras")
COLUNAS = ["chave", "prefeitura_ibge", "pessoa_id", "resumo", "valor_centavos", "confianca", "evidencias"]


@dataclass(frozen=True)
class ArquivoDeRegra:
    codigo: str
    titulo: str
    fundamento: str
    ressalva: str
    sql: str


@dataclass(frozen=True)
class Cruzamento:
    regra: ArquivoDeRegra
    execucao_id: int
    achados: int
    novos: int
    nao_avaliados: int


def conferir_dados(banco: Engine, ibge: str) -> None:
    """Sem todas as fontes, as regras não achariam nada e pareceria que está tudo certo."""
    da_prefeitura = or_(Fonte.prefeitura_ibge == ibge, Fonte.prefeitura_ibge.is_(None))
    consulta = select(Coleta.conjunto).join(Fonte).where(Coleta.situacao == "ok", da_prefeitura)
    with Session(banco) as sessao:
        coletadas = set(sessao.scalars(consulta))
    if faltam := {"contratos", *cgu.LISTAS} - coletadas:
        raise RuntimeError(f"Falta coletar: {', '.join(sorted(faltam))}")


def carregar(pasta: Path = PASTA) -> list[ArquivoDeRegra]:
    regras = []
    for caminho in sorted(pasta.glob("*.sql")):
        sql = caminho.read_text(encoding="utf-8")
        cabecalho = dict(re.findall(r"^-- (titulo|fundamento|ressalva): (.+)$", sql, re.MULTILINE))
        if faltam := {"titulo", "fundamento", "ressalva"} - set(cabecalho):
            raise ValueError(f"{caminho.name} não informa {', '.join(sorted(faltam))}")
        regras.append(ArquivoDeRegra(codigo=caminho.stem, sql=sql, **cabecalho))
    return regras


def cruzar(banco: Engine, regra: ArquivoDeRegra) -> Cruzamento:
    with Session(banco) as sessao, sessao.begin():
        execucao = Execucao(regra_id=_versao_atual(sessao, regra).id, inicio=_agora())
        sessao.add(execucao)
        sessao.flush()
        resultado = sessao.connection().exec_driver_sql(regra.sql)
        if list(resultado.keys()) != COLUNAS:
            raise ValueError(f"A regra {regra.codigo} deve devolver as colunas {', '.join(COLUNAS)}")
        linhas = resultado.mappings().all()
        existentes = {
            i.chave: i for i in sessao.scalars(select(Indicio).filter_by(regra_id=execucao.regra_id))
        }
        achados = novos = 0
        for linha in linhas:
            if linha["confianca"] is None:
                continue
            achados += 1
            campos = dict(linha)
            evidencias = set(json.loads(campos.pop("evidencias")))
            indicio = existentes.get(linha["chave"])
            if indicio is None:
                novos += 1
                indicio = Indicio(regra_id=execucao.regra_id, primeira_execucao_id=execucao.id)
                sessao.add(indicio)
            for campo, valor in campos.items():
                setattr(indicio, campo, valor)
            indicio.ultima_execucao_id = execucao.id
            sessao.flush()
            sessao.execute(delete(Evidencia).filter_by(indicio_id=indicio.id))
            sessao.execute(
                insert(Evidencia), [{"indicio_id": indicio.id, "registro_id": r} for r in evidencias]
            )
        execucao.achados = achados
        execucao.nao_avaliados = len(linhas) - achados
        execucao.fim = _agora()
        return Cruzamento(regra, execucao.id, achados, novos, execucao.nao_avaliados)


def relatar(banco: Engine, cruzamento: Cruzamento) -> Iterator[str]:
    """Linhas de texto com os indícios encontrados e os links de onde conferir."""
    c = cruzamento
    yield f"{c.regra.titulo}: {c.achados} indícios a verificar, {c.novos} novos"
    yield f"Sem dados para avaliar: {c.nao_avaliados}"
    yield f"Atenção: {c.regra.ressalva}"
    ordem = case({"alta": 0, "media": 1}, value=Indicio.confianca, else_=2)
    with Session(banco) as sessao:
        indicios = select(Indicio).filter_by(ultima_execucao_id=c.execucao_id).order_by(ordem, Indicio.chave)
        for indicio in sessao.scalars(indicios):
            yield f"[{indicio.confianca}] {indicio.resumo} Valor: {reais(indicio.valor_centavos)}"
            fontes = select(RegistroBruto).join(Evidencia).where(Evidencia.indicio_id == indicio.id)
            for fonte in sessao.scalars(fontes.order_by(RegistroBruto.id)):
                yield f"  {fonte.url_fonte}" + (f" ({fonte.consulta})" if fonte.consulta else "")


def _versao_atual(sessao: Session, regra: ArquivoDeRegra) -> Regra:
    """Uma regra que mudou vira outra versão, e os indícios dela passam por nova revisão."""
    sha256 = hashlib.sha256(regra.sql.encode()).hexdigest()
    atual = sessao.scalar(select(Regra).filter_by(codigo=regra.codigo, ativa=1))
    if atual is not None and atual.sql_sha256 == sha256:
        return atual
    if atual is not None:
        atual.ativa = 0
    ultima = sessao.scalar(select(func.max(Regra.versao)).filter_by(codigo=regra.codigo)) or 0
    nova = Regra(
        codigo=regra.codigo,
        versao=ultima + 1,
        titulo=regra.titulo,
        fundamento=regra.fundamento,
        ressalva=regra.ressalva,
        sql_sha256=sha256,
        ativa=1,
    )
    sessao.add(nova)
    sessao.flush()
    return nova


def _agora() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
