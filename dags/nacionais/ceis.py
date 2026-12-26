"""CEIS: empresas e pessoas proibidas de contratar com o poder público."""

from fiscaliza.orquestracao import CEIS
from fiscaliza.punidos import lista_de_punidos

# Segunda-feira, às 3h de Brasília, antes das prefeituras.
dag = lista_de_punidos("CEIS", "CEIS, proibidos de contratar", CEIS, agenda="0 3 * * 1")
