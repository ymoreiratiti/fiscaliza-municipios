"""Um PDF mínimo, com o texto que o teste pedir."""

import textwrap

ENCHIMENTO = "As partes cumprirão o que está escrito neste contrato fictício. " * 20


def pdf(texto: str) -> bytes:
    linhas = "".join(f"({linha}) Tj T* " for linha in textwrap.wrap(texto, 90))
    conteudo = f"BT /F1 10 Tf 12 TL 40 800 Td {linhas}ET".encode("cp1252")
    objetos = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R"
        b" /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(conteudo), conteudo),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    saida, posicoes = b"%PDF-1.4\n", []
    for numero, objeto in enumerate(objetos, start=1):
        posicoes.append(len(saida))
        saida += b"%d 0 obj\n%s\nendobj\n" % (numero, objeto)
    tabela = b"".join(b"%010d 00000 n \n" % posicao for posicao in posicoes)
    return saida + (
        b"xref\n0 6\n0000000000 65535 f \n%s"
        b"trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF" % (tabela, len(saida))
    )


def contrato_em_pdf(origem: str) -> bytes:
    return pdf(f"{origem}, mediante as cláusulas seguintes: CLÁUSULA PRIMEIRA. {ENCHIMENTO}")
