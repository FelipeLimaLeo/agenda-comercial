# Agenda comercial: plano de construção

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Objetivo:** acesso individual, formulário com horário, rodízio entre vendedores livres e eventos nas agendas Google e Microsoft 365 de cada vendedor.

**Arquitetura:** o código atual (WSGI, SQLite, páginas no servidor) ganha migrações versionadas, contas por usuário, um módulo de rodízio puro e uma camada de provedores de agenda com interface única (`Provedor`). Os testes usam um provedor falso; Google e Microsoft só são chamados por transporte HTTP injetável.

**Stack:** Python 3.13 (biblioteca padrão), SQLite, `cryptography` (única dependência externa, só para cifrar autorizações), `unittest`.

**Desenho:** `docs/2026-12-01-agenda-comercial-design.md`. Ler antes de começar; as seções citadas abaixo são as dele.

**Sem git:** a pasta não é repositório, então não há passos de commit. O fim de cada tarefa é `python3 -W error::ResourceWarning -m unittest` verde.

## Restrições globais

- Só biblioteca padrão, mais `cryptography`. Páginas geradas no servidor, sem JavaScript.
- Textos da interface em português do Brasil. Fuso `America/Sao_Paulo`.
- Horários em intervalos de 15 minutos. Duração padrão 60 min. Lembrete 30 min antes.
- Expediente: segunda a sexta, 9h às 18h, configurável; sem feriados.
- Perfis: `gestor` e `vendedor`. Senhas com `hashlib.scrypt`.
- Autorizações das agendas cifradas, com chave fora do banco. Chaves dos aplicativos Google e Microsoft ficam em `dados/integracoes.json`, nunca no código nem em log.
- Nunca presumir "livre" quando a consulta falha. Nunca mostrar, gravar ou registrar conteúdo de compromissos pessoais.
- Google: `calendar.freebusy` e `calendar.app.created` (se o lembrete não disparar na conta real, trocar por `calendar.events.owned`). Microsoft: `Calendars.ReadWrite`, aplicativo de um só locatário.
- Contas pessoais Microsoft não são atendidas. Contas Gmail pessoais não são atendidas.
- Produção exige HTTPS e **um único processo** (a trava do rodízio é em memória).

## Foco da revisão

Entradas que o desenho implica mas que as tarefas poderiam deixar passar, mais prováveis primeiro. Cada uma tem seu teste na tarefa indicada.

1. Dois pedidos simultâneos para o mesmo horário nunca vão ao mesmo vendedor (Tarefa 7).
2. Pedido às 17h30 com 60 min ultrapassa o expediente e vai para o gestor (Tarefa 7).
3. Usuário desativado com sessão aberta é barrado na requisição seguinte (Tarefa 4).
4. Autorização revogada ou expirada: o vendedor é pulado, marcado "reconectar", e nunca tratado como livre (Tarefa 10).
5. Vendedor abrindo por endereço a atividade de outro recebe 404, e rotas do gestor dão 403 (Tarefa 4).

---

### Tarefa 1: Migrações versionadas

**Arquivos:**
- Criar: `calendario/migracoes.py`, `tests/test_migracoes.py`
- Modificar: `calendario/banco.py` (o `ESQUEMA` atual vira a migração 1; `Banco.__init__` chama `migrar`)

**Interfaces:**
- Produz: `migrar(caminho: str) -> int` aplica as migrações pendentes na ordem, usando `PRAGMA user_version`, e devolve a versão final. Lista `MIGRACOES: list[Callable[[sqlite3.Connection], None]]` à qual as tarefas seguintes acrescentam.
- Antes de aplicar qualquer migração a um arquivo já existente e com tabelas, copia para `<caminho>.bak-v<versão anterior>`.

- [ ] **Passo 1: teste que falha** em `tests/test_migracoes.py`:

```python
def test_banco_antigo_sem_versao_e_preservado_e_ganha_copia(self):
    criar_banco_antigo(self.caminho)          # esquema atual, user_version 0, 1 atividade
    Banco(self.caminho)
    self.assertEqual(Banco(self.caminho).atividade(1)["titulo"], "Antiga")
    self.assertTrue(os.path.exists(self.caminho + ".bak-v0"))
def test_banco_novo_nao_gera_copia(self): ...   # sem arquivo .bak-*
def test_rodar_duas_vezes_nao_repete_nem_copia_de_novo(self): ...
```

- [ ] **Passo 2:** rodar `python3 -m unittest tests.test_migracoes -v`; esperado: falha por `calendario.migracoes` inexistente.
- [ ] **Passo 3:** implementar `migrar` em `calendario/migracoes.py`; a migração 1 é `CREATE TABLE IF NOT EXISTS` do esquema atual (idempotente para bancos antigos). `Banco.__init__` passa a chamar `migrar(caminho)`.
- [ ] **Passo 4:** suíte completa verde (os 48 testes existentes devem continuar passando).

---

### Tarefa 2: Contas, senhas e primeiro gestor

**Arquivos:**
- Criar: `calendario/contas.py`, `criar_gestor.py`, `tests/test_contas.py`
- Modificar: `calendario/banco.py` (migração 2), `calendario/inicio.py`, `iniciar.py`, `README.md`, `tests/test_inicio.py`

**Interfaces:**
- Produz (`contas.py`): `hash_senha(senha: str) -> str` (`scrypt$n$r$p$sal_hex$hash_hex`), `conferir_senha(senha: str, guardado: str) -> bool` (tempo constante), `senha_provisoria() -> str` (12 caracteres aleatórios).
- Migração 2: em `colaboradores` acrescenta `email TEXT`, `senha_hash TEXT`, `perfil TEXT NOT NULL DEFAULT 'vendedor'`, `participa_rodizio INTEGER NOT NULL DEFAULT 1`, `posicao_fila INTEGER`, `senha_provisoria INTEGER NOT NULL DEFAULT 0`; índice único em `lower(email)` onde não nulo. Colaboradores existentes recebem `posicao_fila` pela ordem do `id`.
- Produz (`Banco`): `criar_usuario(nome: str, email: str, perfil: str, senha: str, provisoria: bool = False, participa_rodizio: bool = True) -> int` (e-mail em minúsculas e único, senha com 8+ caracteres, perfil em `{"gestor","vendedor"}`, `posicao_fila = máximo + 1`); `usuario(ident: int) -> dict | None`; `autenticar(email: str, senha: str) -> dict | None` (só ativos, com senha); `trocar_senha(ident: int, nova: str) -> None` (zera `senha_provisoria`); `definir_acesso(ident: int, email: str, perfil: str, participa_rodizio: bool) -> None`. `criar_colaborador(nome)` continua criando vendedor sem acesso.

- [ ] **Passo 1: testes que falham** em `tests/test_contas.py`:

```python
def test_senha_nao_fica_em_texto_e_confere(self):
    uid = self.banco.criar_usuario("Ana", "Ana@X.com", "vendedor", "senha-longa-1")
    self.assertNotIn("senha-longa-1", str(self.banco.usuario(uid)))
    self.assertEqual(self.banco.autenticar("ana@x.com", "senha-longa-1")["id"], uid)
    self.assertIsNone(self.banco.autenticar("ana@x.com", "errada"))
def test_recusa_email_repetido_senha_curta_e_perfil_invalido(self): ...
def test_desativado_nao_autentica(self): ...
def test_novo_usuario_vai_para_o_fim_da_fila(self): ...      # posicao_fila crescente
def test_migracao_mantem_colaboradores_como_vendedores_sem_acesso(self): ...
```

  Em `tests/test_inicio.py`: `montar({"CALENDARIO_DADOS": pasta})` não cria mais `senha.txt` e não aceita `CALENDARIO_SENHA`.
- [ ] **Passo 2:** rodar `python3 -m unittest tests.test_contas -v`; esperado: falha (módulo e métodos ausentes).
- [ ] **Passo 3:** implementar `contas.py`, a migração 2 e os métodos de `Banco`. `criar_gestor.py` pede nome, e-mail e senha (`getpass`, duas vezes) e chama `criar_usuario(..., perfil="gestor")`. `inicio.montar` deixa de ler ou gerar senha; guarda só o segredo da sessão. `iniciar.py` imprime "Crie o primeiro gestor com: python3 criar_gestor.py" quando não há gestor. Atualizar o README.
- [ ] **Passo 4:** suíte completa. A tarefa 3 reescreve os testes web que dependiam da senha única; até lá, deixar `tests/test_web.py` e `tests/test_inicio.py` coerentes com a nova assinatura de `criar_app` apenas se necessário para compilar.

---

### Tarefa 3: Login individual e troca de senha

**Arquivos:**
- Modificar: `calendario/web.py`, `calendario/paginas.py`, `calendario/inicio.py`, `tests/test_web.py`, `tests/test_inicio.py`

**Interfaces:**
- Consome: `Banco.autenticar`, `Banco.usuario`, `Banco.trocar_senha`.
- Produz: `criar_app(banco: Banco, segredo: bytes, relogio=None, lancar=None, provedores=None, cofre=None) -> Aplicacao` (os três últimos entram nas tarefas 8 a 10; aqui são aceitos e ignorados). Cookie `sessao` = `"{validade}.{id_usuario}.{nonce}.{assinatura}"`, assinatura HMAC com chave derivada só de `segredo`. `Aplicacao.usuario_da_sessao(p) -> dict | None` (recarrega o usuário e exige `ativo`). Cada rota protegida recebe `p.usuario`.
- Rotas: `GET/POST /entrar` (e-mail e senha), `POST /sair`, `GET/POST /senha` (troca). Com `senha_provisoria=1`, toda rota protegida exceto `/senha` e `/sair` redireciona para `/senha`.
- Limite de tentativas: 10 em 10 minutos por IP **e** por e-mail; mensagem genérica "E-mail ou senha incorretos.".

- [ ] **Passo 1: testes que falham** (reescrever o auxiliar `Navegador.entrar(email, senha)` e o `BaseWeb`, que cria um gestor de teste com e-mail e senha constantes):

```python
def test_login_com_email_e_senha_do_usuario(self): ...        # 303 para "/"
def test_mensagem_igual_para_email_inexistente_e_senha_errada(self): ...  # 401, mesmo texto
def test_bloqueia_apos_10_erros_por_email_mesmo_trocando_de_ip(self): ...  # 429
def test_senha_provisoria_obriga_trocar_antes_de_qualquer_tela(self):
    r = self.nav.pedir("/")
    self.assertEqual(r["destino"], "/senha")
def test_trocar_senha_exige_atual_e_8_caracteres(self): ...
def test_cookie_de_um_usuario_nao_vale_para_outro_id(self): ...  # adulterar o id invalida a assinatura
```

- [ ] **Passo 2:** rodar `python3 -m unittest tests.test_web -v`; esperado: falhas nos testes novos.
- [ ] **Passo 3:** implementar sessão, login e troca de senha. O token de CSRF continua derivado do `nonce`. Manter cabeçalhos de segurança, cookie `HttpOnly; SameSite=Lax` e `Secure` em HTTPS.
- [ ] **Passo 4:** suíte completa verde; remover do README as menções à senha única.

---

### Tarefa 4: Perfis, equipe e visibilidade

**Arquivos:**
- Modificar: `calendario/web.py`, `calendario/paginas.py`, `calendario/banco.py`, `tests/test_web.py`
- Criar: `tests/test_perfis.py`

**Interfaces:**
- Consome: `p.usuario` da tarefa 3.
- Produz: a tabela de rotas ganha o campo `perfil: None | "gestor" | "qualquer"`; vendedor em rota de gestor recebe 403. `POST /atividades/<id>/situacao` (dono ou gestor) altera só a situação. `Banco.atividades_entre(...)` e `Banco.aguardando()` ganham o filtro de dono já existente (`colaborador_id`); a camada web força `colaborador_id = p.usuario["id"]` para vendedor e ignora o parâmetro da URL.
- Equipe (só gestor): lista com e-mail, perfil, participa do rodízio e estado da agenda; criar usuário (gera senha provisória exibida **uma vez** na resposta); redefinir senha; alterar acesso; desativar (chama `remover_colaborador`, que já devolve as abertas à fila; a redistribuição é da tarefa 8).

- [ ] **Passo 1: testes que falham** em `tests/test_perfis.py`:

```python
def test_vendedor_nao_abre_clientes_equipe_nem_criar_atividade(self):  # 403
def test_vendedor_ve_so_as_suas_no_calendario_mesmo_pedindo_outro_filtro(self): ...
def test_vendedor_abrindo_atividade_de_outro_recebe_404(self): ...
def test_vendedor_muda_situacao_da_propria_e_nao_da_alheia(self): ...
def test_usuario_desativado_com_sessao_aberta_e_barrado_na_proxima_requisicao(self):
    cookie = self.nav_vendedor.cookies.copy(); self.banco.remover_colaborador(self.vend)
    self.assertEqual(self.nav_vendedor.pedir("/")["destino"], "/entrar")
def test_senha_provisoria_aparece_uma_vez(self): ...
def test_painel_aguardando_so_para_gestor(self): ...
```

- [ ] **Passo 2:** rodar `python3 -m unittest tests.test_perfis -v`; esperado: falha.
- [ ] **Passo 3:** implementar permissões e telas. Conferir o perfil **no servidor** em cada rota, e não apenas esconder links.
- [ ] **Passo 4:** suíte completa verde.

---

### Tarefa 5: Horário, expediente e configurações

**Arquivos:**
- Modificar: `calendario/regras.py`, `calendario/banco.py` (migração 3), `calendario/paginas.py`, `calendario/web.py`, `tests/test_banco.py`, `tests/test_web.py`
- Criar: `tests/test_horario.py`

**Interfaces:**
- Migração 3: `atividades` ganha `hora TEXT` (nulo = dia inteiro), `duracao_min INTEGER NOT NULL DEFAULT 60`, `motivo_espera TEXT NOT NULL DEFAULT ''`; nova tabela `config(chave TEXT PRIMARY KEY, valor TEXT NOT NULL)`.
- Produz (`regras.py`): `FUSO = ZoneInfo("America/Sao_Paulo")`; `validar_hora(valor: str) -> str | None` (aceita `HH:MM` com minutos 00/15/30/45); `intervalo(data: str, hora: str | None, duracao_min: int) -> tuple[datetime, datetime] | None` (ingênuos, horário local); `dentro_do_expediente(inicio: datetime, fim: datetime, config: dict) -> bool` (mesmo dia, dia útil, `inicio >= abertura` e `fim <= fechamento`).
- Produz (`Banco`): `config() -> dict` com padrões `{"expediente_inicio": "09:00", "expediente_fim": "18:00", "dias_uteis": "1,2,3,4,5", "duracao_padrao": "60"}`; `definir_config(**valores) -> None`; `criar_atividade(..., hora: str | None = None, duracao_min: int | None = None)` (duração padrão vem da configuração).
- `Aplicacao` recebe `relogio: Callable[[], datetime]` (padrão: agora em `FUSO`, sem fuso). O formulário público passa a exigir `data` e `hora`; recusa horário no passado ("Escolha um horário futuro."). Tela `/configuracoes` (gestor) edita expediente e duração padrão. O calendário mostra a hora no cartão.

- [ ] **Passo 1: testes que falham** em `tests/test_horario.py`:

```python
def test_aceita_minutos_de_15_em_15_e_recusa_10h07(self): ...
def test_expediente_17h30_com_60min_ultrapassa(self):
    ini, fim = intervalo("2026-12-10", "17:30", 60)
    self.assertFalse(dentro_do_expediente(ini, fim, CONFIG_PADRAO))
def test_sabado_e_fora_do_expediente(self): ...
def test_formulario_publico_exige_data_e_hora_e_recusa_passado(self): ...   # 400 + mensagem
def test_atividade_antiga_sem_hora_continua_valida(self): ...
```

- [ ] **Passo 2:** rodar `python3 -m unittest tests.test_horario -v`; esperado: falha.
- [ ] **Passo 3:** implementar. Duração fora de 15..480 em múltiplos de 15 é recusada.
- [ ] **Passo 4:** suíte completa verde.

---

### Tarefa 6: Bloqueios de horário

**Arquivos:**
- Modificar: `calendario/banco.py` (migração 4), `calendario/web.py`, `calendario/paginas.py`
- Criar: `tests/test_bloqueios.py`

**Interfaces:**
- Migração 4: `bloqueios(id INTEGER PRIMARY KEY, colaborador_id INTEGER NOT NULL REFERENCES colaboradores(id), inicio TEXT NOT NULL, fim TEXT NOT NULL, motivo TEXT NOT NULL DEFAULT '')` (datas `AAAA-MM-DDTHH:MM`).
- Produz: `Banco.criar_bloqueio(colaborador_id: int, inicio: datetime, fim: datetime, motivo: str = "") -> int` (fim depois do início); `bloqueios_do(colaborador_id: int) -> list[dict]`; `excluir_bloqueio(ident: int) -> None`; `ocupado_no_sistema(colaborador_id: int, inicio: datetime, fim: datetime, ignorar_atividade: int | None = None) -> bool` (conflita com atividade **não concluída** que tenha hora, ou com bloqueio; intervalos que apenas encostam não conflitam; atividade sem hora não bloqueia).
- Tela `/bloqueios`: vendedor gerencia os próprios; gestor escolhe a pessoa.

- [ ] **Passo 1: testes que falham** em `tests/test_bloqueios.py`:

```python
def test_encostar_nao_conflita(self):          # 10:00-11:00 e 11:00-12:00
def test_atividade_concluida_nao_ocupa(self): ...
def test_atividade_sem_hora_nao_ocupa(self): ...
def test_ignorar_atividade_permite_editar_a_propria(self): ...
def test_vendedor_so_cria_bloqueio_para_si(self): ...        # 403 ao tentar outro id
```

- [ ] **Passo 2:** rodar `python3 -m unittest tests.test_bloqueios -v`; esperado: falha.
- [ ] **Passo 3:** implementar.
- [ ] **Passo 4:** suíte completa verde.

---

### Tarefa 7: Rodízio (núcleo)

**Arquivos:**
- Criar: `calendario/rodizio.py`, `tests/test_rodizio.py`
- Modificar: `calendario/banco.py`

**Interfaces:**
- Consome: `ocupado_no_sistema`, `intervalo`, `dentro_do_expediente`, `config`.
- Produz (`Banco`): `fila(exigir_agenda: bool = False) -> list[dict]` (ativos com `participa_rodizio=1`, por `posicao_fila`; com `exigir_agenda=True` só quem tem agenda conectada, o que passa a valer na tarefa 9); `mandar_para_fim_da_fila(ident: int) -> None` (`posicao_fila = máximo + 1`); `atribuir(atividade_id: int, colaborador_id: int | None, motivo_espera: str = "") -> None`.
- Produz (`rodizio.py`): `class ConsultaFalhou(Exception)`; `Ocupacao = Callable[[dict, datetime, datetime], bool]` (usuário, início, fim → ocupado); `@dataclass(frozen=True) class Resultado: colaborador_id: int | None; motivo: str; falhas: tuple[int, ...]`; `distribuir(banco: Banco, atividade_id: int, ocupado_na_agenda: Ocupacao, relogio: Callable[[], datetime], exigir_agenda: bool = False) -> Resultado`.
- Regras (desenho 7.3): só distribui atividade sem responsável, com data e hora, no futuro e dentro do expediente; senão grava o motivo ("Sem horário", "Fora do expediente", etc.). Percorre a fila; livre = não ocupado no sistema **e** `ocupado_na_agenda` falso. O escolhido vai para o fim da fila; pulados mantêm a posição. `ConsultaFalhou` pula a pessoa e a lista em `falhas`. Ninguém livre: motivo "Ninguém disponível no horário". Uma `threading.Lock` de módulo serializa `distribuir`.

- [ ] **Passo 1: testes que falham** em `tests/test_rodizio.py` (agenda falsa é uma função simples):

```python
def test_primeiro_livre_recebe_e_vai_para_o_fim(self): ...
def test_pulado_por_ocupado_mantem_a_vez_no_proximo_pedido(self):
    # Ana ocupada no pedido 1 -> Bia recebe; pedido 2 em horário livre -> Ana recebe (antes de Bia)
def test_consulta_que_falha_pula_e_nunca_presume_livre(self): ...   # Resultado.falhas == (ana,)
def test_ninguem_livre_deixa_em_espera_com_motivo(self): ...
def test_17h30_com_60_min_vai_para_o_gestor(self): ...               # motivo "Fora do expediente"
def test_horario_no_passado_e_sem_hora_nao_distribuem(self): ...
def test_dois_pedidos_simultaneos_no_mesmo_horario_vao_a_vendedores_distintos(self):
    # duas threads, vendedores Ana e Bia; ao final {a1.colaborador_id, a2.colaborador_id} == {ana, bia}
def test_com_um_so_vendedor_so_um_dos_dois_pedidos_e_atribuido(self): ...
def test_gestor_fora_do_rodizio_nunca_recebe(self): ...
```

- [ ] **Passo 2:** rodar `python3 -m unittest tests.test_rodizio -v`; esperado: falha.
- [ ] **Passo 3:** implementar. Gravar a atribuição **dentro** da trava, para a segunda thread enxergar a primeira como ocupação do sistema.
- [ ] **Passo 4:** suíte completa verde.

---

### Tarefa 8: Rodízio nas telas e redirecionamento manual

**Arquivos:**
- Modificar: `calendario/web.py`, `calendario/paginas.py`, `tests/test_web.py`
- Criar: `tests/test_distribuicao_web.py`

**Interfaces:**
- Consome: `rodizio.distribuir`. `Aplicacao` ganha `lancar: Callable[[Callable[[], None]], None]` (padrão: executa em `threading.Thread`; os testes passam `lambda f: f()`), e um método `distribuir_agora(atividade_id) -> Resultado` que monta a `Ocupacao` (por ora, sempre `False`; a tarefa 10 liga as agendas).
- Pedido público: grava a atividade **antes** do rodízio, responde 303 e dispara `lancar(...)`. A página de confirmação não promete responsável nem horário: texto "Recebemos sua solicitação."
- Gestor: criar atividade sem responsável aciona o rodízio; `POST /atividades/<id>/distribuir` ("Distribuir de novo"); trocar responsável com conflito mostra aviso e só grava com `confirmar=1`, sem alterar a fila.
- Desativar usuário: cada atividade devolvida passa por `distribuir_agora`.
- Painel "Aguardando direcionamento" mostra `motivo_espera`.

- [ ] **Passo 1: testes que falham** em `tests/test_distribuicao_web.py`:

```python
def test_pedido_publico_cai_com_um_vendedor_livre(self): ...
def test_confirmacao_nao_cita_vendedor_nem_horario(self): ...
def test_falha_no_rodizio_nao_perde_o_pedido(self): ...      # distribuir levanta; atividade existe
def test_troca_manual_com_conflito_pede_confirmacao_e_nao_mexe_na_fila(self): ...
def test_desativar_vendedor_redistribui_as_abertas(self): ...
def test_painel_mostra_o_motivo_da_espera(self): ...
```

- [ ] **Passo 2:** rodar `python3 -m unittest tests.test_distribuicao_web -v`; esperado: falha.
- [ ] **Passo 3:** implementar.
- [ ] **Passo 4:** suíte completa verde.

---

### Tarefa 9: Cofre, configuração e conexão de agendas (infraestrutura)

**Arquivos:**
- Criar: `calendario/cofre.py`, `calendario/integracoes.py`, `calendario/transporte.py`, `integracoes.exemplo.json`, `tests/test_agendas.py`, `tests/falso.py`
- Modificar: `calendario/banco.py` (migração 5), `calendario/web.py`, `calendario/paginas.py`, `calendario/inicio.py`

**Interfaces:**
- `cofre.py`: `class Cofre(chave: bytes)` com `cifrar(texto: str) -> str` e `decifrar(token: str) -> str` (Fernet); `carregar_cofre(pasta: pathlib.Path) -> Cofre` (cria `chave_cofre.txt` com permissão 0600 na primeira vez).
- `transporte.py`: `pedir(metodo: str, url: str, cabecalhos: dict | None = None, json: dict | None = None, formulario: dict | None = None, tempo: float = 8.0) -> tuple[int, dict]` (via `urllib`; devolve status e corpo JSON; nunca registra corpo nem tokens). Cada provedor recebe `transporte` no construtor.
- `integracoes.py`: `carregar_integracoes(pasta) -> dict` lê `integracoes.json` (opcional) com chaves `google` e `microsoft`; `integracoes.exemplo.json` documenta os campos.
- Definições (em `calendario/agendas.py`, criado nesta tarefa): `@dataclass class Conexao: provedor: str; email: str; refresh_token: str; extras: dict`; `@dataclass class Evento: titulo: str; descricao: str; inicio: datetime; fim: datetime; lembrete_min: int = 30`; `class ReautorizacaoNecessaria(Exception)`; `class Provedor(Protocol)` com `nome: str`, `url_autorizacao(estado: str) -> str`, `trocar_codigo(codigo: str) -> Conexao`, `ocupado(conexao: Conexao, inicio: datetime, fim: datetime) -> bool`, `criar_evento(conexao: Conexao, evento: Evento) -> str`, `atualizar_evento(conexao: Conexao, evento_id: str, evento: Evento) -> None`, `apagar_evento(conexao: Conexao, evento_id: str) -> None` (erros transitórios levantam `ConsultaFalhou`).
- Migração 5: `agendas(colaborador_id INTEGER PRIMARY KEY REFERENCES colaboradores(id), provedor TEXT NOT NULL, email_conta TEXT NOT NULL, refresh_cifrado TEXT NOT NULL, extras_json TEXT NOT NULL DEFAULT '{}', ultimo_erro TEXT NOT NULL DEFAULT '', reconectar INTEGER NOT NULL DEFAULT 0)` e `oauth_estados(estado TEXT PRIMARY KEY, colaborador_id INTEGER NOT NULL, expira_em TEXT NOT NULL)`.
- `Banco`: `salvar_agenda(colaborador_id: int, conexao: Conexao, cofre: Cofre) -> None`; `agenda_do(colaborador_id: int) -> dict | None`; `remover_agenda(colaborador_id: int) -> None` (eventos já criados permanecem); `criar_estado_oauth(colaborador_id: int) -> str`; `consumir_estado_oauth(estado: str, colaborador_id: int) -> bool` (uso único, 10 minutos, preso ao usuário). `fila(exigir_agenda=True)` passa a filtrar por `agendas`.
- Rotas: `GET /agenda` (estado da conexão; só mostra botões de provedores configurados), `GET /agenda/conectar/<provedor>` (redireciona com `state`), `GET /agenda/retorno/<provedor>` (confere `state`, troca o código, grava cifrado), `POST /agenda/desconectar`. `Aplicacao` recebe `provedores: dict[str, Provedor]` e `cofre`.
- `tests/falso.py`: `ProvedorFalso(Provedor)` que registra as chamadas e permite programar ocupação, falhas e reautorização.

- [ ] **Passo 1: testes que falham** em `tests/test_agendas.py`:

```python
def test_cofre_cifra_e_decifra_e_o_arquivo_da_chave_e_0600(self): ...
def test_token_gravado_nao_aparece_em_texto_no_banco(self):
    bruto = open(self.caminho, "rb").read()
    self.assertNotIn(b"REFRESH-SECRETO", bruto)
def test_estado_oauth_e_de_uso_unico_expira_e_prende_ao_usuario(self): ...
def test_retorno_com_estado_invalido_da_400_e_nada_e_gravado(self): ...
def test_botoes_so_para_provedores_configurados(self): ...
def test_desconectar_remove_a_agenda_e_mantem_eventos(self): ...
```

- [ ] **Passo 2:** rodar `python3 -m unittest tests.test_agendas -v`; esperado: falha.
- [ ] **Passo 3:** implementar. `inicio.montar` carrega cofre e integrações e instancia os provedores configurados (Google e Microsoft entram nas tarefas 11 e 12; até lá o dicionário fica vazio).
- [ ] **Passo 4:** suíte completa verde.

---

### Tarefa 10: Eventos nas agendas e consulta de ocupação

**Arquivos:**
- Criar: `calendario/sincronia.py`, `tests/test_sincronia.py`
- Modificar: `calendario/banco.py` (migração 6), `calendario/web.py`, `calendario/paginas.py`

**Interfaces:**
- Migração 6: `eventos(atividade_id INTEGER PRIMARY KEY, colaborador_id INTEGER NOT NULL, provedor TEXT NOT NULL, evento_id TEXT NOT NULL DEFAULT '', estado TEXT NOT NULL, erro TEXT NOT NULL DEFAULT '')` com `estado` em `ok` ou `pendente`.
- Produz (`sincronia.py`): `sincronizar(banco, provedores, cofre, atividade_id: int) -> None` reconcilia o desejado com o gravado: criar quando há responsável com agenda e hora; atualizar quando muda hora, duração ou título; trocar de responsável apaga no antigo e cria no novo; atividade concluída **mantém** o evento. Falhas viram `estado="pendente"` com `erro`, sem propagar e sem desfazer a atribuição. `sincronizar_exclusao(banco, provedores, cofre, atividade_id: int) -> None` (chamar **antes** de apagar a linha). `ocupacao_da_agenda(banco, provedores, cofre) -> Ocupacao`: carrega a conexão do usuário, chama `ocupado`; `ReautorizacaoNecessaria` marca `agendas.reconectar=1` e vira `ConsultaFalhou`; falha qualquer registra `ultimo_erro` (sem conteúdo de compromisso).
- Evento: título `"{cliente}: {título}"`; descrição com solicitante, contato e detalhes; lembrete 30 min.
- Web: `distribuir_agora` usa `ocupacao_da_agenda` e `exigir_agenda=True` quando houver provedores; toda gravação de atividade (criar, editar, trocar responsável, situação, excluir, distribuir) chama a sincronia; `POST /atividades/<id>/agenda` ("Tentar de novo"). A troca manual ignora a consulta externa quando o responsável e o horário não mudaram (o próprio evento não conta como ocupação). Equipe e atividade mostram "não enviada à agenda" e "reconectar".

- [ ] **Passo 1: testes que falham** em `tests/test_sincronia.py` (provedor falso):

```python
def test_atribuir_cria_evento_com_titulo_e_lembrete_de_30_min(self):
    self.assertEqual(falso.criados[0].titulo, "Prosper Capital: Reunião")
    self.assertEqual(falso.criados[0].lembrete_min, 30)
def test_mudar_horario_atualiza_o_mesmo_evento(self): ...
def test_trocar_responsavel_apaga_no_antigo_e_cria_no_novo(self): ...
def test_excluir_atividade_apaga_o_evento(self): ...
def test_concluir_mantem_o_evento(self): ...
def test_falha_ao_criar_mantem_atribuicao_e_marca_pendente_e_retry_resolve(self): ...
def test_autorizacao_revogada_pula_o_vendedor_marca_reconectar_e_nao_presume_livre(self):
    falso.programar_reautorizacao(ana)
    resultado = distribuir_agora(atividade)
    self.assertNotEqual(resultado.colaborador_id, ana)
    self.assertEqual(banco.agenda_do(ana)["reconectar"], 1)
def test_vendedor_sem_agenda_conectada_fica_fora_do_rodizio(self): ...
def test_erro_registrado_nao_contem_titulo_de_compromisso(self): ...
```

- [ ] **Passo 2:** rodar `python3 -m unittest tests.test_sincronia -v`; esperado: falha.
- [ ] **Passo 3:** implementar.
- [ ] **Passo 4:** suíte completa verde.

---

### Tarefa 11: Provedor Google

**Arquivos:**
- Criar: `calendario/provedores/__init__.py`, `calendario/provedores/google.py`, `tests/test_google.py`
- Modificar: `calendario/inicio.py`, `integracoes.exemplo.json`

**Interfaces:**
- Produz: `class Google(Provedor)` com `Google(config: dict, transporte=transporte.pedir)`; `config = {"client_id", "client_secret", "redirect_uri"}`. `nome = "google"`.
- Autorização em `https://accounts.google.com/o/oauth2/v2/auth` com `access_type=offline`, `prompt=consent`, `state`, escopos `https://www.googleapis.com/auth/calendar.freebusy https://www.googleapis.com/auth/calendar.app.created openid email`; troca e renovação em `https://oauth2.googleapis.com/token`.
- `trocar_codigo` obtém o e-mail do `id_token` e cria o calendário secundário "Agenda comercial" (`POST https://www.googleapis.com/calendar/v3/calendars`, `timeZone` `America/Sao_Paulo`), guardando o id em `Conexao.extras["calendario_id"]`.
- `ocupado`: `POST https://www.googleapis.com/calendar/v3/freeBusy` com `timeMin`/`timeMax` com deslocamento `-03:00` e `items=[{"id": "primary"}]`; ocupado se `calendars.primary.busy` não vazio.
- Eventos em `/calendar/v3/calendars/{calendario_id}/events` com `start`/`end` `{"dateTime": "2026-12-10T10:00:00", "timeZone": "America/Sao_Paulo"}` e `reminders = {"useDefault": False, "overrides": [{"method": "popup", "minutes": 30}]}`. Resposta `invalid_grant` → `ReautorizacaoNecessaria`; 5xx, 429 ou tempo esgotado → `ConsultaFalhou`.

- [ ] **Passo 1: testes que falham** em `tests/test_google.py` (transporte falso que grava URL e corpo):

```python
def test_url_de_autorizacao_tem_escopos_offline_e_estado(self): ...
def test_freebusy_envia_primary_e_intervalo_com_fuso_de_sao_paulo(self): ...
def test_ocupado_so_quando_a_lista_busy_nao_esta_vazia(self): ...
def test_evento_tem_fuso_lembrete_de_30_min_e_titulo_sem_interpretacao_html(self): ...
def test_invalid_grant_vira_reautorizacao_e_503_vira_consulta_falhou(self): ...
def test_renova_o_token_de_acesso_so_quando_expirado(self): ...
```

- [ ] **Passo 2:** rodar `python3 -m unittest tests.test_google -v`; esperado: falha.
- [ ] **Passo 3:** implementar e registrar em `inicio.montar` quando `integracoes.json` tiver `google`.
- [ ] **Passo 4:** suíte completa verde.
- [ ] **Passo 5 (conta real, com o usuário):** seguir `docs/integracoes.md` (tarefa 13) para criar o projeto "Interno" no Google Cloud da empresa, conectar uma conta de teste e confirmar que o evento aparece **e que o lembrete dispara**. Se não disparar, trocar o escopo por `calendar.events.owned` e usar o calendário principal, registrando a mudança no desenho.

---

### Tarefa 12: Provedor Microsoft 365

**Arquivos:**
- Criar: `calendario/provedores/microsoft.py`, `tests/test_microsoft.py`
- Modificar: `calendario/inicio.py`, `integracoes.exemplo.json`

**Interfaces:**
- Produz: `class Microsoft(Provedor)` com `Microsoft(config: dict, transporte=transporte.pedir)`; `config = {"tenant_id", "client_id", "client_secret", "redirect_uri"}`. `nome = "microsoft"`.
- Autorização e token em `https://login.microsoftonline.com/{tenant_id}/oauth2/v2.0/`; escopos `offline_access Calendars.ReadWrite openid email` (e-mail lido do `id_token`).
- `ocupado`: `POST https://graph.microsoft.com/v1.0/me/calendar/getSchedule` com `schedules=[email]`, `startTime`/`endTime` `{"dateTime": ..., "timeZone": "E. South America Standard Time"}` e `availabilityViewInterval=15`; ocupado se algum `scheduleItems[].status` for `busy`, `oof` ou `tentative` (`free` e `workingElsewhere` não contam).
- Eventos: `POST /me/events`, `PATCH /me/events/{id}`, `DELETE /me/events/{id}` com `isReminderOn=True`, `reminderMinutesBeforeStart=30`, `body = {"contentType": "text", "content": descrição}`.
- `invalid_grant` ou `interaction_required` → `ReautorizacaoNecessaria`; 5xx, 429 ou tempo esgotado → `ConsultaFalhou`.

- [ ] **Passo 1: testes que falham** em `tests/test_microsoft.py`:

```python
def test_get_schedule_usa_fuso_do_brasil_e_conta_busy_oof_e_tentative(self): ...
def test_free_e_working_elsewhere_nao_ocupam(self): ...
def test_evento_tem_lembrete_30_corpo_texto_puro_e_fuso(self):
    self.assertEqual(corpo["body"]["contentType"], "text")
    self.assertEqual(corpo["reminderMinutesBeforeStart"], 30)
def test_titulo_com_html_vai_como_texto(self): ...
def test_invalid_grant_vira_reautorizacao(self): ...
```

- [ ] **Passo 2:** rodar `python3 -m unittest tests.test_microsoft -v`; esperado: falha.
- [ ] **Passo 3:** implementar e registrar em `inicio.montar` quando houver `microsoft` na configuração.
- [ ] **Passo 4:** suíte completa verde.
- [ ] **Passo 5 (conta real, com o usuário):** o administrador do Microsoft 365 cadastra o aplicativo (um só locatário), concede o consentimento e uma conta de teste conecta; confirmar evento, lembrete e a consulta de ocupação.

---

### Tarefa 13: Documentação, publicação e apresentação

**Arquivos:**
- Criar: `docs/integracoes.md`
- Modificar: `README.md`, `requirements.txt` (novo, contém `cryptography`), `iniciar.py`
- Atualizar fora do repositório: apresentação "Como funciona o agendamento" (slides `chatbot`, `direcionar`, `situacoes`, `proximos`)

**Interfaces:**
- `docs/integracoes.md`: passo a passo para o administrador criar o aplicativo interno no Google Cloud (tela de consentimento "Interno", escopos, URI de retorno) e o aplicativo de um só locatário na Microsoft (URI de retorno, permissão `Calendars.ReadWrite`, consentimento do administrador), e onde colocar as chaves em `dados/integracoes.json`.
- README: `pip install -r requirements.txt`, criar gestor, HTTPS, **um único processo**, backup da pasta `dados/` (banco, chave do cofre, segredo, integrações).

- [ ] **Passo 1:** escrever os documentos; conferir que cada comando citado existe.
- [ ] **Passo 2:** atualizar a apresentação: o chatbot continua só enviando o link, mas a escolha do responsável passa a ser do rodízio; incluir acesso individual, agenda conectada e o expediente; remover "equipe escolhe responsável" como fluxo principal.
- [ ] **Passo 3:** teste de ponta a ponta no navegador local com o provedor falso e depois com as contas reais das tarefas 11 e 12: pedido pelo link, atribuição por rodízio, evento na agenda, vendedor ocupado sendo pulado.
- [ ] **Passo 4:** suíte completa verde. Publicar com HTTPS e só então cadastrar o link no chatbot.
