"""Mantém os eventos das agendas pessoais iguais às atividades, e consulta a ocupação."""
import contextlib
import logging

from .agendas import Evento, EventoNaoEncontrado, ReautorizacaoNecessaria
from .regras import intervalo
from .rodizio import ConsultaFalhou

LEMBRETE_MIN = 30
registro = logging.getLogger("calendario")


def _evento(atividade):
    inicio, fim = intervalo(atividade["data"], atividade["hora"], atividade["duracao_min"])
    linhas = [f"Cliente: {atividade['cliente']}"]
    for rotulo, chave in [("Solicitante", "solicitante"), ("Contato", "contato")]:
        if atividade[chave]:
            linhas.append(f"{rotulo}: {atividade[chave]}")
    if atividade["descricao"]:
        linhas += ["", atividade["descricao"]]
    return Evento(f"{atividade['cliente']}: {atividade['titulo']}", "\n".join(linhas),
                  inicio, fim, LEMBRETE_MIN)


def _conexao(banco, provedores, cofre, colaborador_id):
    conexao = banco.conexao_do(colaborador_id, cofre)
    return (conexao, provedores.get(conexao.provedor)) if conexao else (None, None)


@contextlib.contextmanager
def _persistindo(banco, cofre, colaborador_id, conexao):
    """Guarda o refresh token novo, mesmo que a chamada ao provedor falhe."""
    try:
        yield
    finally:
        if conexao.renovada:
            banco.atualizar_refresh(colaborador_id, conexao.refresh_token, cofre)
            conexao.renovada = False


@contextlib.contextmanager
def _na_agenda_do_evento(conexao, ref):
    """Aponta a conexão para a agenda em que o evento foi criado (pode ter mudado depois)."""
    antigo = conexao.extras
    if ref and antigo.get("calendario_id") != ref:
        conexao.extras = {**antigo, "calendario_id": ref}
    try:
        yield
    finally:
        conexao.extras = antigo


def _pendente(banco, atividade_id, colaborador_id, provedor, evento_id, erro, ref=""):
    banco.gravar_evento(atividade_id, colaborador_id, provedor, evento_id, "pendente",
                        str(erro)[:200], ref=ref)


def _apagar_antigo(banco, provedores, cofre, gravado):
    """True quando o evento antigo saiu, ou quando já não há como mexer nele."""
    conexao, provedor = _conexao(banco, provedores, cofre, gravado["colaborador_id"])
    if conexao is None or provedor is None or not gravado["evento_id"]:
        # Agenda desconectada: o evento permanece lá, como combinado.
        banco.apagar_registro_evento(gravado["atividade_id"])
        return True
    try:
        with _persistindo(banco, cofre, gravado["colaborador_id"], conexao), \
                _na_agenda_do_evento(conexao, gravado["ref"]):
            provedor.apagar_evento(conexao, gravado["evento_id"])
    except ReautorizacaoNecessaria:
        banco.marcar_agenda(gravado["colaborador_id"], reconectar=True,
                            erro="Autorização revogada")
        _pendente(banco, gravado["atividade_id"], gravado["colaborador_id"],
                  gravado["provedor"], gravado["evento_id"], "Autorização revogada",
                  gravado["ref"])
        return False
    except ConsultaFalhou as erro:
        _pendente(banco, gravado["atividade_id"], gravado["colaborador_id"],
                  gravado["provedor"], gravado["evento_id"], erro, gravado["ref"])
        return False
    banco.apagar_registro_evento(gravado["atividade_id"])
    return True


def _sincronizar(banco, provedores, cofre, atividade_id):
    atividade = banco.atividade(atividade_id)
    if atividade is not None and atividade["status"] == "concluida":
        return  # o evento de uma atividade concluída permanece
    gravado = banco.evento_da(atividade_id)
    dono = atividade["colaborador_id"] if atividade else None
    tem_horario = atividade is not None and atividade["hora"] and atividade["data"]
    conexao, provedor = (_conexao(banco, provedores, cofre, dono)
                         if dono and tem_horario else (None, None))
    if gravado and (conexao is None or gravado["colaborador_id"] != dono
                    or gravado["provedor"] != conexao.provedor):
        if not _apagar_antigo(banco, provedores, cofre, gravado):
            return
        gravado = None
    if conexao is None:
        return
    if provedor is None:
        _pendente(banco, atividade_id, dono, conexao.provedor, "", "Integração não configurada")
        return
    antigo = gravado["evento_id"] if gravado else ""
    ref_antiga = gravado["ref"] if gravado else ""
    try:
        with _persistindo(banco, cofre, dono, conexao):
            evento = _evento(atividade)
            evento_id = None
            if antigo:
                try:
                    with _na_agenda_do_evento(conexao, ref_antiga):
                        provedor.atualizar_evento(conexao, antigo, evento)
                    evento_id, ref = antigo, ref_antiga
                except EventoNaoEncontrado:
                    pass  # o evento sumiu da agenda (apagado à mão): cria de novo
            if evento_id is None:
                evento_id = provedor.criar_evento(conexao, evento)
                ref = conexao.extras.get("calendario_id", "")
        banco.gravar_evento(atividade_id, dono, conexao.provedor, evento_id, "ok", "", ref=ref)
    except ReautorizacaoNecessaria:
        banco.marcar_agenda(dono, reconectar=True, erro="Autorização revogada")
        _pendente(banco, atividade_id, dono, conexao.provedor, antigo, "Autorização revogada",
                  ref_antiga)
    except ConsultaFalhou as erro:
        _pendente(banco, atividade_id, dono, conexao.provedor, antigo, erro, ref_antiga)


def sincronizar(banco, provedores, cofre, atividade_id):
    """Reconcilia o evento da atividade com o que o sistema decidiu.

    Falhas não desfazem a atribuição: o evento fica "pendente" para nova tentativa.
    Erro inesperado também vira "pendente", para o gestor ver.
    """
    try:
        _sincronizar(banco, provedores, cofre, atividade_id)
    except Exception as erro:  # noqa: BLE001 - o gestor precisa ver, e a atribuição fica
        registro.warning("falha ao sincronizar a atividade (%s)", type(erro).__name__)
        atividade = banco.atividade(atividade_id)
        if atividade and atividade["colaborador_id"]:
            gravado = banco.evento_da(atividade_id)
            _pendente(banco, atividade_id, atividade["colaborador_id"],
                      gravado["provedor"] if gravado else "",
                      gravado["evento_id"] if gravado else "",
                      "Erro inesperado ao enviar à agenda",
                      gravado["ref"] if gravado else "")


def sincronizar_exclusao(banco, provedores, cofre, atividade_id):
    """Apaga o evento de uma atividade prestes a ser excluída (chamar antes de excluir)."""
    gravado = banco.evento_da(atividade_id)
    if gravado is None:
        return
    _apagar_antigo(banco, provedores, cofre, gravado)
    banco.apagar_registro_evento(atividade_id)


def ocupacao_da_agenda(banco, provedores, cofre):
    """Monta a função `Ocupacao` do rodízio sobre as agendas conectadas."""
    return _consulta_da_agenda(banco, provedores, cofre, "ocupado")


def intervalos_da_agenda(banco, provedores, cofre):
    """Igual, mas devolve os intervalos ocupados de um período (horários do formulário)."""
    return _consulta_da_agenda(banco, provedores, cofre, "ocupacoes")


def _consulta_da_agenda(banco, provedores, cofre, metodo):
    def consultar(usuario, inicio, fim):
        pessoa = usuario["id"]
        try:
            conexao, provedor = _conexao(banco, provedores, cofre, pessoa)
        except Exception as erro:  # noqa: BLE001 - ex.: chave do cofre trocada
            registro.warning("autorização ilegível (%s)", type(erro).__name__)
            banco.marcar_agenda(pessoa, erro="Não foi possível ler a autorização guardada")
            raise ConsultaFalhou("Autorização ilegível") from None
        if conexao is None or provedor is None:
            raise ConsultaFalhou("Agenda não conectada")
        try:
            with _persistindo(banco, cofre, pessoa, conexao):
                resultado = getattr(provedor, metodo)(conexao, inicio, fim)
        except ReautorizacaoNecessaria:
            banco.marcar_agenda(pessoa, reconectar=True, erro="Autorização revogada")
            raise ConsultaFalhou("Autorização revogada") from None
        except ConsultaFalhou as erro:
            banco.marcar_agenda(pessoa, erro=str(erro) or "Falha ao consultar a agenda")
            raise
        except Exception as erro:  # noqa: BLE001 - resposta inesperada do provedor
            registro.warning("erro inesperado na consulta (%s)", type(erro).__name__)
            banco.marcar_agenda(pessoa, erro="Erro inesperado ao consultar a agenda")
            raise ConsultaFalhou("Erro inesperado") from None
        agenda = banco.agenda_do(pessoa)
        if agenda and agenda["ultimo_erro"]:
            banco.marcar_agenda(pessoa, erro="")
        return resultado
    return consultar
