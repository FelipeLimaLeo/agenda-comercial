import os
import sqlite3
import unittest

from calendario.banco import Banco
from calendario.contas import conferir_senha, hash_senha, senha_provisoria
from calendario.regras import ErroValidacao
from tests.test_banco import Base
from tests.test_migracoes import criar_banco_antigo


class Senhas(unittest.TestCase):
    def test_hash_confere_e_nao_repete(self):
        a, b = hash_senha("senha-longa-1"), hash_senha("senha-longa-1")
        self.assertTrue(a.startswith("scrypt$"))
        self.assertNotEqual(a, b)
        self.assertTrue(conferir_senha("senha-longa-1", a))
        self.assertFalse(conferir_senha("outra-senha-1", a))

    def test_guardado_malformado_nao_confere_nem_quebra(self):
        for ruim in ["", "x", "scrypt$1$2", "md5$a$b$c$d$e"]:
            self.assertFalse(conferir_senha("qualquer", ruim))

    def test_senha_provisoria_tem_12_caracteres_e_varia(self):
        self.assertEqual(len(senha_provisoria()), 12)
        self.assertNotEqual(senha_provisoria(), senha_provisoria())


class Usuarios(Base):
    def criar(self, nome="Ana", email="Ana@X.com", perfil="vendedor", senha="senha-longa-1", **extra):
        return self.banco.criar_usuario(nome, email, perfil, senha, **extra)

    def test_senha_nao_fica_em_texto_nem_o_hash_sai_no_dicionario(self):
        uid = self.criar()
        usuario = self.banco.usuario(uid)
        self.assertNotIn("senha-longa-1", str(usuario))
        self.assertNotIn("senha_hash", usuario)
        self.assertEqual(usuario["email"], "ana@x.com")

    def test_autentica_com_email_sem_diferenciar_caixa(self):
        uid = self.criar()
        self.assertEqual(self.banco.autenticar("ANA@x.com", "senha-longa-1")["id"], uid)
        self.assertIsNone(self.banco.autenticar("ana@x.com", "errada-errada"))
        self.assertIsNone(self.banco.autenticar("ninguem@x.com", "senha-longa-1"))

    def test_recusa_email_repetido_invalido_senha_curta_e_perfil_invalido(self):
        self.criar()
        casos = [
            {"nome": "Bia", "email": "ana@x.com"},
            {"nome": "Bia", "email": "sem-arroba"},
            {"nome": "Bia", "email": "bia@x.com", "senha": "curta"},
            {"nome": "Bia", "email": "bia@x.com", "perfil": "chefe"},
            {"nome": "Ana", "email": "outra@x.com"},
        ]
        for caso in casos:
            with self.assertRaises(ErroValidacao, msg=caso):
                self.criar(**caso)

    def test_desativado_nao_autentica(self):
        uid = self.criar()
        self.banco.remover_colaborador(uid)
        self.assertIsNone(self.banco.autenticar("ana@x.com", "senha-longa-1"))

    def test_sem_senha_cadastrada_nao_autentica(self):
        uid = self.banco.criar_colaborador("Legado")
        self.banco.definir_acesso(uid, "legado@x.com", "vendedor", True)
        self.assertIsNone(self.banco.autenticar("legado@x.com", ""))

    def test_novo_usuario_vai_para_o_fim_da_fila(self):
        a = self.criar()
        b = self.criar("Bia", "bia@x.com")
        c = self.banco.criar_colaborador("Caio")
        posicoes = {u["id"]: u["posicao_fila"] for u in self.banco.colaboradores()}
        self.assertLess(posicoes[a], posicoes[b])
        self.assertLess(posicoes[b], posicoes[c])

    def test_trocar_senha_zera_a_provisoria(self):
        uid = self.criar(provisoria=True)
        self.assertEqual(self.banco.usuario(uid)["senha_provisoria"], 1)
        self.banco.trocar_senha(uid, "nova-senha-123")
        self.assertEqual(self.banco.usuario(uid)["senha_provisoria"], 0)
        self.assertIsNone(self.banco.autenticar("ana@x.com", "senha-longa-1"))
        self.assertEqual(self.banco.autenticar("ana@x.com", "nova-senha-123")["id"], uid)

    def test_redefinir_como_provisoria(self):
        uid = self.criar()
        self.banco.trocar_senha(uid, "provisoria-99", provisoria=True)
        self.assertEqual(self.banco.usuario(uid)["senha_provisoria"], 1)

    def test_definir_acesso_altera_email_perfil_e_participacao(self):
        uid = self.criar()
        self.banco.definir_acesso(uid, "novo@x.com", "gestor", False)
        u = self.banco.usuario(uid)
        self.assertEqual((u["email"], u["perfil"], u["participa_rodizio"]),
                         ("novo@x.com", "gestor", 0))

    def test_nao_deixa_remover_o_ultimo_gestor_ativo_por_engano_de_perfil(self):
        gestor = self.criar("Gil", "gil@x.com", "gestor")
        with self.assertRaises(ErroValidacao):
            self.banco.definir_acesso(gestor, "gil@x.com", "vendedor", True)


class MigracaoDeContas(unittest.TestCase):
    def test_colaboradores_antigos_viram_vendedores_sem_acesso_na_ordem_do_id(self):
        import tempfile
        pasta = tempfile.TemporaryDirectory()
        self.addCleanup(pasta.cleanup)
        caminho = os.path.join(pasta.name, "t.db")
        criar_banco_antigo(caminho)
        con = sqlite3.connect(caminho)
        con.execute("INSERT INTO colaboradores (nome) VALUES ('Zeca'), ('Abel')")
        con.commit()
        con.close()
        banco = Banco(caminho)
        todos = sorted(banco.colaboradores(), key=lambda u: u["posicao_fila"])
        self.assertEqual([u["nome"] for u in todos], ["Zeca", "Abel"])
        self.assertTrue(all(u["perfil"] == "vendedor" and u["email"] is None for u in todos))
        self.assertIsNone(banco.autenticar("zeca@x.com", "qualquer-coisa"))


if __name__ == "__main__":
    unittest.main()


class CriarGestor(Base):
    def test_cria_gestor_pedindo_a_senha_duas_vezes(self):
        import criar_gestor
        respostas = iter(["Gil", "gil@x.com"])
        senhas = iter(["senha-longa-1", "senha-longa-1"])
        uid = criar_gestor.principal(self.banco, lambda _: next(respostas),
                                     lambda _: next(senhas))
        self.assertEqual(self.banco.usuario(uid)["perfil"], "gestor")
        self.assertEqual(self.banco.autenticar("gil@x.com", "senha-longa-1")["id"], uid)

    def test_senhas_diferentes_nao_criam(self):
        import criar_gestor
        respostas = iter(["Gil", "gil@x.com"])
        senhas = iter(["senha-longa-1", "senha-longa-2"])
        with self.assertRaises(ErroValidacao):
            criar_gestor.principal(self.banco, lambda _: next(respostas),
                                   lambda _: next(senhas))
        self.assertIsNone(self.banco.autenticar("gil@x.com", "senha-longa-1"))
