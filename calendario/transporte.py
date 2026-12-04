"""Chamadas HTTP aos serviços de agenda. Nunca registra corpo, cabeçalhos nem tokens."""
import http.client
import json as _json
import urllib.error
import urllib.parse
import urllib.request

from .rodizio import ConsultaFalhou


def pedir(metodo, url, cabecalhos=None, json=None, formulario=None, tempo=8.0):
    """Devolve (status, corpo JSON). Falha de rede ou de resposta vira ConsultaFalhou."""
    cabecalhos = dict(cabecalhos or {})
    corpo = None
    if json is not None:
        corpo = _json.dumps(json).encode()
        cabecalhos["Content-Type"] = "application/json"
    elif formulario is not None:
        corpo = urllib.parse.urlencode(formulario).encode()
        cabecalhos["Content-Type"] = "application/x-www-form-urlencoded"
    requisicao = urllib.request.Request(url, data=corpo, headers=cabecalhos, method=metodo)
    try:
        with urllib.request.urlopen(requisicao, timeout=tempo) as resposta:
            status, bruto = resposta.status, resposta.read()
    except urllib.error.HTTPError as erro:
        status, bruto = erro.code, erro.read()
    except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException):
        raise ConsultaFalhou("sem resposta do serviço de agenda") from None
    try:
        corpo_json = _json.loads(bruto) if bruto else {}
    except ValueError:
        return status, {}
    return status, (corpo_json if isinstance(corpo_json, dict) else {})
