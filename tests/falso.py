"""Provedor de agenda de mentira: grava as chamadas e deixa programar respostas."""
from calendario.agendas import Conexao, EventoNaoEncontrado, ReautorizacaoNecessaria
from calendario.rodizio import ConsultaFalhou


class ProvedorFalso:
    nome = "falso"

    def __init__(self):
        self.ocupados = set()        # e-mails das contas ocupadas
        self.falhas = set()          # e-mails cuja consulta falha
        self.reautorizar = set()     # e-mails com autorização revogada
        self.falhar_eventos = False  # criar/atualizar/apagar levantam ConsultaFalhou
        self.rotacionar = None       # novo refresh_token que o provedor "devolve" ao consultar
        self.intervalos = {}         # e-mail -> [(início, fim)] ocupados
        self.consultas_intervalo = []
        self.inexistentes = set()    # ids de evento que "sumiram" da agenda
        self.agendas_usadas = []     # (ação, evento, id da agenda usada)
        self.consultas, self.criados, self.atualizados, self.apagados = [], [], [], []
        self._numero = 0

    def url_autorizacao(self, estado):
        return f"https://falso.example/autorizar?state={estado}"

    def trocar_codigo(self, codigo):
        if codigo == "ruim":
            raise ConsultaFalhou("código recusado")
        return Conexao("falso", f"{codigo}@falso.example", "REFRESH-SECRETO", {})

    def ocupado(self, conexao, inicio, fim):
        self.consultas.append((conexao.email, inicio, fim))
        if self.rotacionar:
            conexao.refresh_token, conexao.renovada = self.rotacionar, True
        if conexao.email in self.reautorizar:
            raise ReautorizacaoNecessaria("revogada")
        if conexao.email in self.falhas:
            raise ConsultaFalhou("fora do ar")
        return conexao.email in self.ocupados

    def ocupacoes(self, conexao, inicio, fim):
        self.consultas_intervalo.append(conexao.email)
        if conexao.email in self.reautorizar:
            raise ReautorizacaoNecessaria("revogada")
        if conexao.email in self.falhas:
            raise ConsultaFalhou("fora do ar")
        if conexao.email in self.ocupados:
            return [(inicio, fim)]
        return self.intervalos.get(conexao.email, [])

    def _evento(self):
        if self.falhar_eventos:
            raise ConsultaFalhou("fora do ar")

    def criar_evento(self, conexao, evento):
        self._evento()
        self._numero += 1
        ident = f"ev{self._numero}"
        self.criados.append((conexao.email, ident, evento))
        self.agendas_usadas.append(("criar", ident, conexao.extras.get("calendario_id")))
        return ident

    def atualizar_evento(self, conexao, evento_id, evento):
        self._evento()
        if evento_id in self.inexistentes:
            raise EventoNaoEncontrado(evento_id)
        self.agendas_usadas.append(("atualizar", evento_id, conexao.extras.get("calendario_id")))
        self.atualizados.append((conexao.email, evento_id, evento))

    def apagar_evento(self, conexao, evento_id):
        self._evento()
        self.apagados.append((conexao.email, evento_id))
        self.agendas_usadas.append(("apagar", evento_id, conexao.extras.get("calendario_id")))
