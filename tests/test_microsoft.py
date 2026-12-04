import base64
import datetime
import json
import unittest
from urllib.parse import parse_qs, urlsplit

from calendario.agendas import Conexao, Evento, ReautorizacaoNecessaria
from calendario.provedores import criar_provedores
from calendario.provedores.microsoft import Microsoft
from calendario.rodizio import ConsultaFalhou
from tests.transporte_falso import Transporte

DT = datetime.datetime
CONFIG = {"tenant_id": "TENANT-1", "client_id": "ID-APP", "client_secret": "SEGREDO-APP",
          "redirect_uri": "https://agenda.exemplo.com.br/agenda/retorno/microsoft"}
TOKEN = "https://login.microsoftonline.com/TENANT-1/oauth2/v2.0/token"
GRAPH = "https://graph.microsoft.com/v1.0"
FUSO_MS = "E. South America Standard Time"


def id_token(**dados):
    corpo = base64.urlsafe_b64encode(json.dumps(dados).encode()).rstrip(b"=").decode()
    return f"cabecalho.{corpo}.assinatura"


def conexao():
    return Conexao("microsoft", "vera@empresa.com", "REFRESH-SECRETO", {})


def renovado(acesso="AT1", expira=3600, refresh=None):
    corpo = {"access_token": acesso, "expires_in": expira}
    if refresh:
        corpo["refresh_token"] = refresh
    return (200, corpo)


def agenda(*status, vista=None):
    item = {"scheduleId": "vera@empresa.com",
            "scheduleItems": [{"status": s, "start": {}, "end": {}} for s in status]}
    if vista is not None:
        item["availabilityView"] = vista
    return (200, {"value": [item]})


class MicrosoftTest(unittest.TestCase):
    def provedor(self, respostas, agora=lambda: 1000.0):
        self.transporte = Transporte(respostas)
        return Microsoft(CONFIG, self.transporte, agora)

    def ocupado(self, p):
        return p.ocupado(conexao(), DT(2026, 12, 10, 10), DT(2026, 12, 10, 11))

    def test_url_de_autorizacao_usa_o_locatario_e_pede_so_o_necessario(self):
        url = urlsplit(self.provedor({}).url_autorizacao("ESTADO1"))
        consulta = {k: v[0] for k, v in parse_qs(url.query).items()}
        self.assertEqual(f"{url.scheme}://{url.netloc}{url.path}",
                         "https://login.microsoftonline.com/TENANT-1/oauth2/v2.0/authorize")
        self.assertEqual((consulta["client_id"], consulta["state"], consulta["response_type"]),
                         ("ID-APP", "ESTADO1", "code"))
        self.assertEqual(set(consulta["scope"].split()),
                         {"offline_access", "Calendars.ReadWrite", "openid", "email"})

    def test_trocar_codigo_guarda_email_e_refresh(self):
        p = self.provedor({("POST", TOKEN): (200, {
            "access_token": "AT1", "refresh_token": "RT1", "expires_in": 3600,
            "id_token": id_token(preferred_username="vera@empresa.com")})})
        self.assertEqual(p.trocar_codigo("CODIGO"),
                         Conexao("microsoft", "vera@empresa.com", "RT1", {}))
        troca = self.transporte.chamadas[0]["formulario"]
        self.assertEqual((troca["code"], troca["grant_type"]), ("CODIGO", "authorization_code"))

    def test_codigo_recusado_ou_sem_email_nao_conecta(self):
        p = self.provedor({("POST", TOKEN): (400, {"error": "invalid_grant"})})
        with self.assertRaises(ConsultaFalhou):
            p.trocar_codigo("CODIGO")
        p = self.provedor({("POST", TOKEN): (200, {"access_token": "A", "refresh_token": "R", "id_token": id_token()})})
        with self.assertRaises(ConsultaFalhou):
            p.trocar_codigo("CODIGO")

    def test_get_schedule_usa_fuso_do_brasil_e_a_conta_certa(self):
        p = self.provedor({("POST", TOKEN): renovado(), ("POST", f"{GRAPH}/me/calendar/getSchedule"): agenda()})
        self.ocupado(p)
        corpo = self.transporte.chamadas_para("POST", f"{GRAPH}/me/calendar/getSchedule")[0]["json"]
        self.assertEqual(corpo["schedules"], ["vera@empresa.com"])
        self.assertEqual(corpo["startTime"], {"dateTime": "2026-12-10T10:00:00", "timeZone": FUSO_MS})
        self.assertEqual(corpo["endTime"], {"dateTime": "2026-12-10T11:00:00", "timeZone": FUSO_MS})
        self.assertEqual(corpo["availabilityViewInterval"], 15)

    def test_conta_busy_oof_e_tentative(self):
        for status in ("busy", "oof", "tentative"):
            p = self.provedor({("POST", TOKEN): renovado(), ("POST", f"{GRAPH}/me/calendar/getSchedule"): agenda(status)})
            self.assertTrue(self.ocupado(p), status)

    def test_free_e_working_elsewhere_nao_ocupam(self):
        p = self.provedor({("POST", TOKEN): renovado(),
                           ("POST", f"{GRAPH}/me/calendar/getSchedule"): agenda("free", "workingElsewhere")})
        self.assertFalse(self.ocupado(p))

    def test_sem_itens_usa_a_visao_de_disponibilidade(self):
        livre = (200, {"value": [{"availabilityView": "0000"}]})
        p = self.provedor({("POST", TOKEN): renovado(), ("POST", f"{GRAPH}/me/calendar/getSchedule"): livre})
        self.assertFalse(self.ocupado(p))
        ocupada = (200, {"value": [{"availabilityView": "0200"}]})
        p = self.provedor({("POST", TOKEN): renovado(), ("POST", f"{GRAPH}/me/calendar/getSchedule"): ocupada})
        self.assertTrue(self.ocupado(p))

    def test_resposta_sem_dados_ou_com_erro_nao_presume_livre(self):
        for corpo in [{}, {"value": []}, {"value": [{"error": {"message": "x"}}]}]:
            p = self.provedor({("POST", TOKEN): renovado(), ("POST", f"{GRAPH}/me/calendar/getSchedule"): (200, corpo)})
            with self.assertRaises(ConsultaFalhou, msg=corpo):
                self.ocupado(p)

    def test_evento_tem_lembrete_30_corpo_texto_puro_e_fuso(self):
        p = self.provedor({("POST", TOKEN): renovado(), ("POST", f"{GRAPH}/me/events"): (201, {"id": "EV9"})})
        evento = Evento("Prosper Capital: <b>Reunião</b>", "<script>x</script>\nLinha 2",
                        DT(2026, 12, 10, 10), DT(2026, 12, 10, 11), 30)
        self.assertEqual(p.criar_evento(conexao(), evento), "EV9")
        corpo = self.transporte.chamadas_para("POST", f"{GRAPH}/me/events")[0]["json"]
        self.assertEqual(corpo["subject"], "Prosper Capital: <b>Reunião</b>")
        self.assertEqual(corpo["body"], {"contentType": "text", "content": "<script>x</script>\nLinha 2"})
        self.assertTrue(corpo["isReminderOn"])
        self.assertEqual(corpo["reminderMinutesBeforeStart"], 30)
        self.assertEqual(corpo["start"], {"dateTime": "2026-12-10T10:00:00", "timeZone": FUSO_MS})

    def test_atualizar_e_apagar(self):
        evento = Evento("T", "D", DT(2026, 12, 10, 10), DT(2026, 12, 10, 11), 30)
        p = self.provedor({("POST", TOKEN): renovado(),
                           ("PATCH", f"{GRAPH}/me/events/EV9"): (200, {}),
                           ("DELETE", f"{GRAPH}/me/events/EV9"): [(204, {}), (404, {})]})
        p.atualizar_evento(conexao(), "EV9", evento)
        p.apagar_evento(conexao(), "EV9")
        p.apagar_evento(conexao(), "EV9")

    def test_invalid_grant_e_interaction_required_viram_reautorizacao(self):
        for erro in ("invalid_grant", "interaction_required"):
            p = self.provedor({("POST", TOKEN): (400, {"error": erro})})
            with self.assertRaises(ReautorizacaoNecessaria, msg=erro):
                self.ocupado(p)

    def test_erros_do_servico_viram_consulta_falhou_sem_vazar_segredos(self):
        for status in (403, 429, 500, 503):
            p = self.provedor({("POST", TOKEN): renovado(),
                               ("POST", f"{GRAPH}/me/calendar/getSchedule"): (status, {"error": "SEGREDO-APP"})})
            with self.assertRaises(ConsultaFalhou) as erro:
                self.ocupado(p)
            for segredo in ("SEGREDO-APP", "REFRESH-SECRETO", "AT1"):
                self.assertNotIn(segredo, str(erro.exception))

    def test_refresh_token_novo_e_sinalizado_para_ser_guardado(self):
        p = self.provedor({("POST", TOKEN): renovado(refresh="RT-NOVO"),
                           ("POST", f"{GRAPH}/me/calendar/getSchedule"): agenda()})
        c = conexao()
        p.ocupado(c, DT(2026, 12, 10, 10), DT(2026, 12, 10, 11))
        self.assertEqual((c.refresh_token, c.renovada), ("RT-NOVO", True))

    def test_refresh_token_igual_nao_sinaliza(self):
        p = self.provedor({("POST", TOKEN): renovado(refresh="REFRESH-SECRETO"),
                           ("POST", f"{GRAPH}/me/calendar/getSchedule"): agenda()})
        c = conexao()
        p.ocupado(c, DT(2026, 12, 10, 10), DT(2026, 12, 10, 11))
        self.assertFalse(c.renovada)

    def test_configuracao_incompleta_e_recusada_sem_mostrar_valores(self):
        with self.assertRaises(ValueError) as erro:
            Microsoft({"client_id": "ID-APP", "client_secret": "SEGREDO-APP"})
        self.assertNotIn("SEGREDO-APP", str(erro.exception))
        self.assertIn("tenant_id", str(erro.exception))

    def test_cria_o_provedor_quando_configurado(self):
        self.assertEqual(list(criar_provedores({"microsoft": CONFIG})), ["microsoft"])


if __name__ == "__main__":
    unittest.main()
