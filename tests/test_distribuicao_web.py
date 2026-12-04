import datetime
import unittest

from calendario.web import criar_app
from tests.test_web import BaseWeb, Navegador

DT = datetime.datetime


class Distribuicao(BaseWeb):
    AGORA = DT(2026, 12, 1, 12, 0)

    def setUp(self):
        super().setUp()
        self.app = criar_app(self.banco, b"segredo-de-teste", relogio=lambda: self.AGORA,
                             lancar=lambda f: f())
        self.equipe = Navegador(self.app)
        self.equipe.entrar()
        self.visitante = Navegador(self.app, ip="10.0.0.2")
        self.ana = self.banco.criar_colaborador("Ana")
        self.bia = self.banco.criar_colaborador("Bia")
        self.endereco = "/pedido/" + self.prosper["token"]
        self.dados = {"titulo": "Preciso", "solicitante": "Carlos",
                      "data": "2026-12-10", "hora": "10:00"}

    def pedido(self, **extra):
        return self.visitante.pedir(self.endereco, {**self.dados, **extra})

    def ultima(self):
        return self.banco.atividades_entre("2026-01-01", "2030-12-31")[-1]

    def test_pedido_publico_cai_com_um_vendedor_livre(self):
        self.assertEqual(self.pedido()["status"], 303)
        a = self.ultima()
        self.assertEqual((a["colaborador"], a["motivo_espera"]), ("Ana", ""))
        self.assertEqual(self.banco.aguardando(), [])

    def test_confirmacao_nao_cita_vendedor_nem_horario(self):
        r = self.pedido()
        html = self.visitante.pedir(r["destino"])["html"]
        self.assertIn("Recebemos sua solicitação.", html)
        for proibido in ["Ana", "Bia", "10:00", "responsável"]:
            self.assertNotIn(proibido, html)

    def test_falha_no_rodizio_nao_perde_o_pedido(self):
        def quebrar(ident):
            raise RuntimeError("falha de teste")
        self.app.distribuir_agora = quebrar
        with self.assertLogs("calendario", "ERROR"):
            r = self.pedido()
        self.assertEqual(r["status"], 303)
        a = self.ultima()
        self.assertEqual(a["titulo"], "Preciso")
        self.assertIsNone(a["colaborador_id"])

    def test_painel_mostra_o_motivo_da_espera(self):
        self.pedido(hora="17:30")
        html = self.equipe.pedir("/?mes=2026-12")["html"]
        self.assertIn("Fora do expediente", html)

    def test_gestor_cria_sem_responsavel_e_o_rodizio_escolhe(self):
        self.equipe.enviar("/atividades/nova", {
            "cliente_id": self.prosper["id"], "titulo": "Visita", "data": "2026-12-11",
            "hora": "14:30", "colaborador_id": ""})
        self.assertEqual(self.ultima()["colaborador"], "Ana")

    def test_distribuir_de_novo_depois_de_liberar_o_horario(self):
        bloqueios = [self.banco.criar_bloqueio(p, DT(2026, 12, 10, 9), DT(2026, 12, 10, 12))
                     for p in (self.ana, self.bia)]
        self.pedido()
        a = self.ultima()
        self.assertEqual(a["motivo_espera"], "Ninguém disponível no horário")
        for b in bloqueios:
            self.banco.excluir_bloqueio(b)
        r = self.equipe.enviar(f"/atividades/{a['id']}/distribuir", {})
        self.assertEqual(r["status"], 303)
        self.assertEqual(self.banco.atividade(a["id"])["colaborador"], "Ana")

    def test_vendedor_nao_pode_distribuir(self):
        self.banco.criar_usuario("Vera", "vera@teste.local", "vendedor", "senha-vend-1")
        vera = Navegador(self.app, ip="10.0.0.60")
        vera.entrar("senha-vend-1", "vera@teste.local")
        ident = self.banco.criar_atividade(self.prosper["id"], "X", data="2026-12-10", hora="10:00")
        self.assertEqual(vera.enviar(f"/atividades/{ident}/distribuir", {})["status"], 403)

    def editar(self, ident, dono, **extra):
        return self.equipe.enviar(f"/atividades/{ident}", {
            "cliente_id": self.prosper["id"], "titulo": "Reunião", "data": "2026-12-10",
            "hora": "10:00", "duracao_min": "60", "colaborador_id": dono, "status": "pendente",
            **extra})

    def test_troca_manual_com_conflito_pede_confirmacao_e_nao_mexe_na_fila(self):
        self.banco.criar_atividade(self.prosper["id"], "Já marcada", data="2026-12-10",
                                   hora="10:00", colaborador_id=self.bia)
        ident = self.banco.criar_atividade(self.prosper["id"], "Reunião", data="2026-12-10",
                                           hora="10:30", colaborador_id=self.ana)
        fila_antes = [u["id"] for u in self.banco.fila()]
        r = self.editar(ident, self.bia, hora="10:30")
        self.assertEqual(r["status"], 409)
        self.assertIn("já tem compromisso", r["html"])
        self.assertEqual(self.banco.atividade(ident)["colaborador_id"], self.ana)
        r = self.editar(ident, self.bia, hora="10:30", confirmar="1")
        self.assertEqual(r["status"], 303)
        self.assertEqual(self.banco.atividade(ident)["colaborador_id"], self.bia)
        self.assertEqual([u["id"] for u in self.banco.fila()], fila_antes)

    def test_troca_manual_sem_conflito_nao_pede_confirmacao_e_limpa_o_motivo(self):
        self.pedido(hora="17:30")
        a = self.ultima()
        self.assertEqual(a["motivo_espera"], "Fora do expediente")
        r = self.editar(a["id"], self.bia, hora="17:30")
        self.assertEqual(r["status"], 303)
        novo = self.banco.atividade(a["id"])
        self.assertEqual((novo["colaborador"], novo["motivo_espera"]), ("Bia", ""))

    def test_desativar_vendedor_redistribui_as_abertas(self):
        self.pedido()
        a = self.ultima()
        self.assertEqual(a["colaborador"], "Ana")
        self.equipe.enviar(f"/equipe/{self.ana}/remover", {}, pagina="/equipe")
        self.assertEqual(self.banco.atividade(a["id"])["colaborador"], "Bia")

    def test_pedido_com_o_time_todo_ocupado_fica_com_o_gestor(self):
        for p in (self.ana, self.bia):
            self.banco.criar_bloqueio(p, DT(2026, 12, 10, 9), DT(2026, 12, 10, 12))
        self.pedido()
        self.assertEqual(len(self.banco.aguardando()), 1)


if __name__ == "__main__":
    unittest.main()
