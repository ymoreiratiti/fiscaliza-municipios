"""Casos: os indícios atuais agrupados por regra, prefeitura e pessoa, com as fontes de cada um."""

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.orm import Session, joinedload

from fiscaliza.modelos import (
    ArquivoOrigem,
    Contrato,
    Dossie,
    Empresa,
    Evidencia,
    Execucao,
    Indicio,
    Licitacao,
    Pessoa,
    Prefeitura,
    RegistroBruto,
    Regra,
    Revisao,
    Sancao,
    Socio,
)
from fiscaliza.notas import Nota, relevancia

ULTIMAS = (
    select(func.max(Execucao.id))
    .where(Execucao.fim.is_not(None))
    .group_by(Execucao.regra_id, Execucao.prefeitura_ibge)
)


@dataclass
class ItemDoCaso:
    indicio: Indicio
    revisao: Revisao | None
    contratos: list[Contrato]
    licitacoes: list[Licitacao]
    sancoes: list[Sancao]
    empresas: list[Empresa]
    fontes: list[tuple[RegistroBruto, ArquivoOrigem]]

    @property
    def situacao(self) -> str:
        return self.revisao.decisao if self.revisao else "pendente"

    @property
    def confianca(self) -> Nota:
        return Nota(tuple((pontos, motivo) for pontos, motivo in self.indicio.confianca_json))


@dataclass
class NoQuadro:
    """Uma pessoa ou empresa e o papel dela em cada fornecedor do caso."""

    socio: Socio
    papeis: list[tuple[Pessoa, Socio]] = field(default_factory=list)

    @property
    def em_comum(self) -> bool:
        return len(self.papeis) > 1


@dataclass
class Caso:
    regra: Regra
    prefeitura: Prefeitura
    pessoa: Pessoa
    itens: list[ItemDoCaso] = field(default_factory=list)
    dossies: list[Dossie] = field(default_factory=list)
    outras_regras: int = 0
    """Regras diferentes desta que também apontam algum fornecedor do caso."""

    @property
    def fornecedores(self) -> list[Pessoa]:
        """A pessoa do caso e, quando a regra compara fornecedores, os outros. Filiais não se repetem."""
        pessoas = {_empresa(self.pessoa): self.pessoa}
        contratados = [contrato.fornecedor for contrato in self.contratos if contrato.fornecedor]
        for pessoa in [*contratados, *(empresa.pessoa for empresa in self.empresas)]:
            pessoas.setdefault(_empresa(pessoa), pessoa)
        return list(pessoas.values())

    @property
    def nome(self) -> str:
        *antes, ultimo = [pessoa.nome for pessoa in self.fornecedores]
        return f"{', '.join(antes)} e {ultimo}" if antes else ultimo

    @property
    def descartado(self) -> bool:
        return self.contar("descartado") == len(self.itens)

    @property
    def _validos(self) -> list[ItemDoCaso]:
        """O que você descartou não conta nas notas, a não ser que tenha descartado tudo."""
        return [item for item in self.itens if item.situacao != "descartado"] or self.itens

    @property
    def confianca(self) -> Nota:
        """A do indício mais forte."""
        return max((item.confianca for item in self._validos), key=lambda nota: nota.valor)

    @property
    def relevancia(self) -> Nota:
        o_que = "valor do que venceram" if self.licitacoes else "valor dos contratos"
        nota = (_somar(self._validos), self.regra.gravidade, self.outras_regras, o_que)
        return relevancia(*nota, sem_disputa=self._sem_disputa)

    @property
    def _sem_disputa(self) -> bool:
        """Se nenhum contrato dos fornecedores ligados veio de disputa entre concorrentes.

        Um contrato sem tipo conhecido pode ter vindo de uma. As outras regras não dependem disso: a empresa
        punida não pode nem ser credenciada, e a das licitações já olha só as que têm disputa.
        """
        contratos = {c.id: c for item in self._validos for c in item.contratos}.values()
        return (
            self.regra.codigo == "fornecedores-ligados"
            and bool(contratos)
            and all(c.licitacao and c.licitacao.competitiva == 0 for c in contratos)
        )

    @property
    def ordem(self) -> tuple:
        """Primeiro os casos altos nas duas notas. Os descartados vão para o fim."""
        return self.descartado, -self.confianca.valor * self.relevancia.valor, -self.valor_centavos, self.nome

    @property
    def contratos(self) -> list[Contrato]:
        """Sem repetição: um contrato pode ter mais de um indício."""
        contratos = {c.id: c for item in self.itens for c in item.contratos}
        return sorted(contratos.values(), key=lambda c: c.numero)

    @property
    def licitacoes(self) -> list[Licitacao]:
        licitacoes = {x.id: x for item in self.itens for x in item.licitacoes}
        return sorted(licitacoes.values(), key=lambda x: x.chave_fonte)

    @property
    def sancoes(self) -> list[Sancao]:
        return list({s.id: s for item in self.itens for s in item.sancoes}.values())

    def depois_de(self, sancao: Sancao, dia: str) -> list[Contrato]:
        """Contratos apontados por esta punição que começaram depois do dia."""
        return [
            contrato
            for item in self.itens
            if sancao in item.sancoes
            for contrato in item.contratos
            if contrato.inicio and contrato.inicio > dia
        ]

    @property
    def empresas(self) -> list[Empresa]:
        return list({e.pessoa_id: e for item in self.itens for e in item.empresas}.values())

    @property
    def quadro(self) -> list[NoQuadro]:
        """Sócios e dirigentes dos fornecedores. Quem está em mais de um vem primeiro."""
        fornecedores = {_empresa(p): p for p in self.fornecedores}
        pessoas: dict[str, NoQuadro] = {}
        for raiz, unidade in {_empresa(e.pessoa): e for e in self.empresas}.items():
            for socio in unidade.quadro:
                # Sem CPF ou CNPJ, o mesmo nome em duas empresas pode ser de duas pessoas.
                chave = socio.busca if socio.identificado else f"{raiz} {socio.busca}"
                pessoas.setdefault(chave, NoQuadro(socio)).papeis.append((fornecedores[raiz], socio))
        return sorted(pessoas.values(), key=lambda p: (-len(p.papeis), p.socio.nome))

    @property
    def fontes(self) -> list[tuple[RegistroBruto, ArquivoOrigem]]:
        return list(
            {registro.id: (registro, arquivo) for i in self.itens for registro, arquivo in i.fontes}.values()
        )

    @property
    def anexos(self) -> list[tuple[RegistroBruto, ArquivoOrigem]]:
        """O cadastro da Receita já aparece inteiro no corpo do dossiê."""
        no_corpo = {empresa.registro_id for empresa in self.empresas}
        return [(registro, arquivo) for registro, arquivo in self.fontes if registro.id not in no_corpo]

    @property
    def valor_centavos(self) -> int:
        return _somar(self.itens)

    def contar(self, situacao: str) -> int:
        return sum(item.situacao == situacao for item in self.itens)

    def so_aprovados(self) -> "Caso":
        itens = [item for item in self.itens if item.situacao == "aprovado"]
        return Caso(self.regra, self.prefeitura, self.pessoa, itens, self.dossies, self.outras_regras)


def _somar(itens: list[ItemDoCaso]) -> int:
    """Um contrato pode estar em mais de um indício e conta uma vez.

    Na regra de licitações, vale o que o par venceu, tenha ou não virado contrato.
    """
    contratos = {c.id: c.valor_centavos or 0 for item in itens if not item.licitacoes for c in item.contratos}
    vencido = sum(item.indicio.valor_centavos or 0 for item in itens if item.licitacoes)
    return sum(contratos.values()) + vencido


def _empresa(pessoa: Pessoa) -> str | int:
    """Matriz e filiais são a mesma empresa: têm a mesma raiz de CNPJ."""
    return pessoa.documento[:8] if pessoa.tipo == "PJ" and pessoa.documento else pessoa.id


def listar(sessao: Session) -> list[Caso]:
    """Casos da última execução de cada regra ativa em cada prefeitura.

    Um indício que deixou de aparecer não entra.
    """
    consulta = (
        select(Indicio, Regra, Prefeitura, Pessoa)
        .join(Regra, Regra.id == Indicio.regra_id)
        .join(Prefeitura, Prefeitura.ibge == Indicio.prefeitura_ibge)
        .join(Pessoa, Pessoa.id == Indicio.pessoa_id)
        .where(Regra.ativa == 1, Indicio.ultima_execucao_id.in_(ULTIMAS))
        .order_by(Indicio.chave)
    )
    linhas = sessao.execute(consulta).all()
    itens = _itens(sessao, [linha.Indicio for linha in linhas])
    casos: dict[tuple, Caso] = {}
    for indicio, regra, prefeitura, pessoa in linhas:
        chave = (regra.codigo, prefeitura.ibge, pessoa.id)
        casos.setdefault(chave, Caso(regra, prefeitura, pessoa)).itens.append(itens[indicio.id])
    for dossie in sessao.scalars(select(Dossie).options(joinedload(Dossie.envio)).order_by(Dossie.id.desc())):
        if caso := casos.get((dossie.regra_codigo, dossie.prefeitura_ibge, dossie.pessoa_id)):
            caso.dossies.append(dossie)
    _contar_outras_regras(casos.values())
    return sorted(casos.values(), key=lambda caso: caso.ordem)


def _contar_outras_regras(casos: Iterable[Caso]) -> None:
    regras = defaultdict(set)
    chaves = {id(caso): [(caso.prefeitura.ibge, _empresa(p)) for p in caso.fornecedores] for caso in casos}
    for caso in casos:
        if not caso.descartado:
            for chave in chaves[id(caso)]:
                regras[chave].add(caso.regra.codigo)
    for caso in casos:
        apontam = set().union(*(regras[chave] for chave in chaves[id(caso)]))
        caso.outras_regras = len(apontam - {caso.regra.codigo})


def obter(sessao: Session, regra_codigo: str, ibge: str, pessoa_id: int) -> Caso | None:
    # Lê todos porque a relevância depende do que as outras regras apontam.
    procurado = (regra_codigo, ibge, pessoa_id)
    return next(
        (c for c in listar(sessao) if (c.regra.codigo, c.prefeitura.ibge, c.pessoa.id) == procurado), None
    )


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
    licitacoes = por_indicio(
        select(de, Licitacao).join(Licitacao, Licitacao.registro_id == Evidencia.registro_id)
    )
    sancoes = por_indicio(select(de, Sancao).join(Sancao, Sancao.registro_id == Evidencia.registro_id))
    empresas = por_indicio(select(de, Empresa).join(Empresa, Empresa.registro_id == Evidencia.registro_id))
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
        i.id: ItemDoCaso(
            i,
            revisoes.get(i.id),
            contratos[i.id],
            licitacoes[i.id],
            sancoes[i.id],
            empresas[i.id],
            fontes[i.id],
        )
        for i in indicios
    }
