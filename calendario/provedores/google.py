"""Google Calendar: consulta de horários ocupados e eventos numa agenda própria do sistema.

Permissões mínimas: `calendar.freebusy` (só horários ocupados) e `calendar.app.created`
(só a agenda "Agenda comercial", criada por este sistema). Mensagens de erro nunca
levam corpo de resposta, tokens nem chaves.
"""
import datetime
import time
from urllib.parse import urlencode

from ..agendas import Conexao, EventoNaoEncontrado, ReautorizacaoNecessaria
from ..regras import FUSO
from ..rodizio import ConsultaFalhou
from ..transporte import pedir
from .comum import CacheDeAcesso, email_do_id_token, exigir_config

AUTORIZAR = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/calendar/v3"
ESCOPOS = ("https://www.googleapis.com/auth/calendar.freebusy "
           "https://www.googleapis.com/auth/calendar.app.created openid email")
NOME_DA_AGENDA = "Agenda comercial"
FUSO_NOME = "America/Sao_Paulo"


class Google:
    nome = "google"

    def __init__(self, config, transporte=pedir, agora=time.time):
        exigir_config(config, ("client_id", "client_secret", "redirect_uri"), "google")
        self.config, self.transporte = config, transporte
        self.cache = CacheDeAcesso(agora)

    def url_autorizacao(self, estado):
        return AUTORIZAR + "?" + urlencode({
            "client_id": self.config["client_id"], "redirect_uri": self.config["redirect_uri"],
            "response_type": "code", "scope": ESCOPOS, "access_type": "offline",
            "prompt": "consent", "state": estado})

    def trocar_codigo(self, codigo):
        status, corpo = self.transporte("POST", TOKEN, formulario={
            "code": codigo, "client_id": self.config["client_id"],
            "client_secret": self.config["client_secret"],
            "redirect_uri": self.config["redirect_uri"], "grant_type": "authorization_code"})
        if status != 200 or not corpo.get("refresh_token") or not corpo.get("access_token"):
            raise ConsultaFalhou(f"Google recusou o código ({status})")
        refresh = corpo["refresh_token"]
        self.cache.guardar(refresh, corpo["access_token"], corpo.get("expires_in", 3600))
        email = email_do_id_token(corpo.get("id_token", ""))
        conexao = Conexao("google", email, refresh, {})
        status, agenda = self._chamar(conexao, "POST", f"{API}/calendars", {
            "summary": NOME_DA_AGENDA, "timeZone": FUSO_NOME})
        if status != 200 or not agenda.get("id"):
            raise ConsultaFalhou(f"Google não criou a agenda ({status})")
        conexao.extras = {"calendario_id": agenda["id"]}
        return conexao

    def _acesso(self, conexao):
        guardado = self.cache.obter(conexao.refresh_token)
        if guardado:
            return guardado
        status, corpo = self.transporte("POST", TOKEN, formulario={
            "client_id": self.config["client_id"], "client_secret": self.config["client_secret"],
            "refresh_token": conexao.refresh_token, "grant_type": "refresh_token"})
        if status == 400 and corpo.get("error") == "invalid_grant":
            raise ReautorizacaoNecessaria("Autorização revogada")
        if status != 200 or "access_token" not in corpo:
            raise ConsultaFalhou(f"Google recusou a renovação ({status})")
        self.cache.guardar(conexao.refresh_token, corpo["access_token"],
                           corpo.get("expires_in", 3600))
        return corpo["access_token"]

    def _chamar(self, conexao, metodo, url, json=None):
        for tentativa in (1, 2):
            status, corpo = self.transporte(
                metodo, url, cabecalhos={"Authorization": f"Bearer {self._acesso(conexao)}"},
                json=json)
            if status == 401 and tentativa == 1:
                self.cache.esquecer(conexao.refresh_token)  # token velho: renova e repete
                continue
            return status, corpo

    @staticmethod
    def _iso_com_fuso(momento):
        return momento.replace(tzinfo=FUSO).isoformat()

    def ocupado(self, conexao, inicio, fim):
        return bool(self._busy(conexao, inicio, fim))

    def ocupacoes(self, conexao, inicio, fim):
        def local(valor):
            momento = datetime.datetime.fromisoformat(valor.replace("Z", "+00:00"))
            return momento.astimezone(FUSO).replace(tzinfo=None)
        return [(local(b["start"]), local(b["end"])) for b in self._busy(conexao, inicio, fim)]

    def _busy(self, conexao, inicio, fim):
        status, corpo = self._chamar(conexao, "POST", f"{API}/freeBusy", {
            "timeMin": self._iso_com_fuso(inicio), "timeMax": self._iso_com_fuso(fim),
            "timeZone": FUSO_NOME, "items": [{"id": "primary"}]})
        if status != 200:
            raise ConsultaFalhou(f"Google respondeu {status}")
        principal = (corpo.get("calendars") or {}).get("primary")
        if principal is None or principal.get("errors") or "busy" not in principal:
            raise ConsultaFalhou("Google não informou a disponibilidade")
        return principal["busy"]

    @staticmethod
    def _corpo_do_evento(evento):
        def momento(valor):
            return {"dateTime": valor.strftime("%Y-%m-%dT%H:%M:%S"), "timeZone": FUSO_NOME}
        return {"summary": evento.titulo, "description": evento.descricao,
                "start": momento(evento.inicio), "end": momento(evento.fim),
                "reminders": {"useDefault": False, "overrides": [
                    {"method": "popup", "minutes": evento.lembrete_min}]}}

    def _eventos(self, conexao):
        return f"{API}/calendars/{conexao.extras['calendario_id']}/events"

    def criar_evento(self, conexao, evento):
        status, corpo = self._chamar(conexao, "POST", self._eventos(conexao),
                                     self._corpo_do_evento(evento))
        if status != 200 or not corpo.get("id"):
            raise ConsultaFalhou(f"Google respondeu {status}")
        return corpo["id"]

    def atualizar_evento(self, conexao, evento_id, evento):
        status, _ = self._chamar(conexao, "PATCH", f"{self._eventos(conexao)}/{evento_id}",
                                 self._corpo_do_evento(evento))
        if status in (404, 410):
            raise EventoNaoEncontrado(evento_id)
        if status != 200:
            raise ConsultaFalhou(f"Google respondeu {status}")

    def apagar_evento(self, conexao, evento_id):
        status, _ = self._chamar(conexao, "DELETE", f"{self._eventos(conexao)}/{evento_id}")
        if status not in (200, 204, 404, 410):  # 404/410: o evento já não existe
            raise ConsultaFalhou(f"Google respondeu {status}")
