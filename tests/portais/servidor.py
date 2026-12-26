"""Servidor HTTP local. Quem herda escreve só `responder`."""

import threading
from collections.abc import Mapping
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class Portal:
    cabecalhos: dict[str, str] = {}
    pedido: Mapping[str, str] = {}  # os cabeçalhos do último pedido

    def __enter__(self):
        portal = self

        class Pedido(BaseHTTPRequestHandler):
            def do_GET(self):
                self._atender("")

            def do_HEAD(self):
                self._atender("")

            def do_POST(self):
                self._atender(self.rfile.read(int(self.headers["Content-Length"])).decode())

            def _atender(self, corpo):
                portal.pedido = self.headers
                status, tipo, conteudo = portal.responder(self.path.lstrip("/"), corpo)
                self.send_response(status)
                self.send_header("Content-Type", tipo)
                self.send_header("Content-Length", str(len(conteudo)))
                for nome, valor in portal.cabecalhos.items():
                    self.send_header(nome, valor)
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(conteudo)

            def log_message(self, *_):
                pass

        self._servidor = ThreadingHTTPServer(("127.0.0.1", 0), Pedido)
        self.url = f"http://127.0.0.1:{self._servidor.server_port}/"
        threading.Thread(target=self._servidor.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *_):
        self._servidor.shutdown()
        self._servidor.server_close()

    def responder(self, caminho: str, corpo: str) -> tuple[int, str, bytes]:
        raise NotImplementedError
