"""Coleta de um conjunto e gravação no banco: arquivo, registros originais e dados padronizados."""

import hashlib
import json
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urljoin

from sqlalchemy import Engine, delete, insert, select, update
from sqlalchemy.orm import Session, joinedload

from fiscaliza import banco as bd
from fiscaliza.cadastro import Prefeitura
from fiscaliza.coletores import COLETORES, cgu, receita
from fiscaliza.coletores.registro import Registro
from fiscaliza.modelos import (
    ArquivoOrigem,
    Coleta,
    Contato,
    Contrato,
    ContratoVersao,
    Empresa,
    Pessoa,
    RegistroBruto,
    Sancao,
    SancaoVersao,
    ServidorMes,
    Socio,
)
from fiscaliza.normalizar import nome_busca
from fiscaliza.receita.carga import base_atual, mes_carregado
from fiscaliza.receita.config import Config


def _agora() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


class SemBaseDaReceita(RuntimeError):
    pass


@dataclass
class Resultado:
    total: int = 0
    novos: int = 0
    alterados: int = 0
    sumidos: int = 0


def baixar_conjunto(
    banco: Engine, prefeitura: Prefeitura, conjunto: str, periodo: str, pasta: Path, completo: bool = False
) -> int:
    """Baixa um conjunto do portal e guarda o original. `completo` abre de novo todas as páginas."""
    coletor = COLETORES[prefeitura.provedor]
    with Session(banco) as sessao, sessao.begin():
        fonte_id = bd.registrar_fonte(sessao, prefeitura).id
        conhecidos = {} if completo else _conhecidos(sessao, fonte_id, conjunto)
    return _baixar(
        banco,
        fonte_id=fonte_id,
        conjunto=conjunto,
        periodo=periodo,
        pasta=pasta,
        nome=f"prefeituras/{prefeitura.ibge}/{conjunto}-{periodo}",
        extensao=coletor.EXTENSAO[conjunto],
        url=urljoin(prefeitura.url_base, prefeitura.paginas[conjunto]),
        baixar=lambda caminho: coletor.baixar(prefeitura, conjunto, periodo, caminho, conhecidos),
    )


def gravar_conjunto(banco: Engine, prefeitura: Prefeitura, coleta_id: int, pasta: Path) -> Resultado:
    """Lê o arquivo de uma coleta e grava no banco o que mudou."""
    coletor = COLETORES[prefeitura.provedor]

    def gravar(sessao: Session, coleta: Coleta, arquivo: ArquivoOrigem) -> Resultado:
        conhecidos = _conhecidos(sessao, coleta.fonte_id, coleta.conjunto)
        caminho = pasta / arquivo.caminho
        registros = _ler(coletor.ler(prefeitura, coleta.conjunto, coleta.periodo, caminho, conhecidos))
        funcao = {"contratos": _gravar_contratos, "servidores": _gravar_servidores}[coleta.conjunto]
        return funcao(sessao, prefeitura, coleta.fonte_id, coleta.id, arquivo.id, coleta.periodo, registros)

    return _gravar(banco, coleta_id, gravar)


def sancoes_gravadas(banco: Engine, lista: str, periodo: str) -> bool:
    """Diz se a lista desta data já entrou no banco."""
    with Session(banco) as sessao:
        consulta = select(Coleta.id).filter_by(conjunto=lista, periodo=periodo, situacao="ok")
        return sessao.scalar(consulta.limit(1)) is not None


def baixar_sancoes(banco: Engine, lista: str, periodo: str, pasta: Path) -> int:
    with Session(banco) as sessao, sessao.begin():
        fonte_id = bd.registrar_fonte_nacional(sessao, "cgu-sancoes", cgu.URL_BASE).id
    return _baixar(
        banco,
        fonte_id=fonte_id,
        conjunto=lista,
        periodo=periodo,
        pasta=pasta,
        nome=f"{lista.lower()}/{lista.lower()}-{periodo}",
        extensao=".zip",
        url=cgu.pagina(lista),
        baixar=lambda caminho: cgu.baixar(lista, periodo, caminho),
    )


def gravar_sancoes(banco: Engine, coleta_id: int, pasta: Path) -> Resultado:
    def gravar(sessao: Session, coleta: Coleta, arquivo: ArquivoOrigem) -> Resultado:
        registros = _ler(cgu.ler(coleta.conjunto, pasta / arquivo.caminho))
        return _gravar_sancoes(sessao, coleta.conjunto, coleta.id, arquivo.id, registros)

    return _gravar(banco, coleta_id, gravar)


def baixar_cadastros(banco: Engine, ibge: str, pasta: Path) -> int | None:
    """Consulta na base da Receita os fornecedores da prefeitura que faltam ou mudaram de mês.

    Também traz de novo os que foram copiados antes de o programa ler os sócios.
    Devolve None se todos já estão no banco com o mês da base em uso.
    """
    config = Config(pasta / "receita-federal")
    base, mes = base_atual(config.pasta), mes_carregado(config.pasta)
    if base is None:
        raise SemBaseDaReceita("A base da Receita ainda não foi carregada")
    atualizadas = select(Empresa.pessoa_id).where(Empresa.referencia == mes, Empresa.socios.is_not(None))
    with Session(banco) as sessao, sessao.begin():
        cnpjs = sessao.scalars(
            select(Pessoa.documento)
            .join(Contrato, Contrato.fornecedor_id == Pessoa.id)
            .where(Contrato.prefeitura_ibge == ibge, Pessoa.tipo == "PJ", Pessoa.id.not_in(atualizadas))
            .distinct()
        ).all()
        if not cnpjs:
            return None
        fonte_id = bd.registrar_fonte_nacional(sessao, "receita-cnpj", config.pagina_da_fonte).id
    return _baixar(
        banco,
        fonte_id=fonte_id,
        conjunto=receita.CONJUNTO,
        periodo=mes,
        pasta=pasta,
        nome=f"receita-federal/fornecedores/{ibge}-{mes}",
        extensao=".json",
        url=config.pagina_da_fonte,
        baixar=lambda caminho: receita.baixar(base, cnpjs, caminho),
    )


def gravar_cadastros(banco: Engine, coleta_id: int, pasta: Path) -> Resultado:
    def gravar(sessao: Session, coleta: Coleta, arquivo: ArquivoOrigem) -> Resultado:
        return _gravar_cadastros(sessao, arquivo.id, _ler(receita.ler(pasta / arquivo.caminho)))

    return _gravar(banco, coleta_id, gravar)


def _baixar(
    banco: Engine, *, fonte_id, conjunto, periodo, pasta: Path, nome, extensao, url, baixar: Callable
) -> int:
    """Guarda o arquivo como veio e devolve o número da coleta, que segue em andamento até ser gravada."""
    with Session(banco) as sessao, sessao.begin():
        coleta = Coleta(fonte_id=fonte_id, conjunto=conjunto, periodo=periodo, inicio=_agora())
        sessao.add(coleta)
        sessao.flush()
        coleta_id = coleta.id
    caminho = pasta / f"{nome}-coleta{coleta_id}{extensao}"
    caminho.parent.mkdir(parents=True, exist_ok=True)
    with _registrar_falha(banco, coleta_id):
        baixar(caminho)
        with Session(banco) as sessao, sessao.begin():
            sessao.add(
                ArquivoOrigem(
                    coleta_id=coleta_id,
                    url=url,
                    caminho=caminho.relative_to(pasta).as_posix(),
                    sha256=hashlib.sha256(caminho.read_bytes()).hexdigest(),
                    baixado_em=_agora(),
                )
            )
    return coleta_id


def _gravar(banco: Engine, coleta_id: int, gravar: Callable) -> Resultado:
    # Tudo ou nada: um arquivo com problema não deixa o banco pela metade, e a etapa pode ser repetida.
    with _registrar_falha(banco, coleta_id), Session(banco) as sessao, sessao.begin():
        arquivo = sessao.scalars(select(ArquivoOrigem).filter_by(coleta_id=coleta_id)).one()
        resultado = gravar(sessao, sessao.get_one(Coleta, coleta_id), arquivo)
        _encerrar(sessao, coleta_id, "ok")
    return resultado


def _ler(registros: Iterable[Registro]) -> list[Registro]:
    if not (lidos := list(registros)):
        raise ValueError("A fonte não devolveu nenhum registro")
    return lidos


@contextmanager
def _registrar_falha(banco: Engine, coleta_id: int) -> Iterator[None]:
    try:
        yield
    except BaseException as erro:
        with Session(banco) as sessao, sessao.begin():
            _encerrar(sessao, coleta_id, "erro", f"{type(erro).__name__}: {erro}")
        raise


def _encerrar(sessao: Session, coleta_id: int, situacao: str, erro: str | None = None) -> None:
    coleta = sessao.get_one(Coleta, coleta_id)
    coleta.situacao, coleta.erro, coleta.fim = situacao, erro, _agora()


def _conhecidos(sessao: Session, fonte_id: int, conjunto: str) -> dict[str, dict]:
    if conjunto != "contratos":
        return {}
    return {chave: c.registro.dados_json for chave, c in _contratos_gravados(sessao, fonte_id).items()}


def _contratos_gravados(sessao: Session, fonte_id: int) -> dict[str, Contrato]:
    consulta = select(Contrato).where(Contrato.fonte_id == fonte_id).options(joinedload(Contrato.registro))
    return {contrato.chave_fonte: contrato for contrato in sessao.scalars(consulta)}


def _gravar_contratos(
    sessao: Session, prefeitura, fonte_id, coleta_id, arquivo_id, ano, registros
) -> Resultado:
    gravados = _contratos_gravados(sessao, fonte_id)
    resultado = Resultado(total=len(registros))
    for registro in registros:
        campos = dict(registro.dados)
        contrato = gravados.get(campos["chave_fonte"])
        if contrato is None:
            resultado.novos += 1
            contrato = Contrato(fonte_id=fonte_id, prefeitura_ibge=prefeitura.ibge)
        elif contrato.registro.dados_json == registro.original:
            contrato.ultima_coleta_id, contrato.sumiu_em = coleta_id, None
            continue
        else:
            resultado.alterados += 1
        original = RegistroBruto(**_original(arquivo_id, registro))
        campos |= {
            "fornecedor": _pessoa(sessao, **campos.pop("fornecedor")),
            "registro": original,
            "ultima_coleta_id": coleta_id,
            "sumiu_em": None,
        }
        for campo, valor in campos.items():
            setattr(contrato, campo, valor)
        contrato.versoes.append(ContratoVersao(registro=original, coleta_id=coleta_id))
        sessao.add(contrato)
    sessao.flush()
    resultado.sumidos = sessao.execute(
        update(Contrato)
        .where(
            Contrato.fonte_id == fonte_id,
            Contrato.numero.endswith(f"/{ano}"),
            Contrato.ultima_coleta_id != coleta_id,
            Contrato.sumiu_em.is_(None),
        )
        .values(sumiu_em=_agora())
        .execution_options(synchronize_session=False)
    ).rowcount
    return resultado


def _gravar_servidores(
    sessao: Session, prefeitura, fonte_id, coleta_id, arquivo_id, mes, registros
) -> Resultado:
    """A planilha é a folha inteira do mês. Se algo mudou, ela substitui a anterior."""
    resultado = Resultado(total=len(registros))
    do_mes = (ServidorMes.fonte_id == fonte_id, ServidorMes.mes == mes)
    originais = select(RegistroBruto.dados_json).join(ServidorMes).where(*do_mes)
    anterior = Counter(_json(original) for original in sessao.scalars(originais))
    atual = Counter(_json(registro.original) for registro in registros)
    # Sem matrícula na planilha, uma linha alterada conta como uma nova e uma sumida.
    resultado.novos = (atual - anterior).total()
    resultado.sumidos = (anterior - atual).total()
    if atual == anterior:
        return resultado
    sessao.execute(delete(ServidorMes).where(*do_mes))
    # São milhares de linhas: grava em lote, sem criar um objeto para cada uma.
    registro_ids = sessao.scalars(
        insert(RegistroBruto).returning(RegistroBruto.id, sort_by_parameter_order=True),
        [_original(arquivo_id, registro) for registro in registros],
    ).all()
    sessao.execute(
        insert(ServidorMes),
        [
            {
                **registro.dados,
                "nome_busca": nome_busca(registro.dados["nome"]),
                "mes": mes,
                "prefeitura_ibge": prefeitura.ibge,
                "fonte_id": fonte_id,
                "registro_id": registro_id,
            }
            for registro, registro_id in zip(registros, registro_ids, strict=True)
        ],
    )
    return resultado


def _gravar_sancoes(sessao: Session, lista, coleta_id, arquivo_id, registros) -> Resultado:
    gravadas = {
        sancao.codigo: sancao
        for sancao in sessao.scalars(
            select(Sancao).where(Sancao.lista == lista).options(joinedload(Sancao.registro))
        )
    }
    # São dezenas de milhares de linhas: procura as pessoas em memória, não uma a uma no banco.
    pessoas = {_chave_da_pessoa(p.tipo, p.documento, p.nome_busca): p for p in sessao.scalars(select(Pessoa))}
    resultado = Resultado(total=len(registros))
    for registro in registros:
        campos = dict(registro.dados)
        sancao = gravadas.get(campos["codigo"])
        if sancao is not None and sancao.registro.dados_json == registro.original:
            sancao.ultima_coleta_id, sancao.sumiu_em = coleta_id, None
            continue
        if sancao is None:
            resultado.novos += 1
            sancao = Sancao()
        else:
            resultado.alterados += 1
        dados_pessoa = campos.pop("pessoa")
        busca = nome_busca(dados_pessoa["nome"])
        chave = _chave_da_pessoa(dados_pessoa["tipo"], dados_pessoa["documento"], busca)
        if chave not in pessoas:
            pessoas[chave] = Pessoa(**dados_pessoa, nome_busca=busca)
        original = RegistroBruto(**_original(arquivo_id, registro))
        campos |= {
            "pessoa": pessoas[chave],
            "registro": original,
            "ultima_coleta_id": coleta_id,
            "sumiu_em": None,
        }
        for campo, valor in campos.items():
            setattr(sancao, campo, valor)
        sancao.versoes.append(SancaoVersao(registro=original, coleta_id=coleta_id))
        sessao.add(sancao)
    sessao.flush()
    resultado.sumidos = sessao.execute(
        update(Sancao)
        .where(Sancao.lista == lista, Sancao.ultima_coleta_id != coleta_id, Sancao.sumiu_em.is_(None))
        .values(sumiu_em=_agora())
        .execution_options(synchronize_session=False)
    ).rowcount
    return resultado


def _gravar_cadastros(sessao: Session, arquivo_id, registros) -> Resultado:
    resultado = Resultado(total=len(registros))
    for registro in registros:
        campos = registro.dados
        pessoa = sessao.scalars(select(Pessoa).filter_by(tipo="PJ", documento=campos["cnpj"])).one()
        empresa = sessao.get(Empresa, pessoa.id)
        if empresa is None:
            resultado.novos += 1
            empresa = Empresa(pessoa_id=pessoa.id)
            sessao.add(empresa)
        elif empresa.registro.dados_json != registro.original:
            resultado.alterados += 1
        for campo in ("abertura", "situacao", "cnae", "referencia"):
            setattr(empresa, campo, campos[campo])
        # Um arquivo baixado por uma versão anterior não traz os sócios.
        socios = {s["busca"]: s for s in campos.get("socios", [])}
        empresa.socios = len(socios) if "socios" in campos else None
        empresa.registro = RegistroBruto(**_original(arquivo_id, registro))
        sessao.flush()
        sessao.execute(delete(Socio).filter_by(empresa_id=pessoa.id))
        if socios:
            sessao.execute(insert(Socio), [s | {"empresa_id": pessoa.id} for s in socios.values()])
        sessao.execute(delete(Contato).filter_by(empresa_id=pessoa.id))
        # Dois CPFs mascarados podem ficar iguais, então a chave é conferida de novo.
        contatos = {(c["tipo"], c["busca"]): c for c in campos["contatos"]}
        if contatos:
            sessao.execute(insert(Contato), [c | {"empresa_id": pessoa.id} for c in contatos.values()])
    return resultado


def _json(valor: object) -> str:
    return json.dumps(valor, ensure_ascii=False)


def _original(arquivo_id: int, registro: Registro) -> dict:
    return {
        "arquivo_id": arquivo_id,
        "linha": registro.linha,
        "dados_json": registro.original,
        "url_fonte": registro.url_fonte,
        "consulta": registro.consulta,
    }


def _chave_da_pessoa(tipo: str, documento: str | None, busca: str) -> tuple:
    # Empresa se identifica pelo CNPJ. CPF mascarado e falta de documento dependem também do nome.
    return (tipo, documento) if tipo == "PJ" else (tipo, documento, busca)


def _pessoa(sessao: Session, tipo: str, documento: str | None, nome: str | None) -> Pessoa | None:
    if not nome:
        return None
    busca = nome_busca(nome)
    consulta = select(Pessoa).filter_by(tipo=tipo, documento=documento)
    if tipo != "PJ":
        consulta = consulta.filter_by(nome_busca=busca)
    pessoa = sessao.scalar(consulta)
    if pessoa is None:
        pessoa = Pessoa(tipo=tipo, documento=documento, nome=nome, nome_busca=busca)
        sessao.add(pessoa)
    return pessoa
