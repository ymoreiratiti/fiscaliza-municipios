"""Cadastro dos fornecedores na Receita, tirado da base nacional que está em `dados/receita-federal/`."""

import json
from collections.abc import Iterable, Iterator
from pathlib import Path

from fiscaliza.coletores.registro import Registro
from fiscaliza.formatos import dia, documento, documento_do_socio
from fiscaliza.normalizar import mascarar_cpfs
from fiscaliza.receita.consulta import cadastros

CONJUNTO = "cadastro-cnpj"
# Página da Receita que mostra endereço, telefone e e-mail de um CNPJ. Pede um captcha.
CARTAO_CNPJ = "https://servicos.receita.fazenda.gov.br/Servicos/cnpjreva/Cnpjreva_Solicitacao.asp?cnpj="
NOMES = {"email": "E-mail", "telefone": "Telefone", "endereco": "Endereço"}


def baixar(base: Path, cnpjs: Iterable[str], destino: Path) -> None:
    """Guarda só o que foi consultado, porque a base inteira é trocada todo mês."""
    destino.write_text(json.dumps(cadastros(base, cnpjs), ensure_ascii=False, indent=1), encoding="utf-8")


def ler(caminho: Path) -> Iterator[Registro]:
    for linha, item in enumerate(mascarar_cpfs(json.loads(caminho.read_text(encoding="utf-8"))), start=1):
        yield Registro(
            linha=linha,
            original=_legivel(item),
            dados=item,
            url_fonte=CARTAO_CNPJ + item["cnpj"],
            consulta=f"CNPJ: {documento(item['cnpj'])}. A página pede para confirmar que você não é um robô."
            f" Os dados são da base pública de {item['referencia']} e podem ter mudado depois.",
        )


def _legivel(item: dict) -> dict:
    campos = {"CNPJ": documento(item["cnpj"]), "Base da Receita": item["referencia"]}
    if item["situacao"] is None:
        return campos | {"Resultado": "CNPJ não encontrado na base"}
    campos |= {
        "Nome empresarial": item["nome"],
        "Situação": item["situacao"],
        "Abertura": dia(item["abertura"]),
        "Atividade principal": item["atividade"] or item["cnae"],
    }
    for tipo, nome in NOMES.items():
        deste = [c for c in item["contatos"] if c["tipo"] == tipo]
        if deste:
            campos[nome] = [f"{c['texto']} (empresas ativas no país: {c['empresas']})" for c in deste]
    if "socios" in item:
        campos["Sócios e dirigentes"] = [_socio(s) for s in item["socios"]] or "Nenhum na base"
    return campos


def _socio(socio: dict) -> str:
    partes = [socio["nome"], documento_do_socio(socio["documento"], socio["tipo"])]
    partes.append(socio["qualificacao"] or "qualificação não informada")
    return ", ".join(partes) + (f" desde {dia(socio['entrada'])}" if socio["entrada"] else "")
