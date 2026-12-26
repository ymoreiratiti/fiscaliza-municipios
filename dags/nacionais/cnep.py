"""CNEP: empresas punidas pela Lei Anticorrupção."""

from fiscaliza.orquestracao import CNEP
from fiscaliza.punidos import lista_de_punidos

# Segunda-feira, às 3h de Brasília, antes das prefeituras.
dag = lista_de_punidos("CNEP", "CNEP, punidos pela Lei Anticorrupção", CNEP, agenda="0 3 * * 1")
