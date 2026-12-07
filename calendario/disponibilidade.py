"""Horários livres oferecidos ao cliente no formulário de pedido."""
import datetime
import logging

from .regras import dentro_do_expediente

ANTECEDENCIA = datetime.timedelta(hours=1)


def horarios_livres(banco, ocupacoes_externas, agora, exigir_agenda=False, dias=5, horizonte=21):
    """[(data, [inícios])] dos próximos `dias` com pelo menos um vendedor livre.

    `ocupacoes_externas(usuario, inicio, fim) -> [(inicio, fim)]` lê a agenda conectada,
    uma vez por pessoa. Quem não puder ser consultado não conta como livre.
    """
    config = banco.config()
    duracao = datetime.timedelta(minutes=int(config["duracao_padrao"]))
    primeiro = datetime.datetime.combine(agora.date(), datetime.time())
    ultimo = primeiro + datetime.timedelta(days=horizonte)

    equipe = []  # (id, intervalos externos)
    for pessoa in banco.fila(exigir_agenda):
        externos = []
        if ocupacoes_externas:
            try:
                externos = ocupacoes_externas(pessoa, primeiro, ultimo)
            except Exception as erro:  # noqa: BLE001 - nunca presumir livre
                logging.getLogger("calendario").warning(
                    "disponibilidade: consulta falhou (%s)", type(erro).__name__)
                continue
        equipe.append((pessoa["id"], externos))
    if not equipe:
        return []

    def alguem_livre(inicio, fim):
        return any(
            not any(a < fim and b > inicio for a, b in externos)
            and not banco.ocupado_no_sistema(pessoa, inicio, fim)
            for pessoa, externos in equipe)

    abre = datetime.time.fromisoformat(config["expediente_inicio"])
    resultado = []
    for n in range(horizonte):
        dia = agora.date() + datetime.timedelta(days=n)
        inicio = datetime.datetime.combine(dia, abre)
        livres = []
        while inicio.date() == dia:
            fim = inicio + duracao
            if (inicio >= agora + ANTECEDENCIA and dentro_do_expediente(inicio, fim, config)
                    and alguem_livre(inicio, fim)):
                livres.append(inicio)
            inicio = fim
        if livres:
            resultado.append((dia, livres))
            if len(resultado) == dias:
                break
    return resultado
