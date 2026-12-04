#!/usr/bin/env python3
"""Sobe o calendário. Uso: python3 iniciar.py"""
import os
import socketserver
from wsgiref.simple_server import WSGIServer, make_server

from calendario.inicio import montar


class Servidor(socketserver.ThreadingMixIn, WSGIServer):
    daemon_threads = True


if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    porta = int(os.environ.get("PORT", "8000"))
    with make_server(host, porta, montar(), server_class=Servidor) as servidor:
        print(f"Calendário em http://{host}:{porta}  (Ctrl+C para parar)")
        print("Sem gestor ainda? Crie o primeiro com: python3 criar_gestor.py")
        try:
            servidor.serve_forever()
        except KeyboardInterrupt:
            pass
