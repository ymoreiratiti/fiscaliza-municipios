"""Coleta de um conjunto e gravação no banco: arquivo, registros originais e dados padronizados."""

import hashlib
import json
import sqlite3
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urljoin

from fiscaliza import banco as bd
from fiscaliza.cadastro import Prefeitura
from fiscaliza.coletores import COLETORES
from fiscaliza.coletores.registro import Registro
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
    banco: sqlite3.Connection,
    prefeitura: Prefeitura,
    conjunto: str,
    periodo: str,
    pasta: Path,
    completo: bool = False,
) -> Resultado:
    """Baixa um conjunto e grava o que mudou. `completo` confere também as páginas de detalhe."""
    coletor = COLETORES[prefeitura.provedor]
    with banco:
        fonte_id = bd.registrar_fonte(banco, prefeitura)
        coleta_id = banco.execute(
            "INSERT INTO coleta (fonte_id, conjunto, periodo, inicio) VALUES (?, ?, ?, ?)",
            (fonte_id, conjunto, periodo, _agora()),
        ).lastrowid
    caminho = (
        pasta / prefeitura.codigo / f"{conjunto}-{periodo}-coleta{coleta_id}{coletor.EXTENSAO[conjunto]}"
    )
    caminho.parent.mkdir(parents=True, exist_ok=True)
    conhecidos = {}
    if conjunto == "contratos" and not completo:
        conhecidos = _originais_dos_contratos(banco, fonte_id, periodo)
    try:
        coletor.baixar(prefeitura, conjunto, periodo, caminho, conhecidos)
        with banco:
            arquivo_id = banco.execute(
                "INSERT INTO arquivo_origem (coleta_id, url, caminho, sha256, baixado_em)"
                " VALUES (?, ?, ?, ?, ?)",
                (
                    coleta_id,
                    urljoin(prefeitura.url_base, prefeitura.paginas[conjunto]),
                    caminho.relative_to(pasta).as_posix(),
                    hashlib.sha256(caminho.read_bytes()).hexdigest(),
                    _agora(),
                ),
            ).lastrowid
        # Tudo ou nada: um arquivo com problema não deixa o banco pela metade.
        with banco:
            registros = list(coletor.ler(prefeitura, conjunto, periodo, caminho, conhecidos))
            if not registros:
                raise ValueError("O portal não devolveu nenhum registro")
            gravar = {"contratos": _gravar_contratos, "servidores": _gravar_servidores}[conjunto]
            resultado = gravar(banco, prefeitura, fonte_id, coleta_id, arquivo_id, periodo, registros)
            banco.execute("UPDATE coleta SET situacao = 'ok', fim = ? WHERE id = ?", (_agora(), coleta_id))
    except BaseException as erro:
        with banco:
            banco.execute(
                "UPDATE coleta SET situacao = 'erro', erro = ?, fim = ? WHERE id = ?",
                (f"{type(erro).__name__}: {erro}", _agora(), coleta_id),
            )
        raise
    return resultado


def _originais_dos_contratos(banco, fonte_id: int, ano: str) -> dict[str, dict]:
    return {
        chave: json.loads(dados)
        for chave, dados in banco.execute(
            "SELECT c.chave_fonte, r.dados_json FROM contrato c JOIN registro_bruto r ON r.id = c.registro_id"
            " WHERE c.fonte_id = ? AND c.numero LIKE '%/' || ?",
            (fonte_id, ano),
        )
    }


def _gravar_contratos(banco, prefeitura, fonte_id, coleta_id, arquivo_id, ano, registros) -> Resultado:
    anteriores = _originais_dos_contratos(banco, fonte_id, ano)
    resultado = Resultado(total=len(registros))
    for registro in registros:
        campos = dict(registro.dados)
        chave = campos["chave_fonte"]
        if anteriores.get(chave) == registro.original:
            banco.execute(
                "UPDATE contrato SET ultima_coleta_id = ?, sumiu_em = NULL"
                " WHERE fonte_id = ? AND chave_fonte = ?",
                (coleta_id, fonte_id, chave),
            )
            continue
        if chave in anteriores:
            resultado.alterados += 1
        else:
            resultado.novos += 1
        registro_id = _gravar_original(banco, arquivo_id, registro)
        campos |= {
            "prefeitura_ibge": prefeitura.ibge,
            "fonte_id": fonte_id,
            "registro_id": registro_id,
            "fornecedor_id": _pessoa(banco, **campos.pop("fornecedor")),
            "ultima_coleta_id": coleta_id,
            "sumiu_em": None,
        }
        _inserir(banco, "contrato", campos, chave=("fonte_id", "chave_fonte"))
        banco.execute(
            "INSERT INTO contrato_versao (contrato_id, registro_id, coleta_id)"
            " SELECT id, ?, ? FROM contrato WHERE fonte_id = ? AND chave_fonte = ?",
            (registro_id, coleta_id, fonte_id, chave),
        )
    resultado.sumidos = banco.execute(
        "UPDATE contrato SET sumiu_em = ? WHERE fonte_id = ? AND numero LIKE '%/' || ?"
        " AND ultima_coleta_id <> ? AND sumiu_em IS NULL",
        (_agora(), fonte_id, ano, coleta_id),
    ).rowcount
    return resultado


def _gravar_servidores(banco, prefeitura, fonte_id, coleta_id, arquivo_id, mes, registros) -> Resultado:
    """A planilha é a folha inteira do mês. Se algo mudou, ela substitui a anterior."""
    resultado = Resultado(total=len(registros))
    anterior = Counter(
        linha[0]
        for linha in banco.execute(
            "SELECT r.dados_json FROM servidor_mes s JOIN registro_bruto r ON r.id = s.registro_id"
            " WHERE s.fonte_id = ? AND s.mes = ?",
            (fonte_id, mes),
        )
    )
    atual = Counter(_json(registro.original) for registro in registros)
    # Sem matrícula na planilha, uma linha alterada conta como uma nova e uma sumida.
    resultado.novos = (atual - anterior).total()
    resultado.sumidos = (anterior - atual).total()
    if atual == anterior:
        return resultado
    banco.execute("DELETE FROM servidor_mes WHERE fonte_id = ? AND mes = ?", (fonte_id, mes))
    for registro in registros:
        campos = {
            **registro.dados,
            "nome_busca": nome_busca(registro.dados["nome"]),
            "mes": mes,
            "prefeitura_ibge": prefeitura.ibge,
            "fonte_id": fonte_id,
            "registro_id": _gravar_original(banco, arquivo_id, registro),
        }
        _inserir(banco, "servidor_mes", campos)
    return resultado


def _json(valor: object) -> str:
    return json.dumps(valor, ensure_ascii=False)


def _gravar_original(banco, arquivo_id: int, registro: Registro) -> int:
    return banco.execute(
        "INSERT INTO registro_bruto (arquivo_id, linha, dados_json, url_fonte, consulta)"
        " VALUES (?, ?, ?, ?, ?)",
        (arquivo_id, registro.linha, _json(registro.original), registro.url_fonte, registro.consulta),
    ).lastrowid


def _inserir(banco, tabela: str, campos: dict, chave: tuple[str, ...] = ()) -> None:
    sql = f"INSERT INTO {tabela} ({', '.join(campos)}) VALUES ({', '.join(':' + c for c in campos)})"
    if chave:
        atualizar = ", ".join(f"{c} = excluded.{c}" for c in campos if c not in chave)
        sql += f" ON CONFLICT ({', '.join(chave)}) DO UPDATE SET {atualizar}"
    banco.execute(sql, campos)


def _pessoa(banco, tipo: str, documento: str | None, nome: str | None) -> int | None:
    if not nome:
        return None
    busca = nome_busca(nome)
    # Empresa se identifica pelo CNPJ. CPF mascarado e falta de documento dependem também do nome.
    filtro, valores = {
        "PJ": ("documento = ?", (documento,)),
        "PF": ("documento = ? AND nome_busca = ?", (documento, busca)),
        "?": ("nome_busca = ?", (busca,)),
    }[tipo]
    existente = banco.execute(
        f"SELECT id FROM pessoa WHERE tipo = ? AND {filtro}", (tipo, *valores)
    ).fetchone()
    if existente:
        return existente[0]
    return banco.execute(
        "INSERT INTO pessoa (tipo, documento, nome, nome_busca) VALUES (?, ?, ?, ?)",
        (tipo, documento, nome, busca),
    ).lastrowid
