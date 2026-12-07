"""Acesso ao banco SQLite. Cada operação abre a própria conexão."""
import contextlib
import datetime
import json
import secrets
import sqlite3

from .agendas import Conexao
from .contas import conferir_senha, hash_senha
from .migracoes import migrar
from .regras import (CONFIG_PADRAO, STATUS, ErroValidacao, intervalo, texto, validar_config,
                     validar_cor, validar_data, validar_duracao, validar_email,
                     validar_hora, validar_perfil, validar_senha)

# Nunca inclui senha_hash: o que sai do banco para as telas não carrega a senha.
COLUNAS_USUARIO = ("id, nome, ativo, email, perfil, participa_rodizio, "
                   "posicao_fila, senha_provisoria, versao_sessao")
SAL_FALSO = hash_senha("não existe ninguém com esta senha")

SELECAO = """
SELECT a.*, c.nome AS cliente, c.cor AS cor, p.nome AS colaborador
FROM atividades a
JOIN clientes c ON c.id = a.cliente_id
LEFT JOIN colaboradores p ON p.id = a.colaborador_id
"""


class Banco:
    def __init__(self, caminho):
        self.caminho = caminho
        migrar(caminho)
        if not self.clientes():
            self.criar_cliente("Prosper Capital", "#B3A369")

    @contextlib.contextmanager
    def _conexao(self):
        con = sqlite3.connect(self.caminho, timeout=10)
        con.row_factory = sqlite3.Row
        con.execute("PRAGMA foreign_keys = ON")
        try:
            with con:  # confirma ao sair, desfaz em caso de erro
                yield con
        finally:
            con.close()

    def _linhas(self, sql, valores=()):
        with self._conexao() as con:
            return [dict(linha) for linha in con.execute(sql, valores)]

    def _linha(self, sql, valores=()):
        linhas = self._linhas(sql, valores)
        return linhas[0] if linhas else None

    def _executar(self, sql, valores=()):
        with self._conexao() as con:
            return con.execute(sql, valores).lastrowid

    # Clientes

    def clientes(self):
        return self._linhas("SELECT * FROM clientes ORDER BY nome")

    def cliente(self, ident):
        return self._linha("SELECT * FROM clientes WHERE id = ?", (ident,))

    def cliente_por_token(self, token):
        return self._linha("SELECT * FROM clientes WHERE token = ?", (token,))

    def criar_cliente(self, nome, cor):
        nome = texto(nome, "nome", 80, obrigatorio=True)
        try:
            return self._executar(
                "INSERT INTO clientes (nome, cor, token) VALUES (?, ?, ?)",
                (nome, validar_cor(cor), secrets.token_urlsafe(16)))
        except sqlite3.IntegrityError:
            raise ErroValidacao("Já existe um cliente com esse nome.") from None

    def atualizar_cliente(self, ident, nome, cor):
        nome = texto(nome, "nome", 80, obrigatorio=True)
        try:
            self._executar("UPDATE clientes SET nome = ?, cor = ? WHERE id = ?",
                           (nome, validar_cor(cor), ident))
        except sqlite3.IntegrityError:
            raise ErroValidacao("Já existe um cliente com esse nome.") from None

    # Colaboradores

    def colaboradores(self, so_ativos=True):
        filtro = "WHERE ativo = 1" if so_ativos else ""
        return self._linhas(
            f"SELECT {COLUNAS_USUARIO} FROM colaboradores {filtro} ORDER BY nome")

    def _fim_da_fila(self, con):
        return con.execute(
            "SELECT coalesce(max(posicao_fila), 0) + 1 FROM colaboradores").fetchone()[0]

    def criar_colaborador(self, nome):
        """Cria (ou reativa) um vendedor sem acesso ao sistema."""
        nome = texto(nome, "nome", 80, obrigatorio=True)
        existente = self._linha("SELECT * FROM colaboradores WHERE nome = ?", (nome,))
        with self._conexao() as con:
            if existente is None:
                return con.execute(
                    "INSERT INTO colaboradores (nome, posicao_fila) VALUES (?, ?)",
                    (nome, self._fim_da_fila(con))).lastrowid
            if existente["ativo"]:
                raise ErroValidacao("Já existe um colaborador com esse nome.")
            con.execute("UPDATE colaboradores SET ativo = 1, nome = ?, posicao_fila = ? "
                        "WHERE id = ?", (nome, self._fim_da_fila(con), existente["id"]))
        return existente["id"]

    # Usuários (colaboradores com acesso)

    def usuario(self, ident):
        return self._linha(
            f"SELECT {COLUNAS_USUARIO} FROM colaboradores WHERE id = ?", (ident,))

    def criar_usuario(self, nome, email, perfil, senha, provisoria=False,
                      participa_rodizio=True):
        nome = texto(nome, "nome", 80, obrigatorio=True)
        email = validar_email(email)
        perfil = validar_perfil(perfil)
        senha = validar_senha(senha)
        try:
            with self._conexao() as con:
                return con.execute(
                    "INSERT INTO colaboradores (nome, email, senha_hash, perfil, "
                    "participa_rodizio, posicao_fila, senha_provisoria) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (nome, email, hash_senha(senha), perfil, int(participa_rodizio),
                     self._fim_da_fila(con), int(provisoria))).lastrowid
        except sqlite3.IntegrityError:
            raise ErroValidacao("Já existe um usuário com esse nome ou e-mail.") from None

    def autenticar(self, email, senha):
        email = (email or "").strip().lower()
        linha = self._linha(
            "SELECT id, senha_hash FROM colaboradores "
            "WHERE lower(email) = ? AND ativo = 1 AND senha_hash IS NOT NULL", (email,))
        # Sempre faz a conta, para não revelar por tempo se o e-mail existe.
        conferiu = conferir_senha(senha or "", linha["senha_hash"] if linha else SAL_FALSO)
        return self.usuario(linha["id"]) if linha and conferiu else None

    def trocar_senha(self, ident, nova, provisoria=False):
        """Troca a senha. Uma senha provisória (redefinição pelo gestor) encerra as sessões abertas."""
        self._executar(
            "UPDATE colaboradores SET senha_hash = ?, senha_provisoria = ?, "
            "versao_sessao = versao_sessao + ? WHERE id = ?",
            (hash_senha(validar_senha(nova)), int(provisoria), int(provisoria), ident))

    def reativar_usuario(self, ident):
        """Traz de volta um usuário removido, no fim da fila do rodízio."""
        with self._conexao() as con:
            con.execute("UPDATE colaboradores SET ativo = 1, posicao_fila = ? "
                        "WHERE id = ? AND ativo = 0", (self._fim_da_fila(con), ident))

    def _exigir_outro_gestor(self, ident):
        """Impede ficar sem gestor ativo ao rebaixar ou remover o único."""
        atual = self.usuario(ident)
        if atual and atual["perfil"] == "gestor" and atual["ativo"]:
            outros = self._linha(
                "SELECT count(*) AS n FROM colaboradores "
                "WHERE perfil = 'gestor' AND ativo = 1 AND id <> ?", (ident,))
            if not outros["n"]:
                raise ErroValidacao("É preciso manter pelo menos um gestor.")

    def definir_acesso(self, ident, email, perfil, participa_rodizio):
        email, perfil = validar_email(email), validar_perfil(perfil)
        if perfil != "gestor":
            self._exigir_outro_gestor(ident)
        try:
            self._executar(
                "UPDATE colaboradores SET email = ?, perfil = ?, participa_rodizio = ? "
                "WHERE id = ?", (email, perfil, int(participa_rodizio), ident))
        except sqlite3.IntegrityError:
            raise ErroValidacao("Já existe um usuário com esse e-mail.") from None

    def abertas_do(self, colaborador_id):
        """Ids das atividades ainda não concluídas deste colaborador."""
        return [l["id"] for l in self._linhas(
            "SELECT id FROM atividades WHERE colaborador_id = ? AND status <> 'concluida' "
            "ORDER BY data, hora, id", (colaborador_id,))]

    def remover_colaborador(self, ident):
        """Desativa, devolvendo à fila o que ainda não foi concluído."""
        self._exigir_outro_gestor(ident)
        with self._conexao() as con:
            con.execute("UPDATE atividades SET colaborador_id = NULL "
                        "WHERE colaborador_id = ? AND status <> 'concluida'", (ident,))
            con.execute("UPDATE colaboradores SET ativo = 0 WHERE id = ?", (ident,))

    # Configurações do expediente

    def config(self):
        guardado = {l["chave"]: l["valor"]
                    for l in self._linhas("SELECT chave, valor FROM config")}
        return {**CONFIG_PADRAO, **guardado}

    def definir_config(self, **valores):
        limpo = validar_config({**self.config(), **valores})
        with self._conexao() as con:
            for chave in valores:
                con.execute("INSERT OR REPLACE INTO config (chave, valor) VALUES (?, ?)",
                            (chave, limpo[chave]))

    # Agendas conectadas

    def salvar_agenda(self, colaborador_id, conexao, cofre):
        """Guarda (ou troca) a agenda da pessoa; a autorização vai cifrada."""
        self._executar(
            "INSERT OR REPLACE INTO agendas (colaborador_id, provedor, email_conta, "
            "refresh_cifrado, extras_json, ultimo_erro, reconectar) VALUES (?, ?, ?, ?, ?, '', 0)",
            (colaborador_id, conexao.provedor, conexao.email,
             cofre.cifrar(conexao.refresh_token), json.dumps(conexao.extras)))

    def agenda_do(self, colaborador_id):
        """Dados públicos da conexão (nunca a autorização)."""
        return self._linha(
            "SELECT colaborador_id, provedor, email_conta, ultimo_erro, reconectar "
            "FROM agendas WHERE colaborador_id = ?", (colaborador_id,))

    def conexao_do(self, colaborador_id, cofre):
        linha = self._linha("SELECT * FROM agendas WHERE colaborador_id = ?", (colaborador_id,))
        if linha is None:
            return None
        return Conexao(linha["provedor"], linha["email_conta"],
                       cofre.decifrar(linha["refresh_cifrado"]),
                       json.loads(linha["extras_json"]))

    def atualizar_refresh(self, colaborador_id, refresh_token, cofre):
        """Guarda o refresh token novo que o provedor devolveu (a Microsoft o rotaciona)."""
        self._executar("UPDATE agendas SET refresh_cifrado = ? WHERE colaborador_id = ?",
                       (cofre.cifrar(refresh_token), colaborador_id))

    def marcar_agenda(self, colaborador_id, reconectar=None, erro=None):
        if reconectar is not None:
            self._executar("UPDATE agendas SET reconectar = ? WHERE colaborador_id = ?",
                           (int(reconectar), colaborador_id))
        if erro is not None:
            self._executar("UPDATE agendas SET ultimo_erro = ? WHERE colaborador_id = ?",
                           (erro[:200], colaborador_id))

    def agendas_com_problema(self):
        """Quem precisa reconectar ou teve falha na última consulta (só ativos)."""
        return self._linhas(
            "SELECT c.id, c.nome, a.reconectar, a.ultimo_erro FROM agendas a "
            "JOIN colaboradores c ON c.id = a.colaborador_id "
            "WHERE c.ativo = 1 AND (a.reconectar = 1 OR a.ultimo_erro <> '') ORDER BY c.nome")

    def remover_agenda(self, colaborador_id):
        self._executar("DELETE FROM agendas WHERE colaborador_id = ?", (colaborador_id,))

    @staticmethod
    def _agora_utc(agora):
        return (agora or datetime.datetime.now(datetime.timezone.utc)).strftime(
            "%Y-%m-%dT%H:%M:%S")

    def criar_estado_oauth(self, colaborador_id, agora=None):
        agora = agora or datetime.datetime.now(datetime.timezone.utc)
        estado = secrets.token_urlsafe(24)
        validade = (agora + datetime.timedelta(minutes=10)).strftime("%Y-%m-%dT%H:%M:%S")
        with self._conexao() as con:
            con.execute("DELETE FROM oauth_estados WHERE expira_em <= ?",
                        (self._agora_utc(agora),))
            con.execute("INSERT INTO oauth_estados (estado, colaborador_id, expira_em) "
                        "VALUES (?, ?, ?)", (estado, colaborador_id, validade))
        return estado

    def consumir_estado_oauth(self, estado, colaborador_id, agora=None):
        """Aceita o estado uma única vez, da mesma pessoa, antes de expirar."""
        with self._conexao() as con:
            apagadas = con.execute(
                "DELETE FROM oauth_estados WHERE estado = ? AND colaborador_id = ? "
                "AND expira_em > ?", (estado, colaborador_id, self._agora_utc(agora))).rowcount
        return apagadas == 1

    # Eventos nas agendas

    def evento_da(self, atividade_id):
        return self._linha("SELECT * FROM eventos WHERE atividade_id = ?", (atividade_id,))

    def gravar_evento(self, atividade_id, colaborador_id, provedor, evento_id, estado,
                      erro="", ref=""):
        self._executar(
            "INSERT OR REPLACE INTO eventos (atividade_id, colaborador_id, provedor, "
            "evento_id, estado, erro, ref) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (atividade_id, colaborador_id, provedor, evento_id, estado, erro, ref))

    def apagar_registro_evento(self, atividade_id):
        self._executar("DELETE FROM eventos WHERE atividade_id = ?", (atividade_id,))

    # Fila do rodízio

    def fila(self, exigir_agenda=False):
        """Quem participa do rodízio, na ordem da fila."""
        filtro = ""
        if exigir_agenda:
            filtro = " AND id IN (SELECT colaborador_id FROM agendas)"
        return self._linhas(
            f"SELECT {COLUNAS_USUARIO} FROM colaboradores "
            f"WHERE ativo = 1 AND participa_rodizio = 1{filtro} "
            "ORDER BY posicao_fila, id")

    def atribuir(self, atividade_id, colaborador_id, motivo_espera="", passar_vez=False):
        """Define o responsável (ou o motivo da espera); passar_vez manda-o ao fim da fila."""
        with self._conexao() as con:
            con.execute("UPDATE atividades SET colaborador_id = ?, motivo_espera = ? "
                        "WHERE id = ?", (colaborador_id, motivo_espera, atividade_id))
            if passar_vez and colaborador_id is not None:
                con.execute("UPDATE colaboradores SET posicao_fila = ? WHERE id = ?",
                            (self._fim_da_fila(con), colaborador_id))

    # Bloqueios e ocupação

    @staticmethod
    def _iso(momento):
        return momento.strftime("%Y-%m-%dT%H:%M")

    def criar_bloqueio(self, colaborador_id, inicio, fim, motivo=""):
        if fim <= inicio:
            raise ErroValidacao("O bloqueio precisa terminar depois de começar.")
        if not self._linha("SELECT 1 FROM colaboradores WHERE id = ? AND ativo = 1",
                           (colaborador_id,)):
            raise ErroValidacao("Escolha um colaborador válido.")
        return self._executar(
            "INSERT INTO bloqueios (colaborador_id, inicio, fim, motivo) VALUES (?, ?, ?, ?)",
            (colaborador_id, self._iso(inicio), self._iso(fim),
             texto(motivo, "motivo", 120)))

    def bloqueio(self, ident):
        return self._linha("SELECT * FROM bloqueios WHERE id = ?", (ident,))

    def bloqueios_do(self, colaborador_id):
        return self._linhas("SELECT * FROM bloqueios WHERE colaborador_id = ? "
                            "ORDER BY inicio, id", (colaborador_id,))

    def excluir_bloqueio(self, ident):
        self._executar("DELETE FROM bloqueios WHERE id = ?", (ident,))

    def ocupado_no_sistema(self, colaborador_id, inicio, fim, ignorar_atividade=None):
        """Há atividade aberta ou bloqueio sobrepondo [inicio, fim)? Encostar não conta."""
        if self._linha("SELECT 1 FROM bloqueios WHERE colaborador_id = ? "
                       "AND inicio < ? AND fim > ?",
                       (colaborador_id, self._iso(fim), self._iso(inicio))):
            return True
        um_dia = datetime.timedelta(days=1)
        candidatas = self._linhas(
            "SELECT id, data, hora, duracao_min FROM atividades "
            "WHERE colaborador_id = ? AND status <> 'concluida' AND hora IS NOT NULL "
            "AND data BETWEEN ? AND ?",
            (colaborador_id, (inicio - um_dia).date().isoformat(), fim.date().isoformat()))
        for a in candidatas:
            if a["id"] == ignorar_atividade:
                continue
            comeca, termina = intervalo(a["data"], a["hora"], a["duracao_min"])
            if comeca < fim and termina > inicio:
                return True
        return False

    # Atividades

    def atividade(self, ident):
        return self._linha(SELECAO + "WHERE a.id = ?", (ident,))

    def atividades_entre(self, inicio, fim, cliente_id=None, colaborador_id=None):
        sql = SELECAO + "WHERE a.data BETWEEN ? AND ?"
        valores = [inicio, fim]
        if cliente_id is not None:
            sql += " AND a.cliente_id = ?"
            valores.append(cliente_id)
        if colaborador_id is not None:
            sql += " AND a.colaborador_id = ?"
            valores.append(colaborador_id)
        return self._linhas(sql + " ORDER BY a.data, a.id", valores)

    def aguardando(self):
        return self._linhas(
            SELECAO + "WHERE a.status <> 'concluida' "
            "AND (a.colaborador_id IS NULL OR a.data IS NULL) "
            "ORDER BY a.data IS NULL, a.data, a.id")

    def _validar_atividade(self, campos, colaborador_atual=None):
        data = validar_data(campos["data"])
        hora = validar_hora(campos.get("hora"))
        if hora and not data:
            raise ErroValidacao("Informe a data junto com o horário.")
        duracao = campos.get("duracao_min")
        duracao = validar_duracao(
            duracao if duracao not in (None, "") else self.config()["duracao_padrao"])
        limpos = {
            "titulo": texto(campos["titulo"], "título", 200, obrigatorio=True),
            "descricao": texto(campos["descricao"], "descrição", 4000),
            "solicitante": texto(campos["solicitante"], "solicitante", 120),
            "contato": texto(campos["contato"], "contato", 120),
            "data": data,
            "hora": hora,
            "duracao_min": duracao,
            "status": campos["status"],
            "cliente_id": campos["cliente_id"],
            "colaborador_id": campos["colaborador_id"],
        }
        if limpos["status"] not in STATUS:
            raise ErroValidacao("Situação inválida.")
        if self.cliente(limpos["cliente_id"]) is None:
            raise ErroValidacao("Escolha um cliente válido.")
        dono = limpos["colaborador_id"]
        if dono is not None and not self._linha(
                "SELECT 1 FROM colaboradores WHERE id = ? AND ativo = 1", (dono,)):
            # Quem saiu só permanece no histórico do que já era seu.
            if dono != colaborador_atual:
                raise ErroValidacao("Escolha um colaborador válido.")
            if limpos["status"] != "concluida":
                limpos["colaborador_id"] = None
        return limpos

    def criar_atividade(self, cliente_id, titulo, descricao="", data=None,
                        colaborador_id=None, solicitante="", contato="", hora=None,
                        duracao_min=None):
        limpos = self._validar_atividade({
            "cliente_id": cliente_id, "titulo": titulo, "descricao": descricao,
            "data": data, "hora": hora, "duracao_min": duracao_min,
            "colaborador_id": colaborador_id, "status": "pendente",
            "solicitante": solicitante, "contato": contato})
        colunas = ", ".join(limpos)
        marcas = ", ".join("?" * len(limpos))
        return self._executar(f"INSERT INTO atividades ({colunas}) VALUES ({marcas})",
                              list(limpos.values()))

    def atualizar_atividade(self, ident, **mudancas):
        atual = self.atividade(ident)
        if atual is None:
            raise ErroValidacao("Atividade não encontrada.")
        limpos = self._validar_atividade({**atual, **mudancas}, atual["colaborador_id"])
        if limpos["colaborador_id"] is not None:
            limpos["motivo_espera"] = ""  # já tem responsável: some o motivo da espera
        atribuicoes = ", ".join(f"{coluna} = ?" for coluna in limpos)
        self._executar(f"UPDATE atividades SET {atribuicoes} WHERE id = ?",
                       [*limpos.values(), ident])

    def excluir_atividade(self, ident):
        self._executar("DELETE FROM atividades WHERE id = ?", (ident,))
