"""Coleta de um conjunto e gravação no banco: arquivo, registros originais e dados padronizados."""

import hashlib
import json
import logging
import time
import zipfile
from collections import Counter
from collections.abc import Callable, Iterable, Iterator
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from http.client import HTTPException
from pathlib import Path
from urllib.parse import urljoin

from sqlalchemy import Engine, delete, insert, or_, select, update
from sqlalchemy.orm import Session, joinedload

from fiscaliza import banco as bd
from fiscaliza import tipo_no_pdf
from fiscaliza.cadastro import Cidade, Prefeitura
from fiscaliza.coletores import COLETORES, cgu, licitacon, receita
from fiscaliza.coletores.registro import LayoutInesperado, Registro
from fiscaliza.modelos import (
    ArquivoOrigem,
    Coleta,
    Contato,
    Contrato,
    ContratoVersao,
    Empresa,
    Fonte,
    Licitacao,
    LicitacaoVersao,
    Participante,
    Pessoa,
    Proposta,
    RegistroBruto,
    Sancao,
    SancaoVersao,
    ServidorMes,
    Socio,
)
from fiscaliza.modelos import Prefeitura as PrefeituraNoBanco
from fiscaliza.normalizar import nome_busca
from fiscaliza.receita.carga import base_atual, mes_carregado
from fiscaliza.receita.config import Config

PDFS = "contratos-pdf"
registro_de_execucao = logging.getLogger(__name__)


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
        resultado = funcao(
            sessao, prefeitura, coleta.fonte_id, coleta.id, arquivo.id, coleta.periodo, registros
        )
        if coleta.conjunto == "contratos":
            _ligar_contratos(sessao, prefeitura.ibge)
        return resultado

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


def _periodo_das_licitacoes(desde: str, publicado: str) -> str:
    return f"{desde} a {publicado}"


def licitacoes_gravadas(banco: Engine, ibge: str, desde: str, publicado: str) -> bool:
    """Diz se o arquivo desta data, com este ano inicial, já entrou no banco."""
    with Session(banco) as sessao:
        consulta = (
            select(Coleta.id)
            .join(Fonte)
            .where(
                Fonte.codigo == f"licitacon-{ibge}",
                Coleta.periodo == _periodo_das_licitacoes(desde, publicado),
                Coleta.situacao == "ok",
            )
        )
        return sessao.scalar(consulta.limit(1)) is not None


def baixar_licitacoes(
    banco: Engine, cidade: Cidade, orgao: str, desde: str, publicado: str, pasta: Path
) -> int:
    with Session(banco) as sessao, sessao.begin():
        fonte_id = bd.registrar_fonte_da_cidade(sessao, "licitacon", cidade, licitacon.URL_BASE).id
    return _baixar(
        banco,
        fonte_id=fonte_id,
        conjunto=licitacon.CONJUNTO,
        periodo=_periodo_das_licitacoes(desde, publicado),
        pasta=pasta,
        nome=f"licitacon/{cidade.ibge}/licitacoes-{publicado}",
        extensao=".zip",
        url=licitacon.endereco(orgao),
        baixar=lambda caminho: licitacon.baixar(orgao, caminho),
    )


def gravar_licitacoes(banco: Engine, coleta_id: int, pasta: Path) -> Resultado:
    def gravar(sessao: Session, coleta: Coleta, arquivo: ArquivoOrigem) -> Resultado:
        desde = coleta.periodo[:4]
        cnpj = sessao.get_one(PrefeituraNoBanco, coleta.fonte.prefeitura_ibge).cnpj
        registros = _ler(licitacon.ler(pasta / arquivo.caminho, desde, cnpj))
        resultado = _gravar_licitacoes(sessao, coleta.fonte, coleta.id, arquivo.id, desde, registros)
        _ligar_contratos(sessao, coleta.fonte.prefeitura_ibge)
        return resultado

    return _gravar(banco, coleta_id, gravar)


def baixar_pdfs(banco: Engine, prefeitura: Prefeitura, pasta: Path) -> int | None:
    """Guarda o PDF dos contratos que nenhuma licitação do tribunal explica. Cada PDF é baixado uma vez.

    Devolve None se não há o que baixar.
    """
    coletor = COLETORES[prefeitura.provedor]
    if not hasattr(coletor, "baixar_anexo"):
        return None
    with Session(banco) as sessao, sessao.begin():
        fonte_id = bd.registrar_fonte(sessao, prefeitura).id
        faltam = _pdfs_que_faltam(sessao, fonte_id, coletor.anexo_do_contrato)
    if not faltam:
        return None

    def baixar(caminho: Path) -> None:
        indice, ultimo_erro = [], None
        with zipfile.ZipFile(caminho, "w", zipfile.ZIP_DEFLATED) as pacote:
            for item in faltam:
                try:
                    pdf = coletor.baixar_anexo(item["url"], item["anexo"])
                except (OSError, HTTPException, LayoutInesperado) as erro:
                    # Um PDF fora do ar não impede os outros. Ele é tentado de novo na próxima vez.
                    registro_de_execucao.warning("PDF do contrato %s não veio: %s", item["numero"], erro)
                    ultimo_erro = erro
                    continue
                pacote.writestr(f"{item['contrato']}.pdf", pdf)
                indice.append(item)
                time.sleep(coletor.PAUSA_S)
            pacote.writestr("indice.json", json.dumps(indice, ensure_ascii=False))
        if not indice:
            raise ultimo_erro

    return _baixar(
        banco,
        fonte_id=fonte_id,
        conjunto=PDFS,
        periodo=_agora()[:10],
        pasta=pasta,
        nome=f"prefeituras/{prefeitura.ibge}/{PDFS}",
        extensao=".zip",
        url=urljoin(prefeitura.url_base, prefeitura.paginas["contratos"]),
        baixar=baixar,
    )


def _pdfs_que_faltam(sessao: Session, fonte_id: int, anexo_do_contrato: Callable) -> list[dict]:
    consulta = (
        select(Contrato)
        .outerjoin(Contrato.licitacao)
        .where(
            Contrato.fonte_id == fonte_id,
            Contrato.sumiu_em.is_(None),
            # O tipo lido num PDF é da mesma fonte do contrato. O do tribunal é de outra, e vale mais.
            or_(Contrato.licitacao_id.is_(None), Licitacao.fonte_id == fonte_id),
        )
        .options(joinedload(Contrato.registro), joinedload(Contrato.licitacao).joinedload(Licitacao.registro))
        .order_by(Contrato.id)
    )
    faltam = []
    for contrato in sessao.scalars(consulta):
        anexo = anexo_do_contrato(contrato.registro.dados_json)
        lido = contrato.licitacao and contrato.licitacao.registro.dados_json["anexo"]
        if anexo and anexo != lido:
            url = contrato.registro.url_fonte
            faltam.append(
                {"contrato": contrato.chave_fonte, "numero": contrato.numero, "anexo": anexo, "url": url}
            )
    return faltam


def gravar_pdfs(banco: Engine, coleta_id: int, pasta: Path) -> Resultado:
    """Lê o tipo de contratação em cada PDF e liga ao contrato. Sem resposta também é gravada."""

    def gravar(sessao: Session, coleta: Coleta, arquivo: ArquivoOrigem) -> Resultado:
        registros = _ler(_tipos_nos_pdfs(pasta / arquivo.caminho))
        resultado = _gravar_cada_licitacao(sessao, coleta.fonte, coleta.id, arquivo.id, registros)
        _ligar_contratos(sessao, coleta.fonte.prefeitura_ibge)
        return resultado

    return _gravar(banco, coleta_id, gravar)


def _tipos_nos_pdfs(caminho: Path) -> Iterator[Registro]:
    with zipfile.ZipFile(caminho) as pacote:
        for linha, item in enumerate(json.loads(pacote.read("indice.json")), start=1):
            achado = asdict(tipo_no_pdf.ler(pacote.read(f"{item['contrato']}.pdf")))
            trecho = achado.pop("trecho")
            yield Registro(
                linha=linha,
                original={"contrato": item["contrato"], "anexo": item["anexo"], "trecho": trecho, **achado},
                dados={"chave_fonte": f"pdf-{item['contrato']}", "participantes": [], **achado},
                url_fonte=item["url"],
            )


def baixar_cadastros(banco: Engine, ibge: str, pasta: Path) -> int | None:
    """Consulta na base da Receita quem vendeu ou disputou licitação e falta no banco, ou mudou de mês.

    Também traz de novo os que foram copiados antes de o programa ler os sócios.
    Devolve None se todos já estão no banco com o mês da base em uso.
    """
    config = Config(pasta / "receita-federal")
    base, mes = base_atual(config.pasta), mes_carregado(config.pasta)
    if base is None:
        raise SemBaseDaReceita("A base da Receita ainda não foi carregada")
    atualizadas = select(Empresa.pessoa_id).where(Empresa.referencia == mes, Empresa.socios.is_not(None))
    with Session(banco) as sessao, sessao.begin():
        fornecedores = select(Contrato.fornecedor_id).where(
            Contrato.prefeitura_ibge == ibge, Contrato.fornecedor_id.is_not(None)
        )
        participantes = (
            select(Participante.pessoa_id)
            .join(Licitacao)
            .where(Licitacao.prefeitura_ibge == ibge, Licitacao.competitiva == 1)
        )
        cnpjs = sessao.scalars(
            select(Pessoa.documento).where(
                Pessoa.tipo == "PJ",
                Pessoa.id.in_(fornecedores.union(participantes)),
                Pessoa.id.not_in(atualizadas),
            )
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


def _gravar_licitacoes(sessao: Session, fonte: Fonte, coleta_id, arquivo_id, desde, registros) -> Resultado:
    resultado = _gravar_cada_licitacao(sessao, fonte, coleta_id, arquivo_id, registros)
    resultado.sumidos = sessao.execute(
        update(Licitacao)
        .where(
            Licitacao.fonte_id == fonte.id,
            Licitacao.chave_fonte >= desde,  # a chave começa pelo ano
            Licitacao.ultima_coleta_id != coleta_id,
            Licitacao.sumiu_em.is_(None),
        )
        .values(sumiu_em=_agora())
        .execution_options(synchronize_session=False)
    ).rowcount
    return resultado


def _gravar_cada_licitacao(sessao: Session, fonte: Fonte, coleta_id, arquivo_id, registros) -> Resultado:
    consulta = select(Licitacao).filter_by(fonte_id=fonte.id).options(joinedload(Licitacao.registro))
    gravadas = {licitacao.chave_fonte: licitacao for licitacao in sessao.scalars(consulta)}
    pessoas = {_chave_da_pessoa(p.tipo, p.documento, p.nome_busca): p for p in sessao.scalars(select(Pessoa))}
    resultado = Resultado(total=len(registros))
    for registro in registros:
        campos = dict(registro.dados)
        licitacao = gravadas.get(campos["chave_fonte"])
        if licitacao is not None and licitacao.registro.dados_json == registro.original:
            licitacao.ultima_coleta_id, licitacao.sumiu_em = coleta_id, None
            continue
        if licitacao is None:
            resultado.novos += 1
            licitacao = Licitacao(fonte_id=fonte.id, prefeitura_ibge=fonte.prefeitura_ibge)
        else:
            resultado.alterados += 1
        participantes = campos.pop("participantes")
        original = licitacao.registro
        if original is not None and original.arquivo_id == arquivo_id:
            # O arquivo é o mesmo e só a leitura mudou, numa versão nova do programa: o dado não mudou.
            for campo, valor in _original(arquivo_id, registro).items():
                setattr(original, campo, valor)
        else:
            original = RegistroBruto(**_original(arquivo_id, registro))
            licitacao.versoes.append(LicitacaoVersao(registro=original, coleta_id=coleta_id))
        campos |= {"registro": original, "ultima_coleta_id": coleta_id, "sumiu_em": None}
        for campo, valor in campos.items():
            setattr(licitacao, campo, valor)
        sessao.add(licitacao)
        sessao.flush()
        _trocar_participantes(sessao, licitacao.id, participantes, pessoas)
    return resultado


def _trocar_participantes(sessao: Session, licitacao_id: int, participantes: list[dict], pessoas) -> None:
    sessao.execute(delete(Proposta).filter_by(licitacao_id=licitacao_id))
    sessao.execute(delete(Participante).filter_by(licitacao_id=licitacao_id))
    linhas, propostas = {}, {}
    for participante in participantes:
        dados = participante["pessoa"]
        busca = nome_busca(dados["nome"])
        chave = _chave_da_pessoa(dados["tipo"], dados["documento"], busca)
        if chave not in pessoas:
            pessoas[chave] = Pessoa(**dados, nome_busca=busca)
            sessao.add(pessoas[chave])
            sessao.flush()
        # Dois CPFs mascarados podem ficar iguais, então a chave é conferida de novo.
        ids = {"licitacao_id": licitacao_id, "pessoa_id": pessoas[chave].id}
        linhas[ids["pessoa_id"]] = ids | {
            "venceu": participante["venceu"],
            "habilitacao": participante["habilitacao"],
        }
        for proposta in participante["propostas"]:
            propostas[ids["pessoa_id"], proposta["lote"]] = ids | proposta
    if linhas:
        sessao.execute(insert(Participante), list(linhas.values()))
    if propostas:
        sessao.execute(insert(Proposta), list(propostas.values()))


def _ligar_contratos(sessao: Session, ibge: str) -> None:
    """Liga cada contrato do portal à licitação de onde saiu, por número, ano e contratado.

    Se o tribunal não tem a licitação, vale o tipo lido no PDF do próprio contrato.
    """
    consulta = (
        select(Licitacao.id, RegistroBruto.dados_json)
        .join(RegistroBruto, RegistroBruto.id == Licitacao.registro_id)
        .where(Licitacao.prefeitura_ibge == ibge, Licitacao.sumiu_em.is_(None))
    )
    de_onde, pelo_objeto, no_pdf = {}, {}, {}
    for licitacao_id, original in sessao.execute(consulta):
        if "contrato" in original:
            no_pdf[original["contrato"]] = licitacao_id
            continue
        # Um arquivo gravado por uma versão anterior não traz o objeto.
        for numero, ano, documento, *objeto in original["contratos"]:
            de_onde[int(numero), ano, _raiz(documento)] = licitacao_id
            if objeto and objeto[0]:
                pelo_objeto[int(numero), ano, objeto[0]] = licitacao_id
    contratos = select(Contrato).filter_by(prefeitura_ibge=ibge).options(joinedload(Contrato.fornecedor))
    for contrato in sessao.scalars(contratos):
        numero, _, ano = contrato.numero.partition("/")
        if not numero.isdigit():
            contrato.licitacao_id = no_pdf.get(contrato.chave_fonte)
            continue
        fornecedor = contrato.fornecedor
        documento = fornecedor and fornecedor.documento
        licitacao_id = documento and de_onde.get((int(numero), ano, _raiz(documento)))
        # O tribunal registra o consórcio no nome de uma das empresas, e o portal pode não informar o CNPJ.
        # Nesses casos, vale o mesmo número com o mesmo objeto. Outra diferença de documento não é ignorada.
        if not licitacao_id and (not documento or fornecedor.nome_busca.startswith("CONSORCIO ")):
            objeto = licitacon.inicio_do_objeto(contrato.objeto)
            licitacao_id = pelo_objeto.get((int(numero), ano, objeto))
        contrato.licitacao_id = licitacao_id or no_pdf.get(contrato.chave_fonte)


def _raiz(documento: str | None) -> str | None:
    """O contrato pode estar no nome da matriz numa fonte e no de uma filial em outra."""
    return documento[:8] if documento and "*" not in documento else documento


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
