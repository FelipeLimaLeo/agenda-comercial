import base64
import datetime
import json
import unittest
from urllib.parse import parse_qs, urlsplit

from calendario.agendas import Conexao, Evento, ReautorizacaoNecessaria
from calendario.provedores import criar_provedores
from calendario.provedores.google import Google
from calendario.rodizio import ConsultaFalhou
from tests.transporte_falso import Transporte

DT = datetime.datetime
CONFIG = {"client_id": "ID-APP", "client_secret": "SEGREDO-APP",
          "redirect_uri": "https://agenda.exemplo.com.br/agenda/retorno/google"}
TOKEN = "https://oauth2.googleapis.com/token"
API = "https://www.googleapis.com/calendar/v3"


def id_token(email):
    corpo = base64.urlsafe_b64encode(json.dumps({"email": email}).encode()).rstrip(b"=").decode()
    return f"cabecalho.{corpo}.assinatura"


def conexao():
    return Conexao("google", "vera@empresa.com", "REFRESH-SECRETO", {"calendario_id": "cal123"})


def renovado(acesso="AT1", expira=3600):
    return (200, {"access_token": acesso, "expires_in": expira})


class GoogleTest(unittest.TestCase):
    def provedor(self, respostas, agora=lambda: 1000.0):
        self.transporte = Transporte(respostas)
        return Google(CONFIG, self.transporte, agora)

    def test_url_de_autorizacao_tem_escopos_offline_e_estado(self):
        url = urlsplit(self.provedor({}).url_autorizacao("ESTADO1"))
        consulta = {k: v[0] for k, v in parse_qs(url.query).items()}
        self.assertEqual(f"{url.scheme}://{url.netloc}{url.path}", "https://accounts.google.com/o/oauth2/v2/auth")
        self.assertEqual((consulta["client_id"], consulta["redirect_uri"], consulta["state"]),
                         ("ID-APP", CONFIG["redirect_uri"], "ESTADO1"))
        self.assertEqual((consulta["access_type"], consulta["prompt"], consulta["response_type"]),
                         ("offline", "consent", "code"))
        escopos = consulta["scope"].split()
        self.assertIn("https://www.googleapis.com/auth/calendar.freebusy", escopos)
        self.assertIn("https://www.googleapis.com/auth/calendar.app.created", escopos)
        self.assertNotIn("https://www.googleapis.com/auth/calendar", escopos)

    def test_trocar_codigo_guarda_o_email_o_refresh_e_cria_a_agenda_do_sistema(self):
        p = self.provedor({
            ("POST", TOKEN): (200, {"access_token": "AT1", "refresh_token": "RT1", "expires_in": 3600,
                                    "id_token": id_token("vera@empresa.com")}),
            ("POST", f"{API}/calendars"): (200, {"id": "cal123"}),
        })
        c = p.trocar_codigo("CODIGO")
        self.assertEqual(c, Conexao("google", "vera@empresa.com", "RT1", {"calendario_id": "cal123"}))
        troca = self.transporte.chamadas[0]["formulario"]
        self.assertEqual((troca["code"], troca["grant_type"], troca["client_secret"]),
                         ("CODIGO", "authorization_code", "SEGREDO-APP"))
        criacao = self.transporte.chamadas[1]
        self.assertEqual(criacao["cabecalhos"]["Authorization"], "Bearer AT1")
        self.assertEqual((criacao["json"]["summary"], criacao["json"]["timeZone"]),
                         ("Agenda comercial", "America/Sao_Paulo"))

    def test_codigo_sem_refresh_token_e_recusado(self):
        p = self.provedor({("POST", TOKEN): (200, {"access_token": "AT1", "expires_in": 3600,
                                                   "id_token": id_token("a@b.com")})})
        with self.assertRaises(ConsultaFalhou):
            p.trocar_codigo("CODIGO")

    def test_freebusy_envia_primary_e_intervalo_com_fuso_de_sao_paulo(self):
        p = self.provedor({("POST", TOKEN): renovado(),
                           ("POST", f"{API}/freeBusy"): (200, {"calendars": {"primary": {"busy": []}}})})
        p.ocupado(conexao(), DT(2026, 12, 10, 10), DT(2026, 12, 10, 11))
        corpo = self.transporte.chamadas_para("POST", f"{API}/freeBusy")[0]["json"]
        self.assertEqual((corpo["timeMin"], corpo["timeMax"]),
                         ("2026-12-10T10:00:00-03:00", "2026-12-10T11:00:00-03:00"))
        self.assertEqual(corpo["items"], [{"id": "primary"}])

    def test_ocupado_so_quando_a_lista_busy_nao_esta_vazia(self):
        ocupado = {"calendars": {"primary": {"busy": [{"start": "x", "end": "y"}]}}}
        p = self.provedor({("POST", TOKEN): renovado(), ("POST", f"{API}/freeBusy"): [(200, ocupado)]})
        self.assertTrue(p.ocupado(conexao(), DT(2026, 12, 10, 10), DT(2026, 12, 10, 11)))
        p = self.provedor({("POST", TOKEN): renovado(),
                           ("POST", f"{API}/freeBusy"): [(200, {"calendars": {"primary": {"busy": []}}})]})
        self.assertFalse(p.ocupado(conexao(), DT(2026, 12, 10, 10), DT(2026, 12, 10, 11)))

    def test_resposta_sem_o_calendario_ou_com_erro_nao_presume_livre(self):
        for corpo in [{}, {"calendars": {}}, {"calendars": {"primary": {"errors": [{"reason": "notFound"}]}}}]:
            p = self.provedor({("POST", TOKEN): renovado(), ("POST", f"{API}/freeBusy"): (200, corpo)})
            with self.assertRaises(ConsultaFalhou, msg=corpo):
                p.ocupado(conexao(), DT(2026, 12, 10, 10), DT(2026, 12, 10, 11))

    def test_evento_tem_fuso_lembrete_de_30_min_e_titulo_sem_interpretacao(self):
        p = self.provedor({("POST", TOKEN): renovado(), ("POST", f"{API}/calendars/cal123/events"): (200, {"id": "EV9"})})
        evento = Evento("Prosper Capital: <b>Reunião</b>", "Linha 1\nLinha 2", DT(2026, 12, 10, 10), DT(2026, 12, 10, 11), 30)
        self.assertEqual(p.criar_evento(conexao(), evento), "EV9")
        corpo = self.transporte.chamadas_para("POST", f"{API}/calendars/cal123/events")[0]["json"]
        self.assertEqual(corpo["summary"], "Prosper Capital: <b>Reunião</b>")
        self.assertEqual(corpo["description"], "Linha 1\nLinha 2")
        self.assertEqual(corpo["start"], {"dateTime": "2026-12-10T10:00:00", "timeZone": "America/Sao_Paulo"})
        self.assertEqual(corpo["end"], {"dateTime": "2026-12-10T11:00:00", "timeZone": "America/Sao_Paulo"})
        self.assertEqual(corpo["reminders"], {"useDefault": False, "overrides": [{"method": "popup", "minutes": 30}]})

    def test_atualizar_e_apagar(self):
        evento = Evento("T", "D", DT(2026, 12, 10, 10), DT(2026, 12, 10, 11), 30)
        p = self.provedor({("POST", TOKEN): renovado(),
                           ("PATCH", f"{API}/calendars/cal123/events/EV9"): (200, {}),
                           ("DELETE", f"{API}/calendars/cal123/events/EV9"): [(204, {}), (404, {}), (410, {})]})
        p.atualizar_evento(conexao(), "EV9", evento)
        for _ in range(3):                      # 204, 404 e 410: o evento já não existe
            p.apagar_evento(conexao(), "EV9")

    def test_invalid_grant_vira_reautorizacao(self):
        p = self.provedor({("POST", TOKEN): (400, {"error": "invalid_grant"})})
        with self.assertRaises(ReautorizacaoNecessaria):
            p.ocupado(conexao(), DT(2026, 12, 10, 10), DT(2026, 12, 10, 11))

    def test_erros_do_servico_viram_consulta_falhou_sem_vazar_segredos(self):
        for status in (429, 500, 503):
            p = self.provedor({("POST", TOKEN): renovado(), ("POST", f"{API}/freeBusy"): (status, {"error": "SEGREDO-APP"})})
            with self.assertRaises(ConsultaFalhou) as erro:
                p.ocupado(conexao(), DT(2026, 12, 10, 10), DT(2026, 12, 10, 11))
            for segredo in ("SEGREDO-APP", "REFRESH-SECRETO", "AT1"):
                self.assertNotIn(segredo, str(erro.exception))

    def test_token_de_acesso_so_e_renovado_quando_expira(self):
        relogio = [1000.0]
        busy = (200, {"calendars": {"primary": {"busy": []}}})
        p = self.provedor({("POST", TOKEN): [renovado("AT1", 3600), renovado("AT2", 3600)],
                           ("POST", f"{API}/freeBusy"): busy}, agora=lambda: relogio[0])
        for _ in range(2):
            p.ocupado(conexao(), DT(2026, 12, 10, 10), DT(2026, 12, 10, 11))
        self.assertEqual(len(self.transporte.chamadas_para("POST", TOKEN)), 1)
        relogio[0] += 3600
        p.ocupado(conexao(), DT(2026, 12, 10, 10), DT(2026, 12, 10, 11))
        self.assertEqual(len(self.transporte.chamadas_para("POST", TOKEN)), 2)
        self.assertEqual(self.transporte.chamadas[-1]["cabecalhos"]["Authorization"], "Bearer AT2")

    def test_configuracao_incompleta_e_recusada_sem_mostrar_valores(self):
        with self.assertRaises(ValueError) as erro:
            Google({"client_id": "ID-APP", "client_secret": "SEGREDO-APP"})
        self.assertNotIn("SEGREDO-APP", str(erro.exception))
        self.assertIn("redirect_uri", str(erro.exception))

    def test_so_cria_o_provedor_quando_configurado(self):
        self.assertEqual(criar_provedores({}), {})
        self.assertEqual(list(criar_provedores({"google": CONFIG})), ["google"])


if __name__ == "__main__":
    unittest.main()
