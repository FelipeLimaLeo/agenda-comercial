"""Transporte HTTP de mentira: responde por (método, prefixo da URL) e grava as chamadas."""


class Transporte:
    def __init__(self, respostas):
        self.respostas = respostas      # {(metodo, prefixo): (status, corpo) | [respostas em ordem]}
        self.chamadas = []

    def __call__(self, metodo, url, cabecalhos=None, json=None, formulario=None, tempo=8.0):
        self.chamadas.append({"metodo": metodo, "url": url, "cabecalhos": cabecalhos or {},
                              "json": json, "formulario": formulario})
        for (m, prefixo), resposta in self.respostas.items():
            if m == metodo and url.startswith(prefixo):
                return resposta.pop(0) if isinstance(resposta, list) else resposta
        raise AssertionError(f"chamada inesperada: {metodo} {url}")

    def chamadas_para(self, metodo, prefixo):
        return [c for c in self.chamadas if c["metodo"] == metodo and c["url"].startswith(prefixo)]
