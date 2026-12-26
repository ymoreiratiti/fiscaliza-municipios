"""Executa as regras de cruzamento e grava os indícios.

Cada regra é um arquivo em `regras/`. As primeiras linhas trazem titulo, fundamento, ressalva, gravidade (os
pontos dela na nota de relevância) e uma linha `peso` para cada fator da nota de confiança. O SQL devolve as
colunas de COLUNAS e pode usar a função nome_busca().

`fatores` é uma lista JSON de pares, com o código do fator e o motivo escrito para quem revisa. Se for nula,
faltou um dado para decidir: a linha entra na contagem de não avaliados e não vira indício.

Uma linha opcional, `-- precisa: contratos, receita`, diz os dados que a regra exige. Sem ela, vale PRECISA.
Quando a consulta muda só textos ou fatores e acha os mesmos indícios, com as mesmas chaves, a linha
`-- continua: <sql_sha256 anterior>` mantém a versão e as revisões já feitas.
O SQL olha todas as prefeituras, e `cruzar` guarda só os indícios da que foi pedida.
"""

import hashlib
import json
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import Engine, delete, func, insert, or_, select
from sqlalchemy.orm import Session

from fiscaliza.formatos import reais
from fiscaliza.modelos import Coleta, Evidencia, Execucao, Fonte, Indicio, RegistroBruto, Regra
from fiscaliza.notas import GRAVIDADE_MAXIMA, Nota
from fiscaliza.orquestracao import RECEITA
from fiscaliza.receita.carga import mes_carregado

PASTA = Path(__file__).with_name("regras")
PRECISA = "contratos, CEIS, CNEP"
COLUNAS = ["chave", "prefeitura_ibge", "pessoa_id", "resumo", "valor_centavos", "fatores", "evidencias"]
_NOTAS = re.compile(r"^-- (?:gravidade|peso|precisa|continua)\b.*\n", re.MULTILINE)


@dataclass(frozen=True)
class ArquivoDeRegra:
    codigo: str
    titulo: str
    fundamento: str
    ressalva: str
    sql: str
    gravidade: int
    pesos: dict[str, int] = field(hash=False)
    precisa: frozenset[str]
    continua: frozenset[str] = frozenset()

    @property
    def sha256(self) -> str:
        """Muda quando a lógica muda. Ajustar pesos refaz as notas, mas não descarta as revisões."""
        return hashlib.sha256(_NOTAS.sub("", self.sql).encode()).hexdigest()

    def confianca(self, fatores: str) -> Nota:
        return Nota.somar((self.pesos[codigo], motivo) for codigo, motivo in json.loads(fatores))


@dataclass(frozen=True)
class Cruzamento:
    regra: ArquivoDeRegra
    execucao_id: int
    achados: int
    novos: int
    nao_avaliados: int


def dados_que_faltam(banco: Engine, regra: ArquivoDeRegra, ibge: str) -> list[str]:
    """Sem todos os dados, a regra não acharia nada e pareceria que está tudo certo."""
    da_prefeitura = or_(Fonte.prefeitura_ibge == ibge, Fonte.prefeitura_ibge.is_(None))
    consulta = select(Coleta.conjunto).join(Fonte).where(Coleta.situacao == "ok", da_prefeitura)
    with Session(banco) as sessao:
        coletadas = set(sessao.scalars(consulta))
    if mes_carregado(RECEITA):
        coletadas.add("receita")
    return sorted(regra.precisa - coletadas)


def carregar(pasta: Path = PASTA) -> list[ArquivoDeRegra]:
    regras = []
    for caminho in sorted(pasta.glob("*.sql")):
        sql = caminho.read_text(encoding="utf-8")
        cabecalho = dict(re.findall(r"^-- (titulo|fundamento|ressalva): (.+)$", sql, re.MULTILINE))
        if faltam := {"titulo", "fundamento", "ressalva"} - set(cabecalho):
            raise ValueError(f"{caminho.name} não informa {', '.join(sorted(faltam))}")
        gravidade = re.search(r"^-- gravidade: (\d+)$", sql, re.MULTILINE)
        pesos = {c: int(p) for c, p in re.findall(r"^-- peso (\w+): (-?\d+)$", sql, re.MULTILINE)}
        if not gravidade or int(gravidade[1]) > GRAVIDADE_MAXIMA or not pesos:
            raise ValueError(f"{caminho.name} precisa de gravidade, até {GRAVIDADE_MAXIMA}, e de pesos")
        precisa = re.search(r"^-- precisa: (.+)$", sql, re.MULTILINE)
        regras.append(
            ArquivoDeRegra(
                caminho.stem,
                sql=sql,
                gravidade=int(gravidade[1]),
                pesos=pesos,
                precisa=frozenset((precisa[1] if precisa else PRECISA).split(", ")),
                continua=frozenset(re.findall(r"^-- continua: (\w+)$", sql, re.MULTILINE)),
                **cabecalho,
            )
        )
    return regras


def cruzar(banco: Engine, regra: ArquivoDeRegra, ibge: str) -> Cruzamento:
    with Session(banco) as sessao, sessao.begin():
        execucao = Execucao(regra_id=_versao_atual(sessao, regra).id, prefeitura_ibge=ibge, inicio=_agora())
        sessao.add(execucao)
        sessao.flush()
        resultado = sessao.connection().exec_driver_sql(regra.sql)
        if list(resultado.keys()) != COLUNAS:
            raise ValueError(f"A regra {regra.codigo} deve devolver as colunas {', '.join(COLUNAS)}")
        linhas = [linha for linha in resultado.mappings() if linha["prefeitura_ibge"] == ibge]
        gravados = select(Indicio).filter_by(regra_id=execucao.regra_id, prefeitura_ibge=ibge)
        existentes = {indicio.chave: indicio for indicio in sessao.scalars(gravados)}
        achados = novos = 0
        for linha in linhas:
            if linha["fatores"] is None:
                continue
            achados += 1
            campos = dict(linha)
            evidencias = set(json.loads(campos.pop("evidencias")))
            nota = regra.confianca(campos.pop("fatores"))
            campos |= {"confianca": nota.valor, "confianca_json": nota.parcelas}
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
    with Session(banco) as sessao:
        indicios = select(Indicio).filter_by(ultima_execucao_id=c.execucao_id)
        for indicio in sessao.scalars(indicios.order_by(Indicio.confianca.desc(), Indicio.chave)):
            yield f"[confiança {indicio.confianca}] {indicio.resumo} Valor: {reais(indicio.valor_centavos)}"
            for pontos, motivo in indicio.confianca_json:
                yield f"  {pontos:+d} {motivo}"
            fontes = select(RegistroBruto).join(Evidencia).where(Evidencia.indicio_id == indicio.id)
            for fonte in sessao.scalars(fontes.order_by(RegistroBruto.id)):
                yield f"  {fonte.url_fonte}" + (f" ({fonte.consulta})" if fonte.consulta else "")


def _versao_atual(sessao: Session, regra: ArquivoDeRegra) -> Regra:
    """Uma regra que mudou vira outra versão, e os indícios dela passam por nova revisão."""
    atual = sessao.scalar(select(Regra).filter_by(codigo=regra.codigo, ativa=1))
    if atual is not None and atual.sql_sha256 in {regra.sha256, *regra.continua}:
        for campo in ("titulo", "fundamento", "ressalva", "gravidade"):
            setattr(atual, campo, getattr(regra, campo))
        atual.sql_sha256 = regra.sha256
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
        gravidade=regra.gravidade,
        sql_sha256=regra.sha256,
        ativa=1,
    )
    sessao.add(nova)
    sessao.flush()
    return nova


def _agora() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")
