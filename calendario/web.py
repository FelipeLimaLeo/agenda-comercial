"""Aplicação WSGI: rotas, login e formulários."""
import hashlib
import hmac
import http.cookies
import logging
import pathlib
import re
import secrets
import threading
import time
from urllib.parse import parse_qs
from wsgiref.util import application_uri

from . import paginas
from .agendas import ReautorizacaoNecessaria
from .contas import senha_provisoria
from .disponibilidade import horarios_livres
from .regras import agora_local, intervalo, validar_data, validar_hora
from .rodizio import ConsultaFalhou, distribuir
from .sincronia import (intervalos_da_agenda, ocupacao_da_agenda, sincronizar,
                        sincronizar_exclusao)
from .regras import ErroValidacao

TAMANHO_MAXIMO = 64_000
DURACAO_SESSAO = 7 * 24 * 3600
JANELA = 600  # segundos
MAX_SENHAS_ERRADAS = 10        # por endereço IP
MAX_ERROS_POR_EMAIL = 100       # por conta, somando todos os endereços
MAX_PEDIDOS = 20
ESTILO = pathlib.Path(__file__).with_name("estilo.css")

MOTIVOS = {200: "OK", 303: "See Other", 400: "Bad Request", 401: "Unauthorized",
           403: "Forbidden", 404: "Not Found", 405: "Method Not Allowed",
           409: "Conflict",
           413: "Content Too Large", 429: "Too Many Requests"}


class Resposta:
    def __init__(self, corpo="", status=200, tipo="text/html; charset=utf-8", extras=()):
        self.corpo, self.status = corpo.encode(), status
        self.cabecalhos = [
            ("Content-Type", tipo),
            ("Content-Length", str(len(self.corpo))),
            ("Cache-Control", "no-store"),
            ("X-Content-Type-Options", "nosniff"),
            ("X-Frame-Options", "DENY"),
            ("Referrer-Policy", "same-origin"),
            ("Content-Security-Policy",
             "default-src 'none'; style-src 'self' 'unsafe-inline'; "
             "form-action 'self'; base-uri 'none'; frame-ancestors 'none'"),
            *extras]


def redirecionar(destino, extras=()):
    return Resposta(status=303, extras=[("Location", destino), *extras])


class Limite:
    """Conta ocorrências por endereço dentro de uma janela de tempo."""

    def __init__(self, maximo):
        self.maximo, self.registros, self.trava = maximo, {}, threading.Lock()

    def _recentes(self, chave):
        agora = time.monotonic()
        return [t for t in self.registros.get(chave, []) if agora - t < JANELA]

    def estourou(self, chave):
        with self.trava:
            return len(self._recentes(chave)) >= self.maximo

    def contar(self, chave):
        with self.trava:
            self.registros[chave] = self._recentes(chave) + [time.monotonic()]


def inteiro(valor):
    """Número de formulário ou endereço; None se vazio ou não numérico."""
    return int(valor) if re.fullmatch(r"[0-9]{1,12}", valor or "") else None


class Pedido:
    def __init__(self, env, confiar_proxy=False):
        self.env = env
        self.metodo = env["REQUEST_METHOD"]
        self.caminho = env.get("PATH_INFO", "/") or "/"
        self.consulta = self._ler(env.get("QUERY_STRING", ""))
        self.ip = env.get("REMOTE_ADDR", "")
        if confiar_proxy:
            # O proxy acrescenta o endereço real no FIM; o começo o cliente pode inventar.
            enderecos = [x.strip() for x in env.get("HTTP_X_FORWARDED_FOR", "").split(",")
                         if x.strip()]
            if enderecos:
                self.ip = enderecos[-1]
        self.https = (env.get("HTTP_X_FORWARDED_PROTO") == "https"
                      or env.get("wsgi.url_scheme") == "https")
        self.dados = {}
        self.listas = {}  # todos os valores de cada campo (caixas de marcar)
        self.grande_demais = False
        if self.metodo == "POST":
            tamanho = inteiro(env.get("CONTENT_LENGTH")) or 0
            if tamanho > TAMANHO_MAXIMO:
                self.grande_demais = True
            else:
                texto = env["wsgi.input"].read(tamanho).decode("utf-8", "replace")
                self.dados = self._ler(texto)
                self.listas = parse_qs(texto, keep_blank_values=True)

    @staticmethod
    def _ler(texto):
        return {k: v[0] for k, v in parse_qs(texto, keep_blank_values=True).items()}

    def endereco_base(self):
        base = application_uri(self.env).rstrip("/")
        return re.sub(r"^http:", "https:", base) if self.https else base


class Aplicacao:
    def __init__(self, banco, segredo, relogio=None, lancar=None, provedores=None,
                 cofre=None, confiar_proxy=False):
        if not segredo:
            raise ValueError("Defina o segredo da sessão.")
        self.banco = banco
        self.chave = hmac.new(segredo, b"sessao", hashlib.sha256).digest()
        self.relogio = relogio or agora_local
        self.lancar = lancar or self._em_segundo_plano
        self.provedores = provedores or {}
        self.cofre = cofre
        if self.provedores and cofre is None:
            raise ValueError("Agendas conectadas exigem o cofre das autorizações.")
        self._ocupacao = (ocupacao_da_agenda(banco, self.provedores, cofre)
                          if self.provedores else None)
        self._intervalos = (intervalos_da_agenda(banco, self.provedores, cofre)
                            if self.provedores else None)
        self._intervalos_guardados = {}
        self.tentativas = Limite(MAX_SENHAS_ERRADAS)
        self.tentativas_email = Limite(MAX_ERROS_POR_EMAIL)
        self.confiar_proxy = confiar_proxy
        self.envios = Limite(MAX_PEDIDOS)
        # (método, endereço, função, acesso): False = público, "qualquer" = logado,
        # "gestor" = só gestor. O perfil é conferido aqui, no servidor.
        self.rotas = [
            ("GET", r"/estilo\.css", self.estilo, False),
            ("GET", r"/entrar", self.tela_entrar, False),
            ("POST", r"/entrar", self.entrar, False),
            ("GET", r"/pedido/([\w-]+)", self.tela_pedido, False),
            ("POST", r"/pedido/([\w-]+)", self.receber_pedido, False),
            ("GET", r"/pedido/([\w-]+)/enviado", self.pedido_enviado, False),
            ("POST", r"/sair", self.sair, "qualquer"),
            ("GET", r"/senha", self.tela_senha, "qualquer"),
            ("POST", r"/senha", self.trocar_senha, "qualquer"),
            ("GET", r"/", self.calendario, "qualquer"),
            ("GET", r"/atividades/nova", self.tela_nova, "gestor"),
            ("POST", r"/atividades/nova", self.criar, "gestor"),
            ("GET", r"/atividades/([0-9]{1,12})", self.tela_editar, "qualquer"),
            ("POST", r"/atividades/([0-9]{1,12})", self.editar, "gestor"),
            ("POST", r"/atividades/([0-9]{1,12})/situacao", self.situacao, "qualquer"),
            ("POST", r"/atividades/([0-9]{1,12})/distribuir", self.distribuir_de_novo, "gestor"),
            ("POST", r"/atividades/([0-9]{1,12})/agenda", self.reenviar_agenda, "gestor"),
            ("POST", r"/atividades/([0-9]{1,12})/excluir", self.excluir, "gestor"),
            ("GET", r"/configuracoes", self.tela_config, "gestor"),
            ("POST", r"/configuracoes", self.salvar_config, "gestor"),
            ("GET", r"/agenda", self.tela_agenda, "qualquer"),
            ("GET", r"/agenda/conectar/([a-z]+)", self.conectar_agenda, "qualquer"),
            ("GET", r"/agenda/retorno/([a-z]+)", self.retorno_agenda, "qualquer"),
            ("POST", r"/agenda/desconectar", self.desconectar_agenda, "qualquer"),
            ("GET", r"/bloqueios", self.tela_bloqueios, "qualquer"),
            ("POST", r"/bloqueios", self.criar_bloqueio, "qualquer"),
            ("POST", r"/bloqueios/([0-9]{1,12})/excluir", self.excluir_bloqueio, "qualquer"),
            ("GET", r"/clientes", self.tela_clientes, "gestor"),
            ("POST", r"/clientes", self.criar_cliente, "gestor"),
            ("POST", r"/clientes/([0-9]{1,12})", self.editar_cliente, "gestor"),
            ("GET", r"/equipe", self.tela_equipe, "gestor"),
            ("POST", r"/equipe", self.criar_colaborador, "gestor"),
            ("POST", r"/equipe/([0-9]{1,12})", self.editar_acesso, "gestor"),
            ("POST", r"/equipe/([0-9]{1,12})/senha", self.redefinir_senha, "gestor"),
            ("POST", r"/equipe/([0-9]{1,12})/remover", self.remover_colaborador, "gestor"),
            ("POST", r"/equipe/([0-9]{1,12})/reativar", self.reativar, "gestor"),
        ]

    def __call__(self, env, iniciar):
        pedido = Pedido(env, self.confiar_proxy)
        so_cabecalhos = pedido.metodo == "HEAD"
        if so_cabecalhos:
            pedido.metodo = "GET"
        resposta = self.atender(pedido)
        iniciar(f"{resposta.status} {MOTIVOS[resposta.status]}", resposta.cabecalhos)
        return [b"" if so_cabecalhos else resposta.corpo]

    def atender(self, p):
        if p.grande_demais:
            return self.aviso("Envio grande demais.", 413)
        caminho_existe = False
        for metodo, padrao, funcao, acesso in self.rotas:
            achado = re.fullmatch(padrao, p.caminho, re.ASCII)
            if not achado:
                continue
            caminho_existe = True
            if metodo != p.metodo:
                continue
            if acesso:
                sessao = self.sessao(p)
                if sessao is None:
                    return redirecionar("/entrar")
                p.usuario, nonce = sessao
                if p.usuario["senha_provisoria"] and p.caminho not in ("/senha", "/sair"):
                    return redirecionar("/senha")
                p.csrf = self.assinar("csrf:" + nonce)
                p.ctx = paginas.Contexto(p.csrf, p.usuario)
                if acesso == "gestor" and p.usuario["perfil"] != "gestor":
                    return self.aviso("Você não tem acesso a esta página.", 403)
                if p.metodo == "POST" and not hmac.compare_digest(
                        p.dados.get("csrf", "").encode(), p.csrf.encode()):
                    return self.aviso("Sua página expirou. Volte, recarregue e tente de novo.", 403)
            return funcao(p, *achado.groups())
        if caminho_existe:
            return self.aviso("Operação não permitida.", 405)
        return self.nao_encontrado()

    # Rodízio

    @staticmethod
    def _em_segundo_plano(tarefa):
        threading.Thread(target=tarefa, daemon=True).start()

    def agora_em_segundo_plano(self, tarefa):
        """Roda `tarefa` fora da resposta; uma falha dela nunca chega ao cliente."""
        def segura():
            try:
                tarefa()
            except Exception:  # noqa: BLE001 - o pedido já está gravado
                logging.getLogger("calendario").exception("falha na distribuição")
        self.lancar(segura)

    def ocupacao_externa(self, usuario, inicio, fim):
        return self._ocupacao(usuario, inicio, fim) if self._ocupacao else False

    def distribuir_agora(self, atividade_id):
        resultado = distribuir(self.banco, atividade_id, self.ocupacao_externa, self.relogio,
                               exigir_agenda=bool(self.provedores))
        self.sincronizar_agora(atividade_id)
        return resultado

    def sincronizar_agora(self, atividade_id):
        if self.provedores:
            sincronizar(self.banco, self.provedores, self.cofre, atividade_id)

    def reenviar_agenda(self, p, ident):
        atual = self.banco.atividade(int(ident))
        if atual is None:
            return self.nao_encontrado()
        try:
            self.sincronizar_agora(atual["id"])
        except Exception:  # noqa: BLE001 - mostra a atividade mesmo se o envio falhar
            logging.getLogger("calendario").exception("falha ao reenviar à agenda")
        return redirecionar(f"/atividades/{atual['id']}")

    def distribuir_de_novo(self, p, ident):
        atual = self.banco.atividade(int(ident))
        if atual is None:
            return self.nao_encontrado()
        self.distribuir_agora(atual["id"])
        return redirecionar(self.mes_de(atual["data"]))

    def aviso(self, mensagem, status):
        return Resposta(paginas.aviso(mensagem), status)

    def nao_encontrado(self):
        return self.aviso("Página não encontrada.", 404)

    def estilo(self, p):
        return Resposta(ESTILO.read_text(encoding="utf-8"), tipo="text/css; charset=utf-8")

    # Sessão

    def assinar(self, mensagem):
        return hmac.new(self.chave, mensagem.encode(), hashlib.sha256).hexdigest()

    def sessao(self, p):
        """Devolve (usuário, nonce) da sessão válida, ou None."""
        cookies = http.cookies.SimpleCookie()
        try:
            cookies.load(p.env.get("HTTP_COOKIE", ""))
        except http.cookies.CookieError:
            return None
        if "sessao" not in cookies:
            return None
        partes = cookies["sessao"].value.split(".")
        if len(partes) != 5:
            return None
        validade, ident, versao, nonce, assinatura = partes
        if not hmac.compare_digest(
                assinatura.encode(),
                self.assinar(f"{validade}.{ident}.{versao}.{nonce}").encode()):
            return None
        if ((inteiro(validade) or 0) <= time.time() or inteiro(ident) is None
                or inteiro(versao) is None):
            return None
        usuario = self.banco.usuario(int(ident))
        if usuario is None or not usuario["ativo"]:
            return None
        if int(versao) != usuario["versao_sessao"]:
            return None  # sessão aberta antes de o gestor redefinir a senha
        return usuario, nonce

    def cookie(self, p, valor, duracao):
        seguro = "; Secure" if p.https else ""
        return ("Set-Cookie", f"sessao={valor}; Path=/; Max-Age={duracao}; "
                              f"HttpOnly; SameSite=Lax{seguro}")

    def tela_entrar(self, p):
        return Resposta(paginas.entrar())

    def entrar(self, p):
        email = p.dados.get("email", "").strip().lower()[:120]
        if self.tentativas.estourou(p.ip) or self.tentativas_email.estourou(email):
            return Resposta(paginas.entrar("Muitas tentativas. Aguarde 10 minutos."), 429)
        usuario = self.banco.autenticar(email, p.dados.get("senha", ""))
        if usuario is None:
            self.tentativas.contar(p.ip)
            self.tentativas_email.contar(email)
            return Resposta(paginas.entrar("E-mail ou senha incorretos."), 401)
        base = (f"{int(time.time()) + DURACAO_SESSAO}.{usuario['id']}."
                f"{usuario['versao_sessao']}.{secrets.token_hex(16)}")
        valor = f"{base}.{self.assinar(base)}"
        return redirecionar("/", [self.cookie(p, valor, DURACAO_SESSAO)])

    def tela_senha(self, p, erro=None):
        return Resposta(paginas.senha(p.ctx, p.usuario["senha_provisoria"], erro),
                        400 if erro else 200)

    def trocar_senha(self, p):
        atual, nova = p.dados.get("atual", ""), p.dados.get("nova", "")
        if self.banco.autenticar(p.usuario["email"], atual) is None:
            return self.tela_senha(p, "A senha atual não confere.")
        if nova != p.dados.get("confirmacao", ""):
            return self.tela_senha(p, "A confirmação é diferente da nova senha.")
        if nova == atual:
            return self.tela_senha(p, "Escolha uma senha diferente da atual.")
        try:
            self.banco.trocar_senha(p.usuario["id"], nova)
        except ErroValidacao as erro:
            return self.tela_senha(p, str(erro))
        return redirecionar("/")

    def sair(self, p):
        return redirecionar("/entrar", [self.cookie(p, "", 0)])

    # Calendário e atividades

    @staticmethod
    def e_gestor(p):
        return p.usuario["perfil"] == "gestor"

    def calendario(self, p):
        # O vendedor só enxerga as próprias atividades, qualquer que seja a URL.
        colaborador = (inteiro(p.consulta.get("colaborador")) if self.e_gestor(p)
                       else p.usuario["id"])
        return Resposta(paginas.calendario(
            self.banco, p.ctx, p.consulta.get("mes"),
            inteiro(p.consulta.get("cliente")), colaborador))

    def formulario(self, p, valores, ident=None, erro=None, status=None,
                   pedir_confirmacao=False):
        atual = self.banco.atividade(ident) if ident else None
        evento = self.banco.evento_da(ident) if ident else None
        return Resposta(
            paginas.atividade(self.banco, p.ctx, valores, atual, erro, pedir_confirmacao,
                              evento),
            status or (400 if erro else 200))

    @staticmethod
    def campos_atividade(dados):
        nomes = ["titulo", "descricao", "data", "hora", "solicitante", "contato"]
        campos = {nome: dados.get(nome, "") for nome in nomes}
        campos["duracao_min"] = inteiro(dados.get("duracao_min"))
        campos["cliente_id"] = inteiro(dados.get("cliente_id"))
        campos["colaborador_id"] = inteiro(dados.get("colaborador_id"))
        return campos

    def tela_nova(self, p):
        return self.formulario(p, {"data": p.consulta.get("data", "")})

    def criar(self, p):
        campos = self.campos_atividade(p.dados)
        conflito = (None if p.dados.get("confirmar") == "1"
                    else self._conflito({**campos, "status": "pendente"}))
        if conflito:
            return self.formulario(p, p.dados, None, conflito, status=409,
                                   pedir_confirmacao=True)
        try:
            ident = self.banco.criar_atividade(**campos)
        except ErroValidacao as erro:
            return self.formulario(p, p.dados, erro=str(erro))
        if self.banco.atividade(ident)["colaborador_id"] is None:
            self.agora_em_segundo_plano(lambda: self.distribuir_agora(ident))
        else:
            self.agora_em_segundo_plano(lambda: self.sincronizar_agora(ident))
        return redirecionar(self.mes_de(p.dados.get("data")))

    @staticmethod
    def mes_de(data):
        data = (data or "").strip()
        return f"/?mes={data[:7]}" if data else "/"

    def tela_editar(self, p, ident):
        atual = self.banco.atividade(int(ident))
        if atual is None or not self.pode_ver(p, atual):
            return self.nao_encontrado()
        if not self.e_gestor(p):
            return Resposta(paginas.minha_atividade(p.ctx, atual))
        return self.formulario(p, atual, atual["id"])

    def pode_ver(self, p, atividade):
        return self.e_gestor(p) or atividade["colaborador_id"] == p.usuario["id"]

    def situacao(self, p, ident):
        atual = self.banco.atividade(int(ident))
        if atual is None or not self.pode_ver(p, atual):
            return self.nao_encontrado()
        try:
            self.banco.atualizar_atividade(atual["id"], status=p.dados.get("status", ""))
        except ErroValidacao as erro:
            return Resposta(paginas.minha_atividade(p.ctx, atual, str(erro)), 400)
        self.agora_em_segundo_plano(lambda: self.sincronizar_agora(atual["id"]))
        return redirecionar(self.mes_de(atual["data"]))

    def editar(self, p, ident):
        ident = int(ident)
        if self.banco.atividade(ident) is None:
            return self.nao_encontrado()
        # Só altera o que veio no formulário.
        campos = {k: v for k, v in self.campos_atividade(p.dados).items() if k in p.dados}
        if "status" in p.dados:
            campos["status"] = p.dados["status"]
        conflito = self.conflito_manual(ident, campos) if p.dados.get("confirmar") != "1" else None
        if conflito:
            return self.formulario(p, p.dados, ident, conflito, status=409,
                                   pedir_confirmacao=True)
        try:
            self.banco.atualizar_atividade(ident, **campos)
        except ErroValidacao as erro:
            return self.formulario(p, p.dados, ident, str(erro))
        self.agora_em_segundo_plano(lambda: self.sincronizar_agora(ident))
        return redirecionar(self.mes_de(self.banco.atividade(ident)["data"]))

    def conflito_manual(self, ident, campos):
        """Aviso quando o novo responsável já tem compromisso no horário; senão None."""
        atual = self.banco.atividade(ident)
        novo = {**atual, **{k: v for k, v in campos.items() if v is not None}}
        mudou = any(novo[k] != atual[k] for k in
                    ("colaborador_id", "data", "hora", "duracao_min"))
        return self._conflito(novo, ident) if mudou else None

    def _conflito(self, novo, ident=None):
        """Aviso quando o responsável já tem compromisso no horário; senão None."""
        dono = novo.get("colaborador_id")
        if dono is None or novo["status"] == "concluida":
            return None
        try:
            janela = intervalo(validar_data(novo["data"]), validar_hora(novo["hora"]),
                               int(novo.get("duracao_min") or self.banco.config()["duracao_padrao"]))
        except (ErroValidacao, ValueError, TypeError):
            return None  # a validação normal acusa o erro
        if not janela or self.banco.usuario(dono) is None:
            return None
        nome = self.banco.usuario(dono)["nome"]
        ocupado = f"{nome} já tem compromisso nesse horário. "
        confirmar = "Marque \"Salvar mesmo assim\" para manter a troca."
        if self.banco.ocupado_no_sistema(dono, *janela, ignorar_atividade=ident):
            return ocupado + confirmar
        if self.provedores and self.banco.agenda_do(dono) is not None:
            try:
                if self.ocupacao_externa({"id": dono}, *janela):
                    return ocupado + confirmar
            except ConsultaFalhou:
                # Nunca presumir "livre" quando a agenda não responde.
                return f"Não foi possível conferir a agenda de {nome}. " + confirmar
        return None

    def excluir(self, p, ident):
        atual = self.banco.atividade(int(ident))
        if atual is None:
            return self.nao_encontrado()
        try:
            sincronizar_exclusao(self.banco, self.provedores, self.cofre, atual["id"])
        except Exception:  # noqa: BLE001 - a exclusão segue mesmo se a agenda falhar
            logging.getLogger("calendario").exception("falha ao apagar o evento")
        self.banco.excluir_atividade(atual["id"])
        return redirecionar(self.mes_de(atual["data"]))

    # Clientes e equipe

    def tela_clientes(self, p, erro=None):
        return Resposta(paginas.clientes(self.banco, p.ctx, p.endereco_base(), erro),
                        400 if erro else 200)

    def criar_cliente(self, p):
        try:
            self.banco.criar_cliente(p.dados.get("nome"), p.dados.get("cor"))
        except ErroValidacao as erro:
            return self.tela_clientes(p, str(erro))
        return redirecionar("/clientes")

    def editar_cliente(self, p, ident):
        if self.banco.cliente(int(ident)) is None:
            return self.nao_encontrado()
        try:
            self.banco.atualizar_cliente(int(ident), p.dados.get("nome"), p.dados.get("cor"))
        except ErroValidacao as erro:
            return self.tela_clientes(p, str(erro))
        return redirecionar("/clientes")

    def tela_equipe(self, p, erro=None, nova_senha=None):
        return Resposta(paginas.equipe(self.banco, p.ctx, erro, nova_senha),
                        400 if erro else 200)

    def criar_colaborador(self, p):
        provisoria = senha_provisoria()
        nome, email = p.dados.get("nome", ""), p.dados.get("email", "")
        try:
            self.banco.criar_usuario(
                nome, email, p.dados.get("perfil"), provisoria, provisoria=True,
                participa_rodizio=bool(p.dados.get("participa")))
        except ErroValidacao as erro:
            return self.tela_equipe(p, str(erro))
        # A senha provisória só existe nesta resposta.
        return self.tela_equipe(p, nova_senha=(nome.strip(), email.strip().lower(), provisoria))

    def editar_acesso(self, p, ident):
        if self.banco.usuario(int(ident)) is None:
            return self.nao_encontrado()
        try:
            self.banco.definir_acesso(int(ident), p.dados.get("email"),
                                      p.dados.get("perfil"), bool(p.dados.get("participa")))
        except ErroValidacao as erro:
            return self.tela_equipe(p, str(erro))
        return redirecionar("/equipe")

    def redefinir_senha(self, p, ident):
        usuario = self.banco.usuario(int(ident))
        if usuario is None:
            return self.nao_encontrado()
        if not usuario["email"]:
            return self.tela_equipe(p, "Cadastre o e-mail antes de gerar a senha.")
        provisoria = senha_provisoria()
        self.banco.trocar_senha(usuario["id"], provisoria, provisoria=True)
        return self.tela_equipe(p, nova_senha=(usuario["nome"], usuario["email"], provisoria))

    def reativar(self, p, ident):
        usuario = self.banco.usuario(int(ident))
        if usuario is None:
            return self.nao_encontrado()
        self.banco.reativar_usuario(usuario["id"])
        return redirecionar("/equipe")

    def remover_colaborador(self, p, ident):
        if int(ident) == p.usuario["id"]:
            return self.tela_equipe(p, "Você não pode remover a si mesmo.")
        abertas = self.banco.abertas_do(int(ident))
        try:
            self.banco.remover_colaborador(int(ident))
        except ErroValidacao as erro:
            return self.tela_equipe(p, str(erro))
        self.agora_em_segundo_plano(
            lambda: [self.distribuir_agora(i) for i in abertas])
        return redirecionar("/equipe")

    # Agenda pessoal (Google, Microsoft)

    def tela_agenda(self, p, erro=None):
        return Resposta(paginas.agenda(p.ctx, self.banco.agenda_do(p.usuario["id"]),
                                       list(self.provedores), erro),
                        400 if erro else 200)

    def conectar_agenda(self, p, nome):
        provedor = self.provedores.get(nome)
        if provedor is None:
            return self.nao_encontrado()
        estado = self.banco.criar_estado_oauth(p.usuario["id"])
        return redirecionar(provedor.url_autorizacao(estado))

    def retorno_agenda(self, p, nome):
        provedor = self.provedores.get(nome)
        if provedor is None:
            return self.nao_encontrado()
        if p.consulta.get("error"):
            return self.tela_agenda(p, "A conexão foi cancelada ou recusada.")
        # O estado prova que quem volta é quem começou, e só vale uma vez.
        if not self.banco.consumir_estado_oauth(p.consulta.get("state", ""), p.usuario["id"]):
            return self.tela_agenda(
                p, "Link de conexão inválido ou expirado. Tente conectar de novo.")
        try:
            conexao = provedor.trocar_codigo(p.consulta.get("code", ""))
        except (ConsultaFalhou, ReautorizacaoNecessaria):
            return self.tela_agenda(p, "Não foi possível concluir a conexão. Tente de novo.")
        self.banco.salvar_agenda(p.usuario["id"], conexao, self.cofre)
        return redirecionar("/agenda")

    def desconectar_agenda(self, p):
        self.banco.remover_agenda(p.usuario["id"])
        return redirecionar("/agenda")

    # Bloqueios de horário

    def tela_bloqueios(self, p, erro=None):
        pessoa = p.usuario["id"]
        if self.e_gestor(p):
            pessoa = inteiro(p.consulta.get("colaborador")) or pessoa
        return Resposta(paginas.bloqueios(p.ctx, self.banco, pessoa, erro),
                        400 if erro else 200)

    def criar_bloqueio(self, p):
        pessoa = inteiro(p.dados.get("colaborador_id")) or p.usuario["id"]
        if pessoa != p.usuario["id"] and not self.e_gestor(p):
            return self.aviso("Você só pode bloquear o seu próprio horário.", 403)
        try:
            inicio = self.momento(p.dados.get("data_inicio"), p.dados.get("hora_inicio"), "o início")
            fim = self.momento(p.dados.get("data_fim"), p.dados.get("hora_fim"), "o fim")
            self.banco.criar_bloqueio(pessoa, inicio, fim, p.dados.get("motivo", ""))
        except ErroValidacao as erro:
            return self.tela_bloqueios(p, str(erro))
        return redirecionar("/bloqueios" + (f"?colaborador={pessoa}" if self.e_gestor(p) else ""))

    @staticmethod
    def momento(data, hora, rotulo):
        data, hora = validar_data(data), validar_hora(hora)
        if not data or not hora:
            raise ErroValidacao(f"Informe o dia e o horário d{rotulo}.")
        return intervalo(data, hora, 15)[0]

    def excluir_bloqueio(self, p, ident):
        bloqueio = self.banco.bloqueio(int(ident))
        if bloqueio is None or (not self.e_gestor(p)
                                and bloqueio["colaborador_id"] != p.usuario["id"]):
            return self.nao_encontrado()
        self.banco.excluir_bloqueio(bloqueio["id"])
        return redirecionar("/bloqueios" + (f"?colaborador={bloqueio['colaborador_id']}"
                                            if self.e_gestor(p) else ""))

    # Configurações do expediente

    def tela_config(self, p, config=None, erro=None):
        return Resposta(paginas.configuracoes(p.ctx, config or self.banco.config(), erro),
                        400 if erro else 200)

    def salvar_config(self, p):
        dias = p.listas.get("dia", [])
        pedido = {"expediente_inicio": p.dados.get("expediente_inicio", ""),
                  "expediente_fim": p.dados.get("expediente_fim", ""),
                  "duracao_padrao": p.dados.get("duracao_padrao", ""),
                  "dias_uteis": ",".join(dias)}
        try:
            self.banco.definir_config(**pedido)
        except ErroValidacao as erro:
            return self.tela_config(p, {**self.banco.config(), **pedido}, str(erro))
        return redirecionar("/configuracoes")

    # Formulário público do cliente

    def _intervalos_recentes(self, usuario, inicio, fim):
        """Guarda a resposta por 1 minuto: o formulário é público e pode ser recarregado."""
        guardado = self._intervalos_guardados.get(usuario["id"])
        if guardado and guardado[1] == (inicio, fim) and time.monotonic() - guardado[0] < 60:
            return guardado[2]
        resposta = self._intervalos(usuario, inicio, fim)
        self._intervalos_guardados[usuario["id"]] = (time.monotonic(), (inicio, fim), resposta)
        return resposta

    def horarios(self):
        return horarios_livres(
            self.banco, self._intervalos_recentes if self.provedores else None,
            self.relogio(), exigir_agenda=bool(self.provedores))

    def tela_pedido(self, p, token):
        cliente = self.banco.cliente_por_token(token)
        if cliente is None:
            return self.nao_encontrado()
        return Resposta(paginas.pedido(cliente, {}, livres=self.horarios()))

    def receber_pedido(self, p, token):
        cliente = self.banco.cliente_por_token(token)
        if cliente is None:
            return self.nao_encontrado()
        destino = f"/pedido/{token}/enviado"
        if p.dados.get("site"):  # campo escondido que só robô preenche
            return redirecionar(destino)
        if self.envios.estourou(p.ip):
            return self.aviso("Muitos pedidos em sequência. Aguarde alguns minutos.", 429)
        dia = p.dados.get("dia")
        if dia is not None:  # a tela envia o dia e, em um grupo próprio, a hora dele
            hora_do_dia = p.dados.get(f"h_{dia}")
            if not hora_do_dia:
                return Resposta(paginas.pedido(
                    cliente, p.dados, "Escolha um horário.", self.horarios()), 400)
            p.dados["horario"] = f"{dia}T{hora_do_dia}"
        escolhido = p.dados.get("horario")
        livres = None
        if escolhido is not None:
            livres = self.horarios()
            if escolhido not in {h.strftime("%Y-%m-%dT%H:%M") for _, hs in livres for h in hs}:
                return Resposta(paginas.pedido(
                    cliente, p.dados, "Esse horário acabou de ser ocupado. "
                    "Escolha um dos horários livres abaixo.", livres), 409)
            data_hora = escolhido.split("T")
            p.dados["data"], p.dados["hora"] = data_hora
        try:
            if not p.dados.get("solicitante", "").strip():
                raise ErroValidacao("Preencha o campo seu nome.")
            data, hora = p.dados.get("data", "").strip(), p.dados.get("hora", "").strip()
            if not data or not hora:
                raise ErroValidacao("Informe o dia e o horário desejados.")
            inicio, _ = intervalo(validar_data(data), validar_hora(hora), 60)
            if inicio <= self.relogio():
                raise ErroValidacao("Escolha um horário futuro.")
            # Só estes campos: o visitante não escolhe responsável nem situação.
            campos = {nome: p.dados.get(nome, "") for nome in
                      ["titulo", "descricao", "data", "hora", "solicitante", "contato"]}
            ident = self.banco.criar_atividade(cliente_id=cliente["id"], **campos)
        except ErroValidacao as erro:
            livres = self.horarios() if livres is None else livres
            return Resposta(paginas.pedido(cliente, p.dados, str(erro), livres), 400)
        self.envios.contar(p.ip)
        # O pedido já está gravado; o rodízio não pode derrubá-lo.
        if escolhido is None:
            self.agora_em_segundo_plano(lambda: self.distribuir_agora(ident))
            return redirecionar(destino)
        # Horário escolhido da lista: distribui já, para confirmar só o que foi reservado.
        try:
            self.distribuir_agora(ident)
        except Exception:  # noqa: BLE001
            logging.getLogger("calendario").exception("falha na distribuição")
        reservado = self.banco.atividade(ident)["colaborador_id"] is not None
        return redirecionar(f"{destino}?q={escolhido if reservado else 'confirmar'}")

    def pedido_enviado(self, p, token):
        cliente = self.banco.cliente_por_token(token)
        if cliente is None:
            return self.nao_encontrado()
        return Resposta(paginas.pedido_enviado(cliente, p.consulta.get("q", "")))


def criar_app(banco, segredo, **opcoes):
    return Aplicacao(banco, segredo, **opcoes)
