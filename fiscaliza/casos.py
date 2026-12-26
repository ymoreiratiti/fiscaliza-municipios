"""Casos: os indícios atuais agrupados por regra, prefeitura e pessoa, com as fontes de cada um."""

from collections import defaultdict
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from fiscaliza.modelos import (
    ArquivoOrigem,
    Contrato,
    Dossie,
    Evidencia,
    Execucao,
    Indicio,
    Pessoa,
    Prefeitura,
    RegistroBruto,
    Regra,
    Revisao,
    Sancao,
)


@dataclass
class ItemDoCaso:
    indicio: Indicio
    revisao: Revisao | None
    contratos: list[Contrato]
    sancoes: list[Sancao]
    fontes: list[tuple[RegistroBruto, ArquivoOrigem]]

    @property
    def situacao(self) -> str:
        return self.revisao.decisao if self.revisao else "pendente"


@dataclass
class Caso:
    regra: Regra
    prefeitura: Prefeitura
    pessoa: Pessoa
    itens: list[ItemDoCaso] = field(default_factory=list)
    dossies: list[Dossie] = field(default_factory=list)

    @property
    def contratos(self) -> list[Contrato]:
        """Sem repetição: um contrato pode ter mais de um indício."""
        contratos = {c.id: c for item in self.itens for c in item.contratos}
        return sorted(contratos.values(), key=lambda c: c.numero)

    @property
    def sancoes(self) -> list[Sancao]:
        return list({s.id: s for item in self.itens for s in item.sancoes}.values())

    @property
    def fontes(self) -> list[tuple[RegistroBruto, ArquivoOrigem]]:
        return list(
            {registro.id: (registro, arquivo) for i in self.itens for registro, arquivo in i.fontes}.values()
        )

    @property
    def valor_centavos(self) -> int:
        return sum(c.valor_centavos or 0 for c in self.contratos)

    def contar(self, situacao: str) -> int:
        return sum(item.situacao == situacao for item in self.itens)

    def so_aprovados(self) -> "Caso":
        itens = [item for item in self.itens if item.situacao == "aprovado"]
        return Caso(self.regra, self.prefeitura, self.pessoa, itens, self.dossies)


def listar(
    sessao: Session, regra_codigo: str | None = None, ibge: str | None = None, pessoa_id: int | None = None
) -> list[Caso]:
    """Casos da última execução de cada regra ativa. Um indício que deixou de aparecer não entra."""
    ultimas = select(func.max(Execucao.id)).where(Execucao.fim.is_not(None)).group_by(Execucao.regra_id)
    consulta = (
        select(Indicio, Regra, Prefeitura, Pessoa)
        .join(Regra, Regra.id == Indicio.regra_id)
        .join(Prefeitura, Prefeitura.ibge == Indicio.prefeitura_ibge)
        .join(Pessoa, Pessoa.id == Indicio.pessoa_id)
        .where(Regra.ativa == 1, Indicio.ultima_execucao_id.in_(ultimas))
        .order_by(Indicio.chave)
    )
    for coluna, valor in (
        (Regra.codigo, regra_codigo),
        (Prefeitura.ibge, ibge),
        (Pessoa.id, pessoa_id),
    ):
        if valor is not None:
            consulta = consulta.where(coluna == valor)
    linhas = sessao.execute(consulta).all()
    itens = _itens(sessao, [linha.Indicio for linha in linhas])
    casos: dict[tuple, Caso] = {}
    for indicio, regra, prefeitura, pessoa in linhas:
        chave = (regra.codigo, prefeitura.ibge, pessoa.id)
        casos.setdefault(chave, Caso(regra, prefeitura, pessoa)).itens.append(itens[indicio.id])
    for dossie in sessao.scalars(select(Dossie).options(joinedload(Dossie.envio)).order_by(Dossie.id.desc())):
        if caso := casos.get((dossie.regra_codigo, dossie.prefeitura_ibge, dossie.pessoa_id)):
            caso.dossies.append(dossie)
    return sorted(casos.values(), key=lambda caso: -caso.valor_centavos)


def obter(sessao: Session, regra_codigo: str, ibge: str, pessoa_id: int) -> Caso | None:
    casos = listar(sessao, regra_codigo, ibge, pessoa_id)
    return casos[0] if casos else None


def _itens(sessao: Session, indicios: list[Indicio]) -> dict[int, ItemDoCaso]:
    ids = [indicio.id for indicio in indicios]

    def por_indicio(consulta) -> dict[int, list]:
        grupos = defaultdict(list)
        for indicio_id, *valores in sessao.execute(consulta.where(Evidencia.indicio_id.in_(ids))):
            grupos[indicio_id].append(valores[0] if len(valores) == 1 else tuple(valores))
        return grupos

    de = Evidencia.indicio_id
    contratos = por_indicio(
        select(de, Contrato).join(Contrato, Contrato.registro_id == Evidencia.registro_id)
    )
    sancoes = por_indicio(select(de, Sancao).join(Sancao, Sancao.registro_id == Evidencia.registro_id))
    fontes = por_indicio(
        select(de, RegistroBruto, ArquivoOrigem)
        .join(RegistroBruto, RegistroBruto.id == Evidencia.registro_id)
        .join(ArquivoOrigem, ArquivoOrigem.id == RegistroBruto.arquivo_id)
        .order_by(RegistroBruto.id)
    )
    # A revisão mais recente vale.
    revisoes = {
        revisao.indicio_id: revisao
        for revisao in sessao.scalars(select(Revisao).where(Revisao.indicio_id.in_(ids)).order_by(Revisao.id))
    }
    return {
        i.id: ItemDoCaso(i, revisoes.get(i.id), contratos[i.id], sancoes[i.id], fontes[i.id])
        for i in indicios
    }
