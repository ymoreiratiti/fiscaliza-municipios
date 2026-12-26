"""Tabelas do banco. Dinheiro em centavos, datas em AAAA-MM-DD, CNPJ e CPF como texto.

Para mudar uma tabela, altere a classe e gere a migration: veja "Mudar o banco" no README.
As views `indicio_fonte` e `indicio_publicavel` existem só nas migrations.
"""

import json

from sqlalchemy import CheckConstraint, ForeignKey, Index, MetaData, Text, UniqueConstraint, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship
from sqlalchemy.types import TypeDecorator


class Json(TypeDecorator):
    """JSON guardado como texto legível, com acentos."""

    impl = Text
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return json.dumps(value, ensure_ascii=False)

    def process_result_value(self, value, dialect):
        return None if value is None else json.loads(value)


class Base(DeclarativeBase):
    # Restrição sem nome não pode ser alterada por uma migration.
    metadata = MetaData(
        naming_convention={
            "uq": "uq_%(table_name)s_%(column_0_N_name)s",
            "ck": "ck_%(table_name)s_%(constraint_name)s",
            "fk": "fk_%(table_name)s_%(column_0_name)s",
            "pk": "pk_%(table_name)s",
        }
    )
    type_annotation_map = {str: Text}


def _ref(tabela_e_coluna: str, **opcoes):
    return mapped_column(ForeignKey(tabela_e_coluna), **opcoes)


# 1. CADASTRO: prefeituras e provedores


class Provedor(Base):
    __tablename__ = "provedor"

    id: Mapped[int] = mapped_column(primary_key=True)
    codigo: Mapped[str] = mapped_column(unique=True)  # abaco, govbr
    nome: Mapped[str]


class Prefeitura(Base):
    __tablename__ = "prefeitura"

    ibge: Mapped[str] = mapped_column(primary_key=True)
    nome: Mapped[str]
    uf: Mapped[str]
    cnpj: Mapped[str | None]


class Fonte(Base):
    """Um portal de prefeitura, o PNCP, a Receita..."""

    __tablename__ = "fonte"
    __table_args__ = (CheckConstraint("json_valid(config_json)", name="config_json"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    codigo: Mapped[str] = mapped_column(unique=True)
    prefeitura_ibge: Mapped[str | None] = _ref("prefeitura.ibge")
    provedor_id: Mapped[int | None] = _ref("provedor.id")
    url_base: Mapped[str]
    config_json: Mapped[dict] = mapped_column(Json, server_default="{}")  # nomes das páginas

    provedor: Mapped[Provedor | None] = relationship()


# 2. ORIGEM: o que foi baixado, sem alterar


class Coleta(Base):
    __tablename__ = "coleta"
    __table_args__ = (CheckConstraint("situacao IN ('em_andamento','ok','erro')", name="situacao"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    fonte_id: Mapped[int] = _ref("fonte.id")
    conjunto: Mapped[str]
    periodo: Mapped[str]  # AAAA ou AAAA-MM
    inicio: Mapped[str]
    fim: Mapped[str | None]
    situacao: Mapped[str] = mapped_column(server_default="em_andamento")
    erro: Mapped[str | None]

    fonte: Mapped[Fonte] = relationship()


class ArquivoOrigem(Base):
    __tablename__ = "arquivo_origem"

    id: Mapped[int] = mapped_column(primary_key=True)
    coleta_id: Mapped[int] = _ref("coleta.id")
    url: Mapped[str]
    caminho: Mapped[str]
    sha256: Mapped[str]
    baixado_em: Mapped[str]


class RegistroBruto(Base):
    """Cada registro, como veio."""

    __tablename__ = "registro_bruto"
    __table_args__ = (
        UniqueConstraint("arquivo_id", "linha"),
        CheckConstraint("json_valid(dados_json)", name="dados_json"),
        CheckConstraint("url_fonte LIKE 'http%'", name="url_fonte"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    arquivo_id: Mapped[int] = _ref("arquivo_origem.id")
    linha: Mapped[int]
    dados_json: Mapped[object] = mapped_column(Json, nullable=False)
    url_fonte: Mapped[str]  # página onde qualquer pessoa confere o registro
    consulta: Mapped[str | None]  # filtros a preencher, quando a página não abre direto no registro


# 3. DADOS PADRONIZADOS: iguais para qualquer provedor


class Pessoa(Base):
    """Empresa ou pessoa física."""

    __tablename__ = "pessoa"
    __table_args__ = (
        CheckConstraint("tipo IN ('PJ','PF','?')", name="tipo"),
        Index(
            "pessoa_pj", "documento", unique=True, sqlite_where=text("tipo = 'PJ' AND documento IS NOT NULL")
        ),
        # Nome sem documento: um registro por nome, até alguém identificar o CNPJ
        Index("pessoa_sem_documento", "nome_busca", unique=True, sqlite_where=text("tipo = '?'")),
        Index(
            "pessoa_pf",
            "documento",
            "nome_busca",
            unique=True,
            sqlite_where=text("tipo = 'PF' AND documento IS NOT NULL"),
        ),
        Index("pessoa_nome", "nome_busca"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    tipo: Mapped[str]
    documento: Mapped[str | None]  # CNPJ completo ou CPF mascarado
    nome: Mapped[str]
    nome_busca: Mapped[str]


class Identificacao(Base):
    """Diz que um nome é de um CNPJ, e como se chegou a isso."""

    __tablename__ = "identificacao"
    __table_args__ = (
        UniqueConstraint("de_pessoa_id", "para_pessoa_id"),
        CheckConstraint("metodo IN ('documento','nome_exato','nome_parecido','ia','manual')", name="metodo"),
        CheckConstraint("confianca IN ('alta','media','baixa')", name="confianca"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    de_pessoa_id: Mapped[int] = _ref("pessoa.id")
    para_pessoa_id: Mapped[int] = _ref("pessoa.id")
    metodo: Mapped[str]
    confianca: Mapped[str]
    revisado: Mapped[int] = mapped_column(server_default=text("0"))


class Empresa(Base):
    """O que a Receita diz de um fornecedor. `situacao` nula significa que o CNPJ não está na base."""

    __tablename__ = "empresa"

    pessoa_id: Mapped[int] = _ref("pessoa.id", primary_key=True)
    abertura: Mapped[str | None]
    situacao: Mapped[str | None]
    cnae: Mapped[str | None]
    referencia: Mapped[str]  # mês da base da Receita
    socios: Mapped[int | None]  # quantos a base traz; nulo se o cadastro foi copiado sem os sócios
    registro_id: Mapped[int] = _ref("registro_bruto.id")

    pessoa: Mapped[Pessoa] = relationship()
    registro: Mapped["RegistroBruto"] = relationship()
    quadro: Mapped[list["Socio"]] = relationship(order_by="Socio.nome")


class Contato(Base):
    """Endereço, telefone ou e-mail do cadastro da empresa, num formato que permite comparar."""

    __tablename__ = "contato"
    __table_args__ = (
        CheckConstraint("tipo IN ('email','telefone','endereco','predio')", name="tipo"),
        Index("contato_busca", "tipo", "busca"),
    )

    empresa_id: Mapped[int] = _ref("empresa.pessoa_id", primary_key=True)
    tipo: Mapped[str] = mapped_column(primary_key=True)  # predio é o endereço sem o complemento
    busca: Mapped[str] = mapped_column(primary_key=True)
    texto: Mapped[str]
    empresas: Mapped[int]  # quantas empresas ativas no país usam o mesmo


class Socio(Base):
    """Sócio, administrador ou dirigente que o cadastro da empresa informa."""

    __tablename__ = "socio"
    __table_args__ = (CheckConstraint("tipo IN ('PJ','PF')", name="tipo"), Index("socio_busca", "busca"))

    empresa_id: Mapped[int] = _ref("empresa.pessoa_id", primary_key=True)
    # Pessoa: parte visível do CPF e nome. Empresa: os 8 primeiros caracteres do CNPJ.
    busca: Mapped[str] = mapped_column(primary_key=True)
    tipo: Mapped[str]
    nome: Mapped[str]
    documento: Mapped[str | None]  # como a Receita publica; estrangeiro pode não ter
    qualificacao: Mapped[str | None]
    entrada: Mapped[str | None]
    empresas: Mapped[int]  # de quantas empresas ativas no país é sócio
    sobrenome: Mapped[str | None]
    sobrenome_socios: Mapped[int | None]  # quantos registros de sócio no país têm o mesmo

    @property
    def identificado(self) -> bool:
        return self.documento not in (None, "***000000**")


class Sancao(Base):
    __tablename__ = "sancao"
    __table_args__ = (UniqueConstraint("lista", "codigo"), Index("sancao_pessoa", "pessoa_id"))

    id: Mapped[int] = mapped_column(primary_key=True)
    pessoa_id: Mapped[int] = _ref("pessoa.id")
    lista: Mapped[str]  # CEIS ou CNEP
    codigo: Mapped[str]
    tipo: Mapped[str | None]
    abrangencia: Mapped[str | None]
    fundamento: Mapped[str | None]
    orgao: Mapped[str | None]
    orgao_uf: Mapped[str | None]
    orgao_esfera: Mapped[str | None]
    inicio: Mapped[str | None]
    fim: Mapped[str | None]
    ultima_coleta_id: Mapped[int] = _ref("coleta.id")
    sumiu_em: Mapped[str | None]  # a lista só traz sanções vigentes; as que saem ficam guardadas aqui
    registro_id: Mapped[int] = _ref("registro_bruto.id")

    pessoa: Mapped[Pessoa] = relationship()
    registro: Mapped[RegistroBruto] = relationship()
    versoes: Mapped[list["SancaoVersao"]] = relationship()


class SancaoVersao(Base):
    """Uma linha por mudança na punição, como prazo ou abrangência; o conteúdo está em registro_bruto."""

    __tablename__ = "sancao_versao"

    sancao_id: Mapped[int] = _ref("sancao.id", primary_key=True)
    registro_id: Mapped[int] = _ref("registro_bruto.id", primary_key=True)
    coleta_id: Mapped[int] = _ref("coleta.id")

    registro: Mapped[RegistroBruto] = relationship()


class Licitacao(Base):
    """Também guarda dispensa, inexigibilidade e credenciamento. `modalidade` diz qual é."""

    __tablename__ = "licitacao"
    __table_args__ = (UniqueConstraint("fonte_id", "chave_fonte"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    prefeitura_ibge: Mapped[str] = _ref("prefeitura.ibge")
    fonte_id: Mapped[int] = _ref("fonte.id")
    chave_fonte: Mapped[str]
    numero: Mapped[str]
    modalidade: Mapped[str | None]
    competitiva: Mapped[int | None]  # 1 se os participantes disputam entre si; nulo se não se sabe
    amparo: Mapped[str | None]
    objeto: Mapped[str | None]
    ramo: Mapped[str | None]
    data: Mapped[str | None]
    valor_centavos: Mapped[int | None]
    ultima_coleta_id: Mapped[int] = _ref("coleta.id")
    sumiu_em: Mapped[str | None]
    registro_id: Mapped[int] = _ref("registro_bruto.id")

    registro: Mapped[RegistroBruto] = relationship()
    versoes: Mapped[list["LicitacaoVersao"]] = relationship()


class LicitacaoVersao(Base):
    """Uma linha por mudança na licitação ou nos participantes; o conteúdo está em registro_bruto."""

    __tablename__ = "licitacao_versao"

    licitacao_id: Mapped[int] = _ref("licitacao.id", primary_key=True)
    registro_id: Mapped[int] = _ref("registro_bruto.id", primary_key=True)
    coleta_id: Mapped[int] = _ref("coleta.id")

    registro: Mapped[RegistroBruto] = relationship()


class Participante(Base):
    __tablename__ = "participante"

    licitacao_id: Mapped[int] = _ref("licitacao.id", primary_key=True)
    pessoa_id: Mapped[int] = _ref("pessoa.id", primary_key=True)
    venceu: Mapped[int | None]  # algum lote ou a licitação inteira
    habilitacao: Mapped[str | None]


class Proposta(Base):
    """O que cada participante disputou. Em pregão, a fonte pode trazer só as propostas vencedoras."""

    __tablename__ = "proposta"

    licitacao_id: Mapped[int] = _ref("licitacao.id", primary_key=True)
    pessoa_id: Mapped[int] = _ref("pessoa.id", primary_key=True)
    lote: Mapped[str] = mapped_column(primary_key=True)  # lote, item ou "global"
    valor_centavos: Mapped[int | None]
    venceu: Mapped[int]


class Contrato(Base):
    __tablename__ = "contrato"
    __table_args__ = (
        UniqueConstraint("fonte_id", "chave_fonte"),
        Index("contrato_fornecedor", "fornecedor_id", "inicio"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    prefeitura_ibge: Mapped[str] = _ref("prefeitura.ibge")
    fonte_id: Mapped[int] = _ref("fonte.id")
    chave_fonte: Mapped[str]
    numero: Mapped[str]
    licitacao_id: Mapped[int | None] = _ref("licitacao.id")
    fornecedor_id: Mapped[int | None] = _ref("pessoa.id")
    objeto: Mapped[str | None]
    ramo: Mapped[str | None]
    inicio: Mapped[str | None]
    fim: Mapped[str | None]
    valor_centavos: Mapped[int | None]
    situacao: Mapped[str | None]
    ultima_coleta_id: Mapped[int] = _ref("coleta.id")  # última vez em que apareceu no portal
    sumiu_em: Mapped[str | None]  # quando deixou de aparecer; volta a nulo se reaparecer
    registro_id: Mapped[int] = _ref("registro_bruto.id")

    fornecedor: Mapped[Pessoa | None] = relationship()
    licitacao: Mapped[Licitacao | None] = relationship()
    registro: Mapped[RegistroBruto] = relationship()
    versoes: Mapped[list["ContratoVersao"]] = relationship()


class ContratoVersao(Base):
    """Uma linha por mudança; o conteúdo está em registro_bruto."""

    __tablename__ = "contrato_versao"

    contrato_id: Mapped[int] = _ref("contrato.id", primary_key=True)
    registro_id: Mapped[int] = _ref("registro_bruto.id", primary_key=True)
    coleta_id: Mapped[int] = _ref("coleta.id")

    registro: Mapped[RegistroBruto] = relationship()


class Aditivo(Base):
    __tablename__ = "aditivo"

    id: Mapped[int] = mapped_column(primary_key=True)
    contrato_id: Mapped[int] = _ref("contrato.id")
    data: Mapped[str | None]
    tipo: Mapped[str | None]
    valor_centavos: Mapped[int | None]
    novo_fim: Mapped[str | None]
    registro_id: Mapped[int | None] = _ref("registro_bruto.id")


class Despesa(Base):
    __tablename__ = "despesa"
    __table_args__ = (
        CheckConstraint("fase IN ('empenhado','liquidado','pago')", name="fase"),
        Index("despesa_credor", "credor_id", "data"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    prefeitura_ibge: Mapped[str] = _ref("prefeitura.ibge")
    fonte_id: Mapped[int] = _ref("fonte.id")
    empenho: Mapped[str | None]
    fase: Mapped[str]
    data: Mapped[str | None]
    orgao: Mapped[str | None]
    credor_id: Mapped[int | None] = _ref("pessoa.id")
    contrato_id: Mapped[int | None] = _ref("contrato.id")
    valor_centavos: Mapped[int]
    registro_id: Mapped[int] = _ref("registro_bruto.id")


class ServidorMes(Base):
    """O portal não traz CPF: fica o nome, sem afirmar quem é a pessoa."""

    __tablename__ = "servidor_mes"
    __table_args__ = (
        Index("servidor_mes_nome", "nome_busca"),
        Index("servidor_mes_periodo", "fonte_id", "mes"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    prefeitura_ibge: Mapped[str] = _ref("prefeitura.ibge")
    fonte_id: Mapped[int] = _ref("fonte.id")
    mes: Mapped[str]
    nome: Mapped[str]
    nome_busca: Mapped[str]
    pessoa_id: Mapped[int | None] = _ref("pessoa.id")
    cargo: Mapped[str | None]
    tipo: Mapped[str | None]
    lotacao: Mapped[str | None]
    basico_centavos: Mapped[int | None]
    bruto_centavos: Mapped[int | None]
    liquido_centavos: Mapped[int | None]
    registro_id: Mapped[int] = _ref("registro_bruto.id")


# 4. REGRAS E INDÍCIOS


class Parametro(Base):
    """Limites legais que mudam com o tempo."""

    __tablename__ = "parametro"

    codigo: Mapped[str] = mapped_column(primary_key=True)
    inicio: Mapped[str] = mapped_column(primary_key=True)
    fim: Mapped[str | None]
    valor: Mapped[int]
    fundamento: Mapped[str]


class Regra(Base):
    __tablename__ = "regra"
    __table_args__ = (UniqueConstraint("codigo", "versao"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    codigo: Mapped[str]
    versao: Mapped[int]
    titulo: Mapped[str]
    fundamento: Mapped[str | None]
    ressalva: Mapped[str]
    gravidade: Mapped[int] = mapped_column(server_default=text("0"))  # pontos na nota de relevância
    sql_sha256: Mapped[str]
    ativa: Mapped[int] = mapped_column(server_default=text("1"))


class Execucao(Base):
    __tablename__ = "execucao"

    id: Mapped[int] = mapped_column(primary_key=True)
    regra_id: Mapped[int] = _ref("regra.id")
    prefeitura_ibge: Mapped[str | None] = _ref("prefeitura.ibge")
    inicio: Mapped[str]
    fim: Mapped[str | None]
    achados: Mapped[int | None]
    nao_avaliados: Mapped[int | None]  # faltou um dado para decidir


class Indicio(Base):
    __tablename__ = "indicio"
    __table_args__ = (
        UniqueConstraint("regra_id", "chave"),
        CheckConstraint("confianca BETWEEN 0 AND 100", name="confianca"),
        CheckConstraint("json_valid(confianca_json)", name="confianca_json"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    regra_id: Mapped[int] = _ref("regra.id")
    chave: Mapped[str]
    prefeitura_ibge: Mapped[str] = _ref("prefeitura.ibge")
    pessoa_id: Mapped[int | None] = _ref("pessoa.id")
    resumo: Mapped[str]
    valor_centavos: Mapped[int | None]
    confianca: Mapped[int]
    confianca_json: Mapped[list] = mapped_column(Json)  # pontos e motivo de cada parte da nota
    primeira_execucao_id: Mapped[int] = _ref("execucao.id")
    ultima_execucao_id: Mapped[int] = _ref("execucao.id")


class Evidencia(Base):
    """De quais linhas originais saiu o indício."""

    __tablename__ = "evidencia"

    indicio_id: Mapped[int] = _ref("indicio.id", primary_key=True)
    registro_id: Mapped[int] = _ref("registro_bruto.id", primary_key=True)


class Dossie(Base):
    """PDF gerado com os indícios aprovados de um caso. Um caso é uma regra, uma prefeitura e uma pessoa."""

    __tablename__ = "dossie"

    id: Mapped[int] = mapped_column(primary_key=True)
    regra_codigo: Mapped[str]
    prefeitura_ibge: Mapped[str] = _ref("prefeitura.ibge")
    pessoa_id: Mapped[int] = _ref("pessoa.id")
    criado_em: Mapped[str]
    caminho: Mapped[str]
    sha256: Mapped[str]

    envio: Mapped["Envio | None"] = relationship()


class DossieIndicio(Base):
    __tablename__ = "dossie_indicio"

    dossie_id: Mapped[int] = _ref("dossie.id", primary_key=True)
    indicio_id: Mapped[int] = _ref("indicio.id", primary_key=True)


class Envio(Base):
    """O envio é feito à mão, no site do órgão. Aqui fica só o registro."""

    __tablename__ = "envio"

    dossie_id: Mapped[int] = _ref("dossie.id", primary_key=True)
    orgao: Mapped[str]
    enviado_em: Mapped[str]
    protocolo: Mapped[str | None]
    respondido_em: Mapped[str | None]
    resposta: Mapped[str | None]


class Revisao(Base):
    """Histórico; vale a mais recente."""

    __tablename__ = "revisao"
    __table_args__ = (CheckConstraint("decisao IN ('aprovado','descartado','em_analise')", name="decisao"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    indicio_id: Mapped[int] = _ref("indicio.id")
    data: Mapped[str]
    decisao: Mapped[str]
    motivo: Mapped[str]
