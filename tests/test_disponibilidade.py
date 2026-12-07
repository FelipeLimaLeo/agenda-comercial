import datetime
import unittest

from cryptography.fernet import Fernet

from calendario.agendas import Conexao
from calendario.cofre import Cofre
from calendario.disponibilidade import horarios_livres
from calendario.provedores.google import Google
from calendario.provedores.microsoft import Microsoft
from calendario.rodizio import ConsultaFalhou
from calendario.web import criar_app
from tests.falso import ProvedorFalso
from tests.test_banco import Base
from tests.test_web import BaseWeb, Navegador
from tests.transporte_falso import Transporte

DT, D = datetime.datetime, datetime.date
AGORA = DT(2026, 12, 7, 12, 0)  # segunda-feira, meio-dia


class Calculo(Base):
    def setUp(self):
        super().setUp()
        self.ana = self.banco.criar_colaborador("Ana")
        self.bia = self.banco.criar_colaborador("Bia")

    def livres(self, ocupacoes=None):
        return horarios_livres(self.banco, ocupacoes, AGORA)

    def dia(self, resultado, data):
        return [h.strftime("%H:%M") for d, hs in resultado if d == data for h in hs]

    def bloquear(self, pessoa, inicio, fim):
        self.banco.criar_bloqueio(pessoa, inicio, fim)

    def test_hora_em_hora_dentro_do_expediente(self):
        self.assertEqual(self.dia(self.livres(), D(2026, 12, 8)),
                         [f"{h:02d}:00" for h in range(9, 18)])

    def test_hoje_exige_uma_hora_de_antecedencia(self):
        self.assertEqual(self.dia(self.livres(), D(2026, 12, 7))[0], "13:00")

    def test_cinco_dias_com_vaga_pulando_o_fim_de_semana(self):
        self.assertEqual([d for d, _ in self.livres()],
                         [D(2026, 12, n) for n in (7, 8, 9, 10, 11)])

    def test_horario_so_some_quando_todos_estao_ocupados(self):
        self.bloquear(self.ana, DT(2026, 12, 8, 10), DT(2026, 12, 8, 11))
        self.assertIn("10:00", self.dia(self.livres(), D(2026, 12, 8)))
        self.bloquear(self.bia, DT(2026, 12, 8, 10), DT(2026, 12, 8, 11))
        self.assertNotIn("10:00", self.dia(self.livres(), D(2026, 12, 8)))

    def test_dia_lotado_e_pulado_e_o_proximo_aparece(self):
        for pessoa in (self.ana, self.bia):
            self.bloquear(pessoa, DT(2026, 12, 7, 0), DT(2026, 12, 9, 0))
        self.assertEqual([d for d, _ in self.livres()][:2], [D(2026, 12, 9), D(2026, 12, 10)])

    def test_conta_a_agenda_externa_e_quem_falha_nao_conta_como_livre(self):
        def externas(usuario, inicio, fim):
            if usuario["id"] == self.bia:
                raise ConsultaFalhou("fora do ar")
            return [(DT(2026, 12, 8, 9), DT(2026, 12, 8, 12))]
        self.assertEqual(self.dia(self.livres(externas), D(2026, 12, 8))[0], "12:00")

    def test_sem_ninguem_no_rodizio_nao_ha_horarios(self):
        self.banco.remover_colaborador(self.ana)
        self.banco.remover_colaborador(self.bia)
        self.assertEqual(self.livres(), [])


class Telas(BaseWeb):
    def setUp(self):
        super().setUp()
        self.falso = ProvedorFalso()
        self.cofre = Cofre(Fernet.generate_key())
        self.app = criar_app(self.banco, b"segredo-de-teste", relogio=lambda: AGORA,
                             lancar=lambda f: f(), provedores={"falso": self.falso}, cofre=self.cofre)
        self.visitante = Navegador(self.app, ip="10.0.0.2")
        self.ana = self.conectada("Ana Interna")
        self.endereco = "/pedido/" + self.prosper["token"]
        self.dados = {"titulo": "Reunião", "solicitante": "Carlos", "horario": "2026-12-08T09:00"}

    def conectada(self, nome):
        ident = self.banco.criar_colaborador(nome)
        self.banco.salvar_agenda(ident, Conexao("falso", "ana@falso.example", "R", {}), self.cofre)
        return ident

    def todas(self):
        return self.banco.atividades_entre("2026-01-01", "2030-12-31")

    def test_mostra_os_horarios_livres_sem_digitar_data_e_sem_expor_o_time(self):
        self.falso.intervalos = {"ana@falso.example": [(DT(2026, 12, 8, 9), DT(2026, 12, 8, 10))]}
        html = self.visitante.pedir(self.endereco)["html"]
        self.assertIn('name="h_2026-12-08" value="10:00"', html)
        self.assertNotIn('name="h_2026-12-08" value="09:00"', html)
        self.assertIn("Próximo horário livre", html)
        self.assertNotIn('type="date"', html)
        self.assertNotIn("Ana Interna", html)

    def test_primeiro_escolhe_o_dia_e_o_mais_proximo_vem_marcado(self):
        html = self.visitante.pedir(self.endereco)["html"]
        self.assertEqual(html.count('name="dia"'), 5)
        self.assertIn('value="2026-12-07" checked', html)
        self.assertEqual(html.count(" checked"), 1)  # nenhuma hora vem marcada
        self.assertNotIn("Ver mais dias", html)

    def por_dia(self, **extra):
        return self.visitante.pedir(self.endereco, {
            "titulo": "Reunião", "solicitante": "Carlos", "dia": "2026-12-08", **extra})

    def test_reserva_a_hora_do_dia_escolhido_e_ignora_a_marcada_em_outro_dia(self):
        r = self.por_dia(**{"h_2026-12-08": "11:00", "h_2026-12-09": "15:00"})
        self.assertEqual(r["status"], 303)
        (a,) = self.todas()
        self.assertEqual((a["data"], a["hora"]), ("2026-12-08", "11:00"))

    def test_sem_hora_no_dia_escolhido_pede_a_hora_e_mantem_o_dia(self):
        r = self.por_dia(**{"h_2026-12-09": "15:00"})
        self.assertEqual(r["status"], 400)
        self.assertIn("Escolha um horário.", r["html"])
        self.assertIn('value="2026-12-08" checked', r["html"])
        self.assertEqual(self.todas(), [])

    def test_agendar_reserva_e_confirma_dia_e_hora_sem_nome_do_vendedor(self):
        r = self.visitante.pedir(self.endereco, self.dados)
        self.assertEqual(r["status"], 303)
        (a,) = self.todas()
        self.assertEqual((a["data"], a["hora"], a["colaborador_id"]), ("2026-12-08", "09:00", self.ana))
        html = self.visitante.pedir(r["destino"])["html"]
        self.assertIn("Horário reservado", html)
        self.assertIn("08/12", html)
        self.assertIn("09:00", html)
        self.assertNotIn("Ana Interna", html)

    def test_horario_que_deixou_de_estar_livre_mostra_os_mais_proximos_e_nao_grava(self):
        self.banco.criar_bloqueio(self.ana, DT(2026, 12, 8, 9), DT(2026, 12, 8, 10))
        r = self.visitante.pedir(self.endereco, self.dados)
        self.assertEqual(r["status"], 409)
        self.assertIn("acabou de ser ocupado", r["html"])
        self.assertIn('name="h_2026-12-08" value="10:00"', r["html"])
        self.assertIn('value="Carlos"', r["html"])
        self.assertEqual(self.todas(), [])

    def test_horario_inventado_nao_e_aceito(self):
        for ruim in ["abc", "2026-12-12T10:00", "2026-12-08T09:07", "2020-01-01T09:00"]:
            r = self.visitante.pedir(self.endereco, {**self.dados, "horario": ruim})
            self.assertEqual(r["status"], 409, ruim)
        self.assertEqual(self.todas(), [])

    def test_sem_vaga_alguma_o_cliente_ainda_consegue_deixar_o_pedido(self):
        self.falso.falhas = {"ana@falso.example"}
        html = self.visitante.pedir(self.endereco)["html"]
        self.assertIn('type="date"', html)
        self.assertIn("Não há horários disponíveis", html)

    def test_uma_consulta_por_pessoa_e_resultado_guardado_por_um_minuto(self):
        self.visitante.pedir(self.endereco)
        self.visitante.pedir(self.endereco)
        self.assertEqual(len(self.falso.consultas_intervalo), 1)


class Provedores(unittest.TestCase):
    def test_google_converte_os_intervalos_para_o_horario_de_brasilia(self):
        from tests.test_google import API, CONFIG, TOKEN, conexao, renovado
        corpo = {"calendars": {"primary": {"busy": [
            {"start": "2026-12-08T12:00:00Z", "end": "2026-12-08T13:00:00Z"},
            {"start": "2026-12-08T15:00:00-03:00", "end": "2026-12-08T16:00:00-03:00"}]}}}
        t = Transporte({("POST", TOKEN): renovado(), ("POST", f"{API}/freeBusy"): (200, corpo)})
        self.assertEqual(Google(CONFIG, t).ocupacoes(conexao(), DT(2026, 12, 8), DT(2026, 12, 9)),
                         [(DT(2026, 12, 8, 9), DT(2026, 12, 8, 10)),
                          (DT(2026, 12, 8, 15), DT(2026, 12, 8, 16))])

    def test_microsoft_converte_utc_e_ignora_horarios_livres(self):
        from tests.test_microsoft import CONFIG, GRAPH, TOKEN, conexao, renovado

        def item(status, inicio, fim):
            return {"status": status, "start": {"dateTime": inicio, "timeZone": "UTC"},
                    "end": {"dateTime": fim, "timeZone": "UTC"}}
        corpo = {"value": [{"scheduleItems": [
            item("busy", "2026-12-08T12:00:00.0000000", "2026-12-08T13:00:00.0000000"),
            item("free", "2026-12-08T14:00:00.0000000", "2026-12-08T15:00:00.0000000")]}]}
        t = Transporte({("POST", TOKEN): renovado(),
                        ("POST", f"{GRAPH}/me/calendar/getSchedule"): (200, corpo)})
        self.assertEqual(Microsoft(CONFIG, t).ocupacoes(conexao(), DT(2026, 12, 8), DT(2026, 12, 9)),
                         [(DT(2026, 12, 8, 9), DT(2026, 12, 8, 10))])


if __name__ == "__main__":
    unittest.main()
