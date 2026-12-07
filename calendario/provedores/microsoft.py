"""Microsoft 365 (Graph): consulta de horários ocupados e eventos na agenda principal.

Usa `Calendars.ReadWrite` (necessária para criar eventos). O sistema só consulta
disponibilidade (getSchedule) e só mexe nos eventos que ele mesmo criou. Mensagens de
erro nunca levam corpo de resposta, tokens nem chaves.
"""
import datetime
import time
from urllib.parse import urlencode

from ..regras import FUSO
from ..agendas import Conexao, EventoNaoEncontrado, ReautorizacaoNecessaria
from ..rodizio import ConsultaFalhou
from ..transporte import pedir
from .comum import CacheDeAcesso, email_do_id_token, exigir_config

GRAPH = "https://graph.microsoft.com/v1.0"
ESCOPOS = "offline_access Calendars.ReadWrite openid email"
FUSO_MS = "E. South America Standard Time"  # nome do fuso de Brasília no Windows/Graph
OCUPADO = {"busy", "oof", "tentative"}      # free e workingElsewhere não ocupam
OCUPADO_NA_VISAO = set("123")               # 1 tentative, 2 busy, 3 oof
EXIGE_NOVO_LOGIN = {"invalid_grant", "interaction_required"}


class Microsoft:
    nome = "microsoft"

    def __init__(self, config, transporte=pedir, agora=time.time):
        exigir_config(config, ("tenant_id", "client_id", "client_secret", "redirect_uri"),
                      "microsoft")
        self.config, self.transporte = config, transporte
        self.cache = CacheDeAcesso(agora)
        base = f"https://login.microsoftonline.com/{config['tenant_id']}/oauth2/v2.0"
        self.autorizar, self.token = f"{base}/authorize", f"{base}/token"

    def url_autorizacao(self, estado):
        return self.autorizar + "?" + urlencode({
            "client_id": self.config["client_id"], "response_type": "code",
            "redirect_uri": self.config["redirect_uri"], "response_mode": "query",
            "scope": ESCOPOS, "state": estado})

    def trocar_codigo(self, codigo):
        status, corpo = self.transporte("POST", self.token, formulario={
            "client_id": self.config["client_id"], "client_secret": self.config["client_secret"],
            "code": codigo, "redirect_uri": self.config["redirect_uri"],
            "grant_type": "authorization_code", "scope": ESCOPOS})
        if status != 200 or not corpo.get("refresh_token") or not corpo.get("access_token"):
            raise ConsultaFalhou(f"Microsoft recusou o código ({status})")
        email = email_do_id_token(corpo.get("id_token", ""))
        if not email:
            raise ConsultaFalhou("Microsoft não informou o e-mail da conta")
        self.cache.guardar(corpo["refresh_token"], corpo["access_token"],
                           corpo.get("expires_in", 3600))
        return Conexao("microsoft", email, corpo["refresh_token"], {})

    def _acesso(self, conexao):
        guardado = self.cache.obter(conexao.refresh_token)
        if guardado:
            return guardado
        status, corpo = self.transporte("POST", self.token, formulario={
            "client_id": self.config["client_id"], "client_secret": self.config["client_secret"],
            "refresh_token": conexao.refresh_token, "grant_type": "refresh_token",
            "scope": ESCOPOS})
        if status == 400 and corpo.get("error") in EXIGE_NOVO_LOGIN:
            raise ReautorizacaoNecessaria("Autorização revogada")
        if status != 200 or "access_token" not in corpo:
            raise ConsultaFalhou(f"Microsoft recusou a renovação ({status})")
        novo = corpo.get("refresh_token")
        if novo and novo != conexao.refresh_token:
            # A Microsoft troca o refresh token a cada renovação: quem chamou precisa guardar.
            conexao.refresh_token, conexao.renovada = novo, True
        self.cache.guardar(conexao.refresh_token, corpo["access_token"],
                           corpo.get("expires_in", 3600))
        return corpo["access_token"]

    def _chamar(self, conexao, metodo, caminho, json=None):
        for tentativa in (1, 2):
            status, corpo = self.transporte(
                metodo, GRAPH + caminho,
                cabecalhos={"Authorization": f"Bearer {self._acesso(conexao)}"}, json=json)
            if status == 401 and tentativa == 1:
                self.cache.esquecer(conexao.refresh_token)  # token velho: renova e repete
                continue
            return status, corpo

    @staticmethod
    def _momento(valor):
        return {"dateTime": valor.strftime("%Y-%m-%dT%H:%M:%S"), "timeZone": FUSO_MS}

    def ocupado(self, conexao, inicio, fim):
        agenda = self._agenda(conexao, inicio, fim)
        if "scheduleItems" in agenda:
            return any(i.get("status") in OCUPADO for i in agenda["scheduleItems"])
        if "availabilityView" in agenda:
            return any(c in OCUPADO_NA_VISAO for c in agenda["availabilityView"])
        raise ConsultaFalhou("Microsoft não informou a disponibilidade")

    def ocupacoes(self, conexao, inicio, fim):
        def local(momento):
            valor = datetime.datetime.fromisoformat(momento["dateTime"][:19])
            if momento.get("timeZone") == "UTC":
                valor = valor.replace(tzinfo=datetime.timezone.utc).astimezone(FUSO)
            return valor.replace(tzinfo=None)
        agenda = self._agenda(conexao, inicio, fim)
        if "scheduleItems" not in agenda:
            raise ConsultaFalhou("Microsoft não informou os horários ocupados")
        return [(local(i["start"]), local(i["end"])) for i in agenda["scheduleItems"]
                if i.get("status") in OCUPADO]

    def _agenda(self, conexao, inicio, fim):
        status, corpo = self._chamar(conexao, "POST", "/me/calendar/getSchedule", {
            "schedules": [conexao.email], "startTime": self._momento(inicio),
            "endTime": self._momento(fim), "availabilityViewInterval": 15})
        itens = corpo.get("value") if status == 200 else None
        if not itens or itens[0].get("error"):
            raise ConsultaFalhou(f"Microsoft respondeu {status} sem disponibilidade")
        return itens[0]

    def _corpo_do_evento(self, evento):
        return {"subject": evento.titulo,
                "body": {"contentType": "text", "content": evento.descricao},
                "start": self._momento(evento.inicio), "end": self._momento(evento.fim),
                "isReminderOn": True, "reminderMinutesBeforeStart": evento.lembrete_min}

    def criar_evento(self, conexao, evento):
        status, corpo = self._chamar(conexao, "POST", "/me/events", self._corpo_do_evento(evento))
        if status not in (200, 201) or not corpo.get("id"):
            raise ConsultaFalhou(f"Microsoft respondeu {status}")
        return corpo["id"]

    def atualizar_evento(self, conexao, evento_id, evento):
        status, _ = self._chamar(conexao, "PATCH", f"/me/events/{evento_id}",
                                 self._corpo_do_evento(evento))
        if status == 404:
            raise EventoNaoEncontrado(evento_id)
        if status != 200:
            raise ConsultaFalhou(f"Microsoft respondeu {status}")

    def apagar_evento(self, conexao, evento_id):
        status, _ = self._chamar(conexao, "DELETE", f"/me/events/{evento_id}")
        if status not in (200, 204, 404):  # 404: o evento já não existe
            raise ConsultaFalhou(f"Microsoft respondeu {status}")
