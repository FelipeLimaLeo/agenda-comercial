"""Senhas: derivação com scrypt e comparação em tempo constante."""
import hashlib
import hmac
import secrets

_N, _R, _P, _TAMANHO = 2 ** 14, 8, 1, 32


def _derivar(senha, sal, n=_N, r=_R, p=_P):
    return hashlib.scrypt(senha.encode(), salt=sal, n=n, r=r, p=p,
                          dklen=_TAMANHO, maxmem=64 * 1024 * 1024)


def hash_senha(senha):
    sal = secrets.token_bytes(16)
    return f"scrypt${_N}${_R}${_P}${sal.hex()}${_derivar(senha, sal).hex()}"


def conferir_senha(senha, guardado):
    try:
        marca, n, r, p, sal, esperado = guardado.split("$")
        if marca != "scrypt":
            return False
        calculado = _derivar(senha, bytes.fromhex(sal), int(n), int(r), int(p))
        return hmac.compare_digest(calculado, bytes.fromhex(esperado))
    except (ValueError, TypeError, AttributeError):
        return False


def senha_provisoria():
    return secrets.token_urlsafe(9)
