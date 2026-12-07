"""Migrações do banco, aplicadas em ordem e registradas em PRAGMA user_version."""
import os
import sqlite3


def _m1(con):
    """Esquema da primeira versão (idempotente: bancos antigos já o têm)."""
    for sql in [
        """CREATE TABLE IF NOT EXISTS clientes (
            id INTEGER PRIMARY KEY,
            nome TEXT NOT NULL UNIQUE COLLATE NOCASE,
            cor TEXT NOT NULL,
            token TEXT NOT NULL UNIQUE)""",
        """CREATE TABLE IF NOT EXISTS colaboradores (
            id INTEGER PRIMARY KEY,
            nome TEXT NOT NULL UNIQUE COLLATE NOCASE,
            ativo INTEGER NOT NULL DEFAULT 1)""",
        """CREATE TABLE IF NOT EXISTS atividades (
            id INTEGER PRIMARY KEY,
            cliente_id INTEGER NOT NULL REFERENCES clientes(id),
            colaborador_id INTEGER REFERENCES colaboradores(id),
            titulo TEXT NOT NULL,
            descricao TEXT NOT NULL DEFAULT '',
            data TEXT,
            status TEXT NOT NULL DEFAULT 'pendente',
            solicitante TEXT NOT NULL DEFAULT '',
            contato TEXT NOT NULL DEFAULT '',
            criada_em TEXT NOT NULL DEFAULT (datetime('now')))""",
        "CREATE INDEX IF NOT EXISTS atividades_data ON atividades(data)",
    ]:
        con.execute(sql)


def _m2(con):
    """Contas individuais e posição na fila do rodízio."""
    for sql in [
        "ALTER TABLE colaboradores ADD COLUMN email TEXT",
        "ALTER TABLE colaboradores ADD COLUMN senha_hash TEXT",
        "ALTER TABLE colaboradores ADD COLUMN perfil TEXT NOT NULL DEFAULT 'vendedor'",
        "ALTER TABLE colaboradores ADD COLUMN participa_rodizio INTEGER NOT NULL DEFAULT 1",
        "ALTER TABLE colaboradores ADD COLUMN posicao_fila INTEGER",
        "ALTER TABLE colaboradores ADD COLUMN senha_provisoria INTEGER NOT NULL DEFAULT 0",
        "UPDATE colaboradores SET posicao_fila = id",
        "CREATE UNIQUE INDEX colaboradores_email ON colaboradores(lower(email)) "
        "WHERE email IS NOT NULL",
    ]:
        con.execute(sql)


def _m3(con):
    """Horário das atividades e configurações do expediente."""
    for sql in [
        "ALTER TABLE atividades ADD COLUMN hora TEXT",
        "ALTER TABLE atividades ADD COLUMN duracao_min INTEGER NOT NULL DEFAULT 60",
        "ALTER TABLE atividades ADD COLUMN motivo_espera TEXT NOT NULL DEFAULT ''",
        "CREATE TABLE config (chave TEXT PRIMARY KEY, valor TEXT NOT NULL)",
    ]:
        con.execute(sql)


def _m4(con):
    """Bloqueios de horário marcados pelo próprio vendedor ou pelo gestor."""
    con.execute("""CREATE TABLE bloqueios (
        id INTEGER PRIMARY KEY,
        colaborador_id INTEGER NOT NULL REFERENCES colaboradores(id),
        inicio TEXT NOT NULL,
        fim TEXT NOT NULL,
        motivo TEXT NOT NULL DEFAULT '')""")
    con.execute("CREATE INDEX bloqueios_pessoa ON bloqueios(colaborador_id, inicio)")


def _m5(con):
    """Agendas conectadas e estados do fluxo de autorização (OAuth)."""
    con.execute("""CREATE TABLE agendas (
        colaborador_id INTEGER PRIMARY KEY REFERENCES colaboradores(id),
        provedor TEXT NOT NULL,
        email_conta TEXT NOT NULL,
        refresh_cifrado TEXT NOT NULL,
        extras_json TEXT NOT NULL DEFAULT '{}',
        ultimo_erro TEXT NOT NULL DEFAULT '',
        reconectar INTEGER NOT NULL DEFAULT 0)""")
    con.execute("""CREATE TABLE oauth_estados (
        estado TEXT PRIMARY KEY,
        colaborador_id INTEGER NOT NULL,
        expira_em TEXT NOT NULL)""")


def _m6(con):
    """Eventos criados nas agendas pessoais, um por atividade."""
    con.execute("""CREATE TABLE eventos (
        atividade_id INTEGER PRIMARY KEY,
        colaborador_id INTEGER NOT NULL,
        provedor TEXT NOT NULL,
        evento_id TEXT NOT NULL DEFAULT '',
        estado TEXT NOT NULL,
        erro TEXT NOT NULL DEFAULT '')""")


def _m7(con):
    """Agenda em que cada evento foi criado e versão da sessão (muda ao redefinir a senha)."""
    con.execute("ALTER TABLE eventos ADD COLUMN ref TEXT NOT NULL DEFAULT ''")
    con.execute("ALTER TABLE colaboradores ADD COLUMN versao_sessao INTEGER NOT NULL DEFAULT 0")


def _m8(con):
    """Dourado oficial da Prosper Capital (só se a cor ainda for a antiga, tirada do site)."""
    con.execute("UPDATE clientes SET cor = '#B3A369' "
                "WHERE nome = 'Prosper Capital' AND upper(cor) = '#D9B427'")


# Cada tarefa seguinte acrescenta uma função aqui; a posição é a versão.
MIGRACOES = [_m1, _m2, _m3, _m4, _m5, _m6, _m7, _m8]


def _tem_tabelas(con):
    return con.execute(
        "SELECT count(*) FROM sqlite_master WHERE type = 'table'").fetchone()[0] > 0


def _copiar(con, destino):
    if os.path.exists(destino):
        return
    copia = sqlite3.connect(destino)
    try:
        con.backup(copia)
    finally:
        copia.close()
    os.chmod(destino, 0o600)


def migrar(caminho):
    """Aplica as migrações pendentes e devolve a versão final.

    Antes de alterar um banco que já tem dados, guarda uma cópia ao lado dele.
    """
    con = sqlite3.connect(caminho, isolation_level=None)
    try:
        versao = con.execute("PRAGMA user_version").fetchone()[0]
        if versao >= len(MIGRACOES):
            return versao
        if _tem_tabelas(con):
            _copiar(con, f"{caminho}.bak-v{versao}")
        for numero in range(versao, len(MIGRACOES)):
            con.execute("BEGIN IMMEDIATE")
            try:
                MIGRACOES[numero](con)
                con.execute(f"PRAGMA user_version = {numero + 1}")
                con.execute("COMMIT")
            except BaseException:
                con.execute("ROLLBACK")
                raise
        return len(MIGRACOES)
    finally:
        con.close()
