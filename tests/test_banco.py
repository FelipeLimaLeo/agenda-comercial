import os
import tempfile
import unittest

from calendario.banco import Banco
from calendario.regras import ErroValidacao, cor_do_texto, semanas_do_mes


class Base(unittest.TestCase):
    def setUp(self):
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        self.caminho = os.path.join(pasta.name, "teste.db")
        self.banco = Banco(self.caminho)
        self.prosper = self.banco.clientes()[0]


class Regras(unittest.TestCase):
    def test_texto_escuro_sobre_cor_clara_e_claro_sobre_cor_escura(self):
        self.assertEqual(cor_do_texto("#D9B427"), "#000000")
        self.assertEqual(cor_do_texto("#05110A"), "#ffffff")

    def test_grade_do_mes_comeca_no_domingo(self):
        semanas = semanas_do_mes(2026, 12)
        self.assertEqual(semanas[0][0].isoformat(), "2026-11-29")
        self.assertEqual(semanas[-1][-1].isoformat(), "2027-01-02")
        self.assertTrue(all(len(s) == 7 for s in semanas))


class Clientes(Base):
    def test_banco_novo_ja_traz_a_prosper_capital_em_dourado(self):
        self.assertEqual(self.prosper["nome"], "Prosper Capital")
        self.assertEqual(self.prosper["cor"], "#B3A369")

    def test_reabrir_o_banco_nao_duplica_a_prosper(self):
        self.assertEqual(len(Banco(self.caminho).clientes()), 1)

    def test_cada_cliente_tem_um_endereco_de_pedido_proprio(self):
        outro = self.banco.cliente(self.banco.criar_cliente("Outro", "#112233"))
        self.assertNotEqual(outro["token"], self.prosper["token"])
        self.assertGreaterEqual(len(outro["token"]), 16)
        self.assertEqual(self.banco.cliente_por_token(outro["token"])["nome"], "Outro")
        self.assertIsNone(self.banco.cliente_por_token("inexistente"))

    def test_recusa_cor_que_nao_seja_hexadecimal(self):
        for ruim in ["red", "#12345", "#123456;background:url(x)", ""]:
            with self.assertRaises(ErroValidacao, msg=ruim):
                self.banco.criar_cliente("X", ruim)

    def test_recusa_nome_vazio_ou_repetido(self):
        with self.assertRaises(ErroValidacao):
            self.banco.criar_cliente("   ", "#112233")
        with self.assertRaises(ErroValidacao):
            self.banco.criar_cliente("prosper capital", "#112233")

    def test_altera_nome_e_cor(self):
        self.banco.atualizar_cliente(self.prosper["id"], "Prosper", "#092613")
        atual = self.banco.cliente(self.prosper["id"])
        self.assertEqual((atual["nome"], atual["cor"]), ("Prosper", "#092613"))


class Atividades(Base):
    def setUp(self):
        super().setUp()
        self.ana = self.banco.criar_colaborador("Ana")
        self.bia = self.banco.criar_colaborador("Bia")

    def criar(self, **extra):
        campos = {"cliente_id": self.prosper["id"], "titulo": "Relatório"}
        campos.update(extra)
        return self.banco.criar_atividade(**campos)

    def test_atividade_traz_a_cor_do_cliente_e_o_nome_do_responsavel(self):
        ident = self.criar(data="2026-12-10", colaborador_id=self.ana)
        a = self.banco.atividade(ident)
        self.assertEqual(a["cor"], "#B3A369")
        self.assertEqual(a["cliente"], "Prosper Capital")
        self.assertEqual(a["colaborador"], "Ana")
        self.assertEqual(a["status"], "pendente")

    def test_sem_responsavel_ou_sem_data_fica_aguardando(self):
        sem_nada = self.criar()
        sem_data = self.criar(colaborador_id=self.ana)
        sem_dono = self.criar(data="2026-12-10")
        completa = self.criar(data="2026-12-10", colaborador_id=self.ana)
        ids = {a["id"] for a in self.banco.aguardando()}
        self.assertEqual(ids, {sem_nada, sem_data, sem_dono})
        self.assertNotIn(completa, ids)

    def test_concluida_sai_da_fila_de_espera(self):
        ident = self.criar()
        self.banco.atualizar_atividade(ident, status="concluida")
        self.assertEqual(self.banco.aguardando(), [])

    def test_busca_por_periodo_cliente_e_colaborador(self):
        outro = self.banco.criar_cliente("Outro", "#112233")
        a = self.criar(data="2026-12-01", colaborador_id=self.ana)
        b = self.criar(data="2026-12-31", colaborador_id=self.bia)
        c = self.criar(data="2026-12-15", cliente_id=outro)
        self.criar(data="2027-01-01")

        def ids(**filtro):
            achadas = self.banco.atividades_entre("2026-12-01", "2026-12-31", **filtro)
            return [x["id"] for x in achadas]

        self.assertEqual(ids(), [a, c, b])
        self.assertEqual(ids(cliente_id=outro), [c])
        self.assertEqual(ids(colaborador_id=self.bia), [b])

    def test_direcionar_para_um_colaborador(self):
        ident = self.criar()
        self.banco.atualizar_atividade(ident, colaborador_id=self.bia, data="2026-12-05")
        a = self.banco.atividade(ident)
        self.assertEqual((a["colaborador"], a["data"]), ("Bia", "2026-12-05"))

    def test_recusa_dados_invalidos(self):
        casos = [
            {"titulo": "  "},
            {"titulo": "x" * 201},
            {"data": "2026-02-30"},
            {"data": "10/12/2026"},
            {"cliente_id": 999},
            {"colaborador_id": 999},
        ]
        for caso in casos:
            with self.assertRaises(ErroValidacao, msg=caso):
                self.criar(**caso)
        with self.assertRaises(ErroValidacao):
            self.banco.atualizar_atividade(self.criar(), status="qualquer")

    def test_excluir(self):
        ident = self.criar()
        self.banco.excluir_atividade(ident)
        self.assertIsNone(self.banco.atividade(ident))

    def test_remover_colaborador_devolve_pendencias_e_preserva_historico(self):
        aberta = self.criar(data="2026-12-10", colaborador_id=self.ana)
        feita = self.criar(data="2026-12-02", colaborador_id=self.ana)
        self.banco.atualizar_atividade(feita, status="concluida")

        self.banco.remover_colaborador(self.ana)

        self.assertEqual([c["nome"] for c in self.banco.colaboradores()], ["Bia"])
        self.assertIsNone(self.banco.atividade(aberta)["colaborador"])
        self.assertEqual(self.banco.atividade(feita)["colaborador"], "Ana")
        with self.assertRaises(ErroValidacao):
            self.criar(colaborador_id=self.ana)

    def test_editar_concluida_de_quem_saiu_continua_possivel(self):
        feita = self.criar(data="2026-12-02", colaborador_id=self.ana)
        self.banco.atualizar_atividade(feita, status="concluida")
        self.banco.remover_colaborador(self.ana)
        self.banco.atualizar_atividade(feita, titulo="Corrigido", colaborador_id=self.ana)
        self.assertEqual(self.banco.atividade(feita)["titulo"], "Corrigido")

    def test_reabrir_tarefa_de_quem_saiu_devolve_para_a_fila(self):
        feita = self.criar(data="2026-12-02", colaborador_id=self.ana)
        self.banco.atualizar_atividade(feita, status="concluida")
        self.banco.remover_colaborador(self.ana)
        self.banco.atualizar_atividade(feita, status="pendente")
        self.assertIsNone(self.banco.atividade(feita)["colaborador_id"])
        self.assertEqual([a["id"] for a in self.banco.aguardando()], [feita])

    def test_nome_de_quem_saiu_pode_ser_cadastrado_de_novo(self):
        self.banco.remover_colaborador(self.ana)
        self.assertEqual(self.banco.criar_colaborador("Ana"), self.ana)
        self.assertIn("Ana", [c["nome"] for c in self.banco.colaboradores()])


if __name__ == "__main__":
    unittest.main()
