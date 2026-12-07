"""HTML das telas. Todo texto vindo de fora passa por e()."""
import collections
import datetime
import html
import zoneinfo
from urllib.parse import urlencode

from .regras import STATUS, cor_do_texto, semanas_do_mes

MESES = ["Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho", "Julho",
         "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro"]
DIAS = ["Dom", "Seg", "Ter", "Qua", "Qui", "Sex", "Sáb"]

# O que cada tela logada precisa saber da requisição.
Contexto = collections.namedtuple("Contexto", "csrf usuario")


def e(valor):
    return html.escape("" if valor is None else str(valor), quote=True)


def hoje():
    try:
        fuso = zoneinfo.ZoneInfo("America/Sao_Paulo")
    except zoneinfo.ZoneInfoNotFoundError:
        fuso = None
    return datetime.datetime.now(fuso).date()


def data_br(valor):
    return datetime.date.fromisoformat(valor).strftime("%d/%m/%Y") if valor else "Sem data"


def cores(cor):
    return f'style="--cor:{e(cor)};--texto:{cor_do_texto(cor)}"'


def oculto(csrf):
    return f'<input type="hidden" name="csrf" value="{e(csrf)}">'


def alerta(erro):
    return f'<p class="erro" role="alert">{e(erro)}</p>' if erro else ""


def documento(titulo, corpo, ctx=None, atual=""):
    menu = ""
    if ctx:
        gestor = ctx.usuario["perfil"] == "gestor"
        paginas = [("/", "Calendário"), ("/bloqueios", "Bloqueios"), ("/agenda", "Minha agenda")]
        if gestor:
            paginas += [("/clientes", "Clientes"), ("/equipe", "Equipe"),
                        ("/configuracoes", "Configurações")]
        itens = "".join(
            f'<a href="{url}"{" aria-current=page" if url == atual else ""}>{nome}</a>'
            for url, nome in paginas)
        nova = ('<a class="botao" href="/atividades/nova">+ Nova atividade</a>'
                if gestor else "")
        menu = (f'<header><strong>Agenda da equipe</strong><nav>{itens}</nav>{nova}'
                f'<span class="suave">{e(ctx.usuario["nome"])}</span>'
                f'<a href="/senha">Minha senha</a>'
                f'<form method="post" action="/sair">{oculto(ctx.csrf)}'
                f'<button class="discreto">Sair</button></form></header>')
    return ('<!doctype html><html lang="pt-BR"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f'<title>{e(titulo)}</title><link rel="stylesheet" href="/estilo.css"></head>'
            f'<body>{menu}<main>{corpo}</main></body></html>')


def aviso(mensagem):
    return documento("Aviso", f'<section class="cartao estreito"><h1>{e(mensagem)}</h1></section>')


def entrar(erro=None):
    return documento("Entrar", f"""
<section class="cartao estreito"><h1>Agenda da equipe</h1>{alerta(erro)}
<form method="post" action="/entrar">
<label>E-mail<input type="email" name="email" required autofocus
 autocomplete="username" maxlength="120"></label>
<label>Senha<input type="password" name="senha" required
 autocomplete="current-password"></label>
<button>Entrar</button></form></section>""")


def senha(ctx, provisoria, erro=None):
    aviso_inicial = ('<p class="suave">Sua senha é provisória. Escolha uma nova para continuar.</p>'
                     if provisoria else "")
    return documento("Minha senha", f"""
<section class="cartao estreito"><h1>Minha senha</h1>{aviso_inicial}{alerta(erro)}
<form method="post" action="/senha">{oculto(ctx.csrf)}
<label>Senha atual<input type="password" name="atual" required
 autocomplete="current-password"></label>
<label>Nova senha (8 caracteres ou mais)<input type="password" name="nova" required
 minlength="8" autocomplete="new-password"></label>
<label>Repita a nova senha<input type="password" name="confirmacao" required
 minlength="8" autocomplete="new-password"></label>
<button>Salvar senha</button></form></section>""", ctx)


def opcoes(itens, escolhido, vazio=None):
    saida = [f'<option value="">{e(vazio)}</option>'] if vazio is not None else []
    for valor, nome in itens:
        marcado = " selected" if str(valor) == str(escolhido) else ""
        saida.append(f'<option value="{e(valor)}"{marcado}>{e(nome)}</option>')
    return "".join(saida)


def ficha(a, com_data=False):
    quem = a["colaborador"] or "Sem responsável"
    quando = f"{a['hora']} · " if a["hora"] else ""
    detalhe = f"{data_br(a['data'])} · {quando}{quem}" if com_data else f"{quando}{quem}"
    dica = f"{a['cliente']} · {STATUS[a['status']]}"
    motivo = (f'<small class="motivo">{e(a["motivo_espera"])}</small>'
              if com_data and a["motivo_espera"] else "")
    return (f'<a class="ficha {e(a["status"])}" {cores(a["cor"])} title="{e(dica)}" '
            f'href="/atividades/{a["id"]}"><b>{e(a["titulo"])}</b>'
            f'<small>{e(a["cliente"])} · {e(detalhe)}</small>{motivo}</a>')


def ler_mes(valor):
    try:
        ano, mes = (int(x) for x in (valor or "").split("-"))
        if 2000 <= ano <= 2100 and 1 <= mes <= 12:
            return ano, mes
    except ValueError:
        pass
    agora = hoje()
    return agora.year, agora.month


def calendario(banco, ctx, mes_pedido, cliente_id, colaborador_id):
    ano, mes = ler_mes(mes_pedido)
    semanas = semanas_do_mes(ano, mes)
    por_dia = {}
    for a in banco.atividades_entre(semanas[0][0].isoformat(), semanas[-1][-1].isoformat(),
                                    cliente_id, colaborador_id):
        por_dia.setdefault(a["data"], []).append(a)

    gestor = ctx.usuario["perfil"] == "gestor"
    filtros = {k: v for k, v in
               [("cliente", cliente_id), ("colaborador", colaborador_id if gestor else None)]
               if v is not None}

    def link(a, m):
        return "/?" + e(urlencode({"mes": f"{a:04d}-{m:02d}", **filtros}))

    anterior = (ano, mes - 1) if mes > 1 else (ano - 1, 12)
    proximo = (ano, mes + 1) if mes < 12 else (ano + 1, 1)
    agora = hoje()

    celulas = []
    for semana in semanas:
        for dia in semana:
            iso = dia.isoformat()
            itens = por_dia.get(iso, [])
            classes = ["dia"]
            if dia.month != mes:
                classes.append("fora")
            if dia == agora:
                classes.append("hoje")
            if not itens:
                classes.append("vazio")
            celulas.append(
                f'<div class="{" ".join(classes)}">'
                f'<a class="numero" href="/atividades/nova?data={iso}" '
                f'title="Nova atividade em {data_br(iso)}">{dia.day}'
                f'<span> {DIAS[(dia.weekday() + 1) % 7]}</span></a>'
                f'{"".join(ficha(a) for a in itens)}</div>')

    clientes = banco.clientes()
    legenda = "".join(f'<li><i {cores(c["cor"])}></i>{e(c["nome"])}</li>' for c in clientes)
    painel = filtro_equipe = problemas = ""
    if gestor:
        itens_problema = "".join(
            f'<li><b>{e(a["nome"])}</b>: '
            f'{"precisa reconectar a agenda" if a["reconectar"] else "falha ao consultar a agenda"}'
            f'{" (" + e(a["ultimo_erro"]) + ")" if a["ultimo_erro"] else ""}</li>'
            for a in banco.agendas_com_problema())
        if itens_problema:
            problemas = ('<section class="cartao"><h2>Atenção: agendas com problema</h2>'
                         '<p class="suave">Essas pessoas podem estar sendo puladas no rodízio.</p>'
                         f'<ul class="pessoas">{itens_problema}</ul></section>')
        fila = banco.aguardando()
        espera = ("".join(ficha(a, com_data=True) for a in fila)
                  or '<p class="suave">Nada aguardando.</p>')
        painel = (f'<section class="espera cartao"><h2>Aguardando direcionamento '
                  f'({len(fila)})</h2><div class="fichas">{espera}</div></section>')
        filtro_equipe = (
            '<select name="colaborador" aria-label="Colaborador">'
            + opcoes([(c["id"], c["nome"]) for c in banco.colaboradores()],
                     colaborador_id, "Toda a equipe") + '</select>')

    corpo = f"""
<div class="barra">
<div class="mes"><a href="{link(*anterior)}" aria-label="Mês anterior">‹</a>
<h1>{MESES[mes - 1]} {ano}</h1>
<a href="{link(*proximo)}" aria-label="Próximo mês">›</a>
<a class="atalho" href="{link(agora.year, agora.month)}">Hoje</a></div>
<form class="filtros" method="get" action="/">
<input type="hidden" name="mes" value="{ano:04d}-{mes:02d}">
<select name="cliente" aria-label="Cliente">{opcoes(
    [(c["id"], c["nome"]) for c in clientes], cliente_id, "Todos os clientes")}</select>
{filtro_equipe}
<button>Filtrar</button></form></div>
<ul class="legenda">{legenda}</ul>
{problemas}{painel}
<div class="semana">{"".join(f"<span>{d}</span>" for d in DIAS)}</div>
<div class="grade">{"".join(celulas)}</div>"""
    return documento(f"{MESES[mes - 1]} {ano}", corpo, ctx, "/")


def atividade(banco, ctx, valores, atual, erro, pedir_confirmacao=False, evento=None):
    def v(nome):
        return valores.get(nome) if valores.get(nome) is not None else ""

    pessoas = [(c["id"], c["nome"]) for c in banco.colaboradores()]
    if atual and atual["colaborador_id"] not in [None, *(i for i, _ in pessoas)]:
        pessoas.append((atual["colaborador_id"], f"{atual['colaborador']} (saiu da equipe)"))
    clientes = [(c["id"], c["nome"]) for c in banco.clientes()]
    escolhido = v("cliente_id") or (clientes[0][0] if len(clientes) == 1 else "")
    destino = f"/atividades/{atual['id']}" if atual else "/atividades/nova"
    situacao = excluir = ""
    if atual:
        situacao = (f'<label>Situação<select name="status">'
                    f'{opcoes(STATUS.items(), v("status"))}</select></label>')
        excluir = f"""
<details class="excluir"><summary>Excluir atividade</summary>
<form method="post" action="{destino}/excluir">{oculto(ctx.csrf)}
<p>A exclusão não pode ser desfeita.</p><button class="perigo">Excluir de vez</button>
</form></details>"""
    confirmar = ('<label class="confirmar"><input type="checkbox" name="confirmar" value="1"> '
                 'Salvar mesmo assim</label>' if pedir_confirmacao else "")
    distribuir = ""
    if atual and atual["colaborador_id"] is None and atual["status"] != "concluida":
        distribuir = (f'<form method="post" action="{destino}/distribuir">{oculto(ctx.csrf)}'
                      f'<p class="suave">{e(atual["motivo_espera"]) or "Sem responsável."}</p>'
                      '<button class="discreto">Distribuir de novo</button></form>')
    agenda_aviso = ""
    if atual and evento and evento["estado"] == "pendente":
        agenda_aviso = (
            f'<form method="post" action="{destino}/agenda">{oculto(ctx.csrf)}'
            f'<p class="erro">Atividade não enviada à agenda de {e(atual["colaborador"])}'
            f' ({e(evento["erro"]) or "falha ao enviar"}).</p>'
            '<button class="discreto">Tentar de novo</button></form>')
    titulo = "Atividade" if atual else "Nova atividade"
    corpo = f"""
<section class="cartao estreito"><h1>{titulo}</h1>{alerta(erro)}{agenda_aviso}
<form method="post" action="{destino}">{oculto(ctx.csrf)}
<label>Cliente<select name="cliente_id" required>{opcoes(
    clientes, escolhido, "Escolha o cliente")}</select></label>
<label>Título<input name="titulo" value="{e(v("titulo"))}" maxlength="200" required></label>
<label>Descrição<textarea name="descricao" rows="5" maxlength="4000">{e(v("descricao"))}</textarea></label>
<div class="dupla">
<label>Responsável<select name="colaborador_id">{opcoes(
    pessoas, v("colaborador_id"), "Sem responsável")}</select></label>
<label>Data<input type="date" name="data" value="{e(v("data"))}"></label></div>
<div class="dupla">
<label>Horário<input type="time" name="hora" step="900" value="{e(v("hora"))}"></label>
<label>Duração (minutos)<input type="number" name="duracao_min" min="15" max="480" step="15" value="{e(v("duracao_min"))}"></label></div>
{situacao}
<div class="dupla">
<label>Solicitante<input name="solicitante" value="{e(v("solicitante"))}" maxlength="120"></label>
<label>Contato<input name="contato" value="{e(v("contato"))}" maxlength="120"></label></div>
{confirmar}<div class="acoes"><button>Salvar</button><a href="/">Voltar</a></div></form>{distribuir}{excluir}</section>"""
    return documento(titulo, corpo, ctx)


def clientes(banco, ctx, base, erro):
    cartoes = []
    for c in banco.clientes():
        url = f"{base}/pedido/{c['token']}"
        cartoes.append(f"""
<section class="cartao cliente" {cores(c["cor"])}>
<form class="linha" method="post" action="/clientes/{c["id"]}">{oculto(ctx.csrf)}
<input name="nome" value="{e(c["nome"])}" maxlength="80" required aria-label="Nome">
<input type="color" name="cor" value="{e(c["cor"].lower())}" aria-label="Cor">
<button>Salvar</button></form>
<label>Link de pedido deste cliente<input readonly value="{e(url)}"></label>
<p><a href="{e(url)}">Abrir formulário</a></p></section>""")
    corpo = f"""
<h1>Clientes</h1>{alerta(erro)}
<section class="cartao"><h2>Novo cliente</h2>
<form class="linha" method="post" action="/clientes">{oculto(ctx.csrf)}
<input name="nome" placeholder="Nome do cliente" maxlength="80" required aria-label="Nome">
<input type="color" name="cor" value="#2563eb" aria-label="Cor">
<button>Cadastrar</button></form></section>{"".join(cartoes)}"""
    return documento("Clientes", corpo, ctx, "/clientes")


def equipe(banco, ctx, erro, nova_senha=None):
    aviso_senha = ""
    if nova_senha:
        nome, email, provisoria = nova_senha
        aviso_senha = (
            f'<section class="cartao"><h2>Senha provisória de {e(nome)}</h2>'
            f'<p>Entregue a <b>{e(email)}</b>: <code class="provisoria">{e(provisoria)}</code></p>'
            '<p class="suave">Ela aparece só agora e precisa ser trocada no primeiro acesso.</p>'
            '</section>')
    linhas = []
    for c in banco.colaboradores():
        acesso = e(c["email"]) if c["email"] else "sem acesso"
        conexao = banco.agenda_do(c["id"])
        if conexao is None:
            agenda_txt = "sem agenda"
        elif conexao["reconectar"]:
            agenda_txt = "precisa reconectar a agenda"
        elif conexao["ultimo_erro"]:
            agenda_txt = f'agenda com falha: {e(conexao["ultimo_erro"])}'
        else:
            agenda_txt = "agenda conectada"
        marcado = " checked" if c["participa_rodizio"] else ""
        opcoes_perfil = opcoes([("vendedor", "Vendedor"), ("gestor", "Gestor")], c["perfil"])
        proprio = c["id"] == ctx.usuario["id"]
        senha_botao = (f'<form method="post" action="/equipe/{c["id"]}/senha">{oculto(ctx.csrf)}'
                       '<button class="discreto">Redefinir senha</button></form>'
                       if c["email"] else "")
        remover = "" if proprio else f"""
<details><summary>Remover</summary>
<form method="post" action="/equipe/{c["id"]}/remover">{oculto(ctx.csrf)}
<p>As atividades abertas voltam para a fila. As concluídas ficam no histórico.</p>
<button class="perigo">Confirmar remoção</button></form></details>"""
        linhas.append(f"""
<li><span><b>{e(c["nome"])}</b><br><small class="suave">{acesso} · {e(c["perfil"])}
 · {"no rodízio" if c["participa_rodizio"] else "fora do rodízio"} · {agenda_txt}</small></span>
<a href="/?colaborador={c["id"]}">Ver agenda</a>
<details><summary>Acesso</summary>
<form method="post" action="/equipe/{c["id"]}">{oculto(ctx.csrf)}
<label>E-mail<input type="email" name="email" value="{e(c["email"])}" maxlength="120" required></label>
<label>Perfil<select name="perfil">{opcoes_perfil}</select></label>
<label><input type="checkbox" name="participa" value="1"{marcado}> Participa do rodízio</label>
<button>Salvar acesso</button></form></details>{senha_botao}{remover}</li>""")
    inativos = [c for c in banco.colaboradores(so_ativos=False) if not c["ativo"]]
    removidos = ""
    if inativos:
        itens = "".join(
            f'<li><span><b>{e(c["nome"])}</b><br><small class="suave">'
            f'{e(c["email"]) if c["email"] else "sem acesso"}</small></span>'
            f'<form method="post" action="/equipe/{c["id"]}/reativar">{oculto(ctx.csrf)}'
            '<button class="discreto">Reativar</button></form></li>' for c in inativos)
        removidos = ('<section class="cartao"><h2>Removidos</h2>'
                     f'<ul class="pessoas">{itens}</ul></section>')
    corpo = f"""
<h1>Equipe</h1>{alerta(erro)}{aviso_senha}
<section class="cartao"><h2>Novo usuário</h2>
<form method="post" action="/equipe">{oculto(ctx.csrf)}
<div class="dupla">
<label>Nome<input name="nome" maxlength="80" required></label>
<label>E-mail<input type="email" name="email" maxlength="120" required></label></div>
<div class="dupla">
<label>Perfil<select name="perfil">{opcoes([("vendedor", "Vendedor"), ("gestor", "Gestor")], "vendedor")}</select></label>
<label><input type="checkbox" name="participa" value="1" checked> Participa do rodízio</label></div>
<button>Criar e gerar senha provisória</button></form></section>
<section class="cartao"><ul class="pessoas">{"".join(linhas) or '<li class="suave">Ninguém cadastrado ainda.</li>'}</ul></section>{removidos}"""
    return documento("Equipe", corpo, ctx, "/equipe")


def agenda(ctx, conectada, provedores, erro=None):
    rotulos = {"google": "Google", "microsoft": "Microsoft 365"}
    if conectada:
        alerta_reconectar = ('<p class="erro">A autorização expirou ou foi revogada. '
                             'Conecte de novo para voltar a receber atividades.</p>'
                             if conectada["reconectar"] else "")
        estado = (f'<p>Conectada: <b>{e(rotulos.get(conectada["provedor"], conectada["provedor"]))}'
                  f'</b> · {e(conectada["email_conta"])}</p>{alerta_reconectar}'
                  f'<form method="post" action="/agenda/desconectar">{oculto(ctx.csrf)}'
                  '<button class="discreto">Desconectar</button></form>')
    else:
        estado = ('<p class="suave">Nenhuma agenda conectada. Sem ela você não entra no '
                  'rodízio nem recebe os avisos.</p>')
    botoes = "".join(
        f'<a class="botao" href="/agenda/conectar/{e(nome)}">'
        f'{"Reconectar" if conectada else "Conectar"} {e(rotulos.get(nome, nome))}</a> '
        for nome in provedores) or '<p class="suave">Nenhuma integração está configurada.</p>'
    corpo = f"""
<section class="cartao estreito"><h1>Minha agenda</h1>{alerta(erro)}{estado}
<p>As atividades direcionadas a você aparecem na sua agenda, com lembrete. O sistema lê
somente os horários ocupados, para não marcar nada em cima de outro compromisso.</p>
<div class="acoes">{botoes}</div></section>"""
    return documento("Minha agenda", corpo, ctx, "/agenda")


def bloqueios(ctx, banco, pessoa_id, erro=None):
    gestor = ctx.usuario["perfil"] == "gestor"
    escolha = seletor = ""
    if gestor:
        pessoas = [(c["id"], c["nome"]) for c in banco.colaboradores()]
        seletor = (f'<label>Pessoa<select name="colaborador_id">'
                   f'{opcoes(pessoas, pessoa_id)}</select></label>')
        escolha = (f'<form class="filtros" method="get" action="/bloqueios">'
                   f'<select name="colaborador" aria-label="Pessoa">{opcoes(pessoas, pessoa_id)}'
                   f'</select><button>Ver</button></form>')
    itens = []
    for b in banco.bloqueios_do(pessoa_id):
        if b["fim"][:10] < hoje().isoformat():
            continue
        itens.append(
            f'<li><span>{e(b["inicio"][8:10])}/{e(b["inicio"][5:7])} {e(b["inicio"][11:])}'
            f' até {e(b["fim"][8:10])}/{e(b["fim"][5:7])} {e(b["fim"][11:])}'
            f' · {e(b["motivo"]) or "sem motivo"}</span>'
            f'<form method="post" action="/bloqueios/{b["id"]}/excluir">{oculto(ctx.csrf)}'
            f'<button class="discreto">Excluir</button></form></li>')
    corpo = f"""
<h1>Bloqueios de horário</h1>{alerta(erro)}{escolha}
<section class="cartao"><p class="suave">Horários em que a pessoa não pode receber atividades (consulta médica, férias, reunião fora do sistema).</p>
<form method="post" action="/bloqueios">{oculto(ctx.csrf)}{seletor}
<div class="dupla">
<label>Início: dia<input type="date" name="data_inicio" required></label>
<label>Início: horário<input type="time" name="hora_inicio" step="900" required></label></div>
<div class="dupla">
<label>Fim: dia<input type="date" name="data_fim" required></label>
<label>Fim: horário<input type="time" name="hora_fim" step="900" required></label></div>
<label>Motivo (opcional)<input name="motivo" maxlength="120"></label>
<button>Bloquear horário</button></form></section>
<section class="cartao"><h2>Próximos bloqueios</h2>
<ul class="pessoas">{"".join(itens) or '<li class="suave">Nenhum bloqueio.</li>'}</ul></section>"""
    return documento("Bloqueios", corpo, ctx, "/bloqueios")


DIAS_ISO = [("1", "Seg"), ("2", "Ter"), ("3", "Qua"), ("4", "Qui"), ("5", "Sex"),
            ("6", "Sáb"), ("7", "Dom")]


def configuracoes(ctx, config, erro=None):
    ativos = config["dias_uteis"].split(",")
    dias = "".join(
        f'<label class="dia-util"><input type="checkbox" name="dia" value="{n}"'
        f'{" checked" if n in ativos else ""}> {nome}</label>' for n, nome in DIAS_ISO)
    corpo = f"""
<section class="cartao estreito"><h1>Configurações</h1>{alerta(erro)}
<form method="post" action="/configuracoes">{oculto(ctx.csrf)}
<h2>Expediente</h2>
<div class="dupla">
<label>Início<input type="time" name="expediente_inicio" step="900" value="{e(config["expediente_inicio"])}" required></label>
<label>Fim<input type="time" name="expediente_fim" step="900" value="{e(config["expediente_fim"])}" required></label></div>
<p><b>Dias úteis</b></p><div class="linha">{dias}</div>
<label>Duração padrão de uma atividade (minutos)<input type="number" name="duracao_padrao" min="15" max="480" step="15" value="{e(config["duracao_padrao"])}" required></label>
<p class="suave">Pedidos fora do expediente não entram no rodízio: ficam com o gestor. Feriados não são considerados.</p>
<button>Salvar</button></form></section>"""
    return documento("Configurações", corpo, ctx, "/configuracoes")


def minha_atividade(ctx, a, erro=None):
    def linha(rotulo, valor):
        return f'<p><b>{rotulo}</b><br>{e(valor) or "—"}</p>'

    corpo = f"""
<section class="cartao estreito" {cores(a["cor"])}><p class="selo">{e(a["cliente"])}</p>
<h1>{e(a["titulo"])}</h1>{alerta(erro)}
{linha("Data", data_br(a["data"]))}{linha("Detalhes", a["descricao"])}
{linha("Solicitante", a["solicitante"])}{linha("Contato", a["contato"])}
<form method="post" action="/atividades/{a["id"]}/situacao">{oculto(ctx.csrf)}
<label>Situação<select name="status">{opcoes(STATUS.items(), a["status"])}</select></label>
<div class="acoes"><button>Salvar situação</button><a href="/">Voltar</a></div></form></section>"""
    return documento(a["titulo"], corpo, ctx)


SEMANA = ["segunda", "terça", "quarta", "quinta", "sexta", "sábado", "domingo"]


def dia_curto(dia):
    return f"{SEMANA[dia.weekday()]}, {dia.strftime('%d/%m')}"


def _escolha_de_horario(livres, escolhido, dia_escolhido):
    """Primeiro o dia, depois as horas dele. Só CSS: o dia marcado mostra o seu quadro.

    Cada dia tem o próprio grupo de horas, para nunca enviar uma hora de um dia escondido.
    """
    datas = [dia.isoformat() for dia, _ in livres]
    ativo = dia_escolhido if dia_escolhido in datas else (escolhido or "")[:10]
    if ativo not in datas:
        ativo = datas[0]
    proximo = livres[0][1][0]
    dias, quadros = [], []
    for n, (dia, horas) in enumerate(livres):
        iso = dia.isoformat()
        dias.append(
            f'<input type="radio" class="dia-radio" name="dia" id="dia{n}" value="{iso}"'
            f'{" checked" if iso == ativo else ""}>'
            f'<label class="dia-opcao" for="dia{n}">{SEMANA[dia.weekday()][:3].capitalize()}'
            f'<b>{dia.strftime("%d/%m")}</b></label>')
        fichas = "".join(
            f'<label class="horario"><input type="radio" name="h_{iso}" '
            f'value="{h.strftime("%H:%M")}"'
            f'{" checked" if h.strftime("%Y-%m-%dT%H:%M") == escolhido else ""}>'
            f'<span>{h.strftime("%H:%M")}</span></label>' for h in horas)
        quadros.append(f'<fieldset class="horas horas{n}"><legend>Horários livres de '
                       f'{dia_curto(dia)}</legend><div class="horarios">{fichas}</div></fieldset>')
    return (f'<p class="proximo">Próximo horário livre: <b>{dia_curto(proximo)} às '
            f'{proximo.strftime("%H:%M")}</b></p><p class="passo">1. Escolha o dia</p>'
            f'<div class="agenda">{"".join(dias)}<p class="passo">2. Escolha a hora</p>'
            f'{"".join(quadros)}</div>')


def pedido(cliente, valores, erro=None, livres=None):
    def v(nome):
        return e(valores.get(nome, ""))

    if livres:
        quando = _escolha_de_horario(livres, valores.get("horario"), valores.get("dia"))
        titulo, botao = "Agende um horário", "Agendar"
    else:
        quando = f"""
<p class="suave">Não há horários disponíveis para escolher agora. Diga sua preferência e entraremos em contato.</p>
<div class="dupla">
<label>Dia desejado<input type="date" name="data" value="{v("data")}" required></label>
<label>Horário desejado<input type="time" name="hora" step="900" value="{v("hora")}" required></label></div>"""
        titulo, botao = "Enviar pedido", "Enviar pedido"
    corpo = f"""
<section class="cartao estreito publico" {cores(cliente["cor"])}>
<p class="selo">{e(cliente["nome"])}</p><h1>{titulo}</h1>{alerta(erro)}
<form method="post" action="/pedido/{e(cliente["token"])}">
{quando}
<label>Seu nome<input name="solicitante" value="{v("solicitante")}" maxlength="120" required autocomplete="name"></label>
<label>Telefone ou e-mail<input name="contato" value="{v("contato")}" maxlength="120"></label>
<label>Assunto<input name="titulo" value="{v("titulo")}" maxlength="200" required></label>
<details><summary>Adicionar detalhes (opcional)</summary>
<label>Detalhes<textarea name="descricao" rows="4" maxlength="4000">{v("descricao")}</textarea></label></details>
<div class="armadilha" aria-hidden="true"><label>Não preencha
<input name="site" tabindex="-1" autocomplete="off"></label></div>
<button class="largo">{botao}</button></form></section>"""
    return documento(f"Pedido · {cliente['nome']}", corpo)


def pedido_enviado(cliente, quando=""):
    titulo, mensagem = "Pedido enviado", "Recebemos sua solicitação."
    try:
        momento = datetime.datetime.strptime(quando, "%Y-%m-%dT%H:%M")
        titulo = "Horário reservado"
        mensagem = (f"{dia_curto(momento.date()).capitalize()} às "
                    f"{momento.strftime('%H:%M')}.")
    except ValueError:
        if quando == "confirmar":
            mensagem = "Recebemos sua solicitação. Vamos confirmar o horário com você."
    corpo = f"""
<section class="cartao estreito publico" {cores(cliente["cor"])}>
<p class="selo">{e(cliente["nome"])}</p><h1>{titulo}</h1>
<p>{e(mensagem)}</p>
<p><a href="/pedido/{e(cliente["token"])}">Fazer outro pedido</a></p></section>"""
    return documento(titulo, corpo)
