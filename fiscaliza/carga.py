"""Coleta de um conjunto e gravação no banco: arquivo, registros originais e dados padronizados."""

import hashlib
import json
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urljoin

from sqlalchemy import Engine, delete, insert, select, update
from sqlalchemy.orm import Session, joinedload

from fiscaliza import banco as bd
from fiscaliza.cadastro import Prefeitura
from fiscaliza.coletores import COLETORES
from fiscaliza.coletores.registro import Registro
from fiscaliza.modelos import (
    ArquivoOrigem,
    Coleta,
    Contrato,
    ContratoVersao,
    Pessoa,
    RegistroBruto,
    ServidorMes,
)
from fiscaliza.normalizar import nome_busca


def _agora() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass
class Resultado:
    total: int = 0
    novos: int = 0
    alterados: int = 0
    sumidos: int = 0


def coletar(
    banco: Engine,
    prefeitura: Prefeitura,
    conjunto: str,
    periodo: str,
    pasta: Path,
    completo: bool = False,
) -> Resultado:
    """Baixa um conjunto e grava o que mudou. `completo` confere também as páginas de detalhe."""
    coletor = COLETORES[prefeitura.provedor]
    with Session(banco) as sessao, sessao.begin():
        fonte_id = bd.registrar_fonte(sessao, prefeitura).id
        coleta = Coleta(fonte_id=fonte_id, conjunto=conjunto, periodo=periodo, inicio=_agora())
        sessao.add(coleta)
        sessao.flush()
        coleta_id = coleta.id
        conhecidos = {}
        if conjunto == "contratos" and not completo:
            conhecidos = {
                chave: contrato.registro.dados_json
                for chave, contrato in _contratos_gravados(sessao, fonte_id).items()
            }
    caminho = (
        pasta / prefeitura.codigo / f"{conjunto}-{periodo}-coleta{coleta_id}{coletor.EXTENSAO[conjunto]}"
    )
    caminho.parent.mkdir(parents=True, exist_ok=True)
    try:
        coletor.baixar(prefeitura, conjunto, periodo, caminho, conhecidos)
        with Session(banco) as sessao, sessao.begin():
            arquivo = ArquivoOrigem(
                coleta_id=coleta_id,
                url=urljoin(prefeitura.url_base, prefeitura.paginas[conjunto]),
                caminho=caminho.relative_to(pasta).as_posix(),
                sha256=hashlib.sha256(caminho.read_bytes()).hexdigest(),
                baixado_em=_agora(),
            )
            sessao.add(arquivo)
            sessao.flush()
            arquivo_id = arquivo.id
        # Tudo ou nada: um arquivo com problema não deixa o banco pela metade.
        with Session(banco) as sessao, sessao.begin():
            registros = list(coletor.ler(prefeitura, conjunto, periodo, caminho, conhecidos))
            if not registros:
                raise ValueError("O portal não devolveu nenhum registro")
            gravar = {"contratos": _gravar_contratos, "servidores": _gravar_servidores}[conjunto]
            resultado = gravar(sessao, prefeitura, fonte_id, coleta_id, arquivo_id, periodo, registros)
            _encerrar(sessao, coleta_id, "ok")
    except BaseException as erro:
        with Session(banco) as sessao, sessao.begin():
            _encerrar(sessao, coleta_id, "erro", f"{type(erro).__name__}: {erro}")
        raise
    return resultado


def _encerrar(sessao: Session, coleta_id: int, situacao: str, erro: str | None = None) -> None:
    coleta = sessao.get_one(Coleta, coleta_id)
    coleta.situacao, coleta.erro, coleta.fim = situacao, erro, _agora()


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


def _pessoa(sessao: Session, tipo: str, documento: str | None, nome: str | None) -> Pessoa | None:
    if not nome:
        return None
    busca = nome_busca(nome)
    # Empresa se identifica pelo CNPJ. CPF mascarado e falta de documento dependem também do nome.
    filtro = {
        "PJ": {"documento": documento},
        "PF": {"documento": documento, "nome_busca": busca},
        "?": {"nome_busca": busca},
    }[tipo]
    pessoa = sessao.scalar(select(Pessoa).filter_by(tipo=tipo, **filtro))
    if pessoa is None:
        pessoa = Pessoa(tipo=tipo, documento=documento, nome=nome, nome_busca=busca)
        sessao.add(pessoa)
    return pessoa
