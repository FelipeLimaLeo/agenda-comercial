# Conectar as agendas (Google e Microsoft 365)

Quem faz: o **administrador** do Google Workspace e o **administrador** do Microsoft 365
da empresa. Os nomes das telas podem variar um pouco; o que importa são os itens abaixo.

Trocar `SEU-DOMINIO` pelo endereço em que o sistema ficará publicado. Para testar no seu
computador antes, use `http://localhost:8000` no lugar (os dois serviços aceitam
`localhost` sem HTTPS).

Nas duas integrações o sistema **consulta só os horários ocupados** e **cria, altera e
apaga apenas os eventos que ele mesmo criou**.

## 1. Google Workspace

1. No Google Cloud, entre com uma conta do Workspace da empresa e crie um projeto **dentro
   da organização** da empresa.
2. Ative a **Google Calendar API** nesse projeto.
3. Em **Tela de consentimento OAuth**, escolha o tipo de usuário **Interno**. Assim o
   aplicativo vale só para a empresa e dispensa a verificação do Google.
4. Nos escopos, inclua `calendar.freebusy` e `calendar.app.created` (e `openid` e `email`).
5. Em **Credenciais**, crie um **ID do cliente OAuth** do tipo **Aplicativo da Web**, com o
   URI de redirecionamento `https://SEU-DOMINIO/agenda/retorno/google`.
6. Copie o ID do cliente e a chave secreta para o arquivo de configuração (seção 3).

Cada vendedor verá uma agenda nova chamada **Agenda comercial** na sua conta Google, onde
as atividades aparecem com lembrete. Contas Gmail pessoais não são atendidas.

## 2. Microsoft 365

1. No Microsoft Entra (portal do Azure), abra **Registros de aplicativo** e crie um novo,
   com **uma única organização** (locatário único).
2. Em **URI de redirecionamento**, tipo **Web**: `https://SEU-DOMINIO/agenda/retorno/microsoft`.
3. Em **Permissões de API**, adicione a permissão **delegada** do Microsoft Graph
   `Calendars.ReadWrite` (mais `openid`, `email` e `offline_access`) e clique em
   **Conceder consentimento do administrador**. Sem esse passo, os vendedores não conseguem
   conectar.
4. Em **Certificados e segredos**, crie um **segredo do cliente** e copie o **valor** na hora
   (ele não é mostrado de novo).
5. Copie também o **ID do locatário** e o **ID do aplicativo (cliente)**.

Atenção: `Calendars.ReadWrite` permite, tecnicamente, ler os compromissos. O sistema usa
só a consulta de disponibilidade e os eventos que ele cria, mas a autorização é mais
ampla do que isso. Contas pessoais Microsoft (@outlook.com, @hotmail.com) não funcionam.

## 3. Arquivo de configuração

Copie `integracoes.exemplo.json` para `dados/integracoes.json`, preencha o que for usar
(pode ser só Google, só Microsoft ou os dois) e reinicie o sistema. Esse arquivo contém
segredos: não o envie por e-mail nem o guarde em lugar compartilhado.

## 4. Teste com conta real (antes de usar com clientes)

Faça com uma conta de teste de cada empresa:

1. Entre no sistema, abra **Minha agenda** e conecte a conta.
2. Em **Equipe**, confira que a pessoa aparece como "agenda conectada".
3. Crie, como gestor, uma atividade para essa pessoa, com data e horário no futuro.
   Confirme que o **evento aparece na agenda** e que o **lembrete dispara** 30 minutos antes.
   No Google, se o lembrete não disparar, avise: a alternativa é usar a agenda principal,
   com a permissão `calendar.events.owned`.
4. Crie um compromisso na agenda da pessoa no mesmo horário e envie um pedido pelo link
   do cliente: o rodízio deve **pular** essa pessoa.
5. Mude o horário da atividade: o evento deve ser atualizado. Troque o responsável: o
   evento deve sair de uma agenda e entrar na outra.
6. Revogue o acesso do aplicativo na conta (ou desconecte). A pessoa deve aparecer como
   "precisa reconectar a agenda" e sair do rodízio até reconectar.
