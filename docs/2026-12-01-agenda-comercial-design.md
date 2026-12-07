# Agenda comercial: contas, rodízio e agendas conectadas

Desenho de 01/12/2026. Rascunho para aprovação.
Marcas: **[você]** = pedido ou escolha sua; **[proposta]** = decisão minha, para corrigir.

## 1. Intenção

**[você]** O calendário é do time comercial. Cada colaborador tem acesso próprio e
vincula a agenda do Microsoft 365 ou do Gmail, onde recebe as notificações. O
sistema verifica quem está ocupado no horário e faz rodízio entre quem está
disponível. O chatbot com IA só envia o link de pedido.

## 2. Objetivos

1. **[você]** Acesso individual por colaborador.
2. **[você]** Cada colaborador conecta sua agenda (Microsoft 365 ou Google).
3. **[você]** A atividade chega à agenda pessoal, que avisa o colaborador.
4. **[você]** O sistema lê os horários ocupados da agenda conectada.
5. **[você]** Rodízio entre os disponíveis.
6. Manter a cor por cliente no calendário do sistema (já existe).

## 3. Fora do escopo

- IA escolhendo colaborador. **[você]**
- Trazer compromissos pessoais para o calendário do sistema. A agenda pessoal
  recebe atividades e informa apenas se há ocupação. **[você]**
- Mudanças feitas no evento pessoal (apagar, mover, recusar) voltarem ao sistema. **[proposta]**
- Avisos por WhatsApp, SMS ou e-mail próprio do sistema. **[proposta]**
- Convidar o cliente para o evento. **[proposta]**
- Contas pessoais Microsoft (@outlook.com, @hotmail.com): a consulta de ocupação
  usada aqui não as aceita.

## 4. O que seria fracasso

- Atribuir atividade a quem está ocupado.
- Perder um pedido porque o Google ou a Microsoft falhou.
- Um vendedor ver atividades ou dados de outro.
- Guardar senha ou autorização de agenda em texto legível.
- Mostrar, gravar ou registrar em log o conteúdo de compromissos pessoais.

## 5. Restrições

- Base atual: Python (biblioteca padrão), SQLite, páginas geradas no servidor.
- Google: usar o menor acesso que atenda
  ([lista de permissões](https://developers.google.com/workspace/calendar/api/auth)).
  **[você]** As contas do time são Google Workspace da empresa. O aplicativo será
  cadastrado como **interno** (tipo de usuário "Interno" na tela de consentimento),
  o que
  [dispensa a verificação do Google](https://developers.google.com/identity/protocols/oauth2/production-readiness/sensitive-scope-verification).
  Para isso o projeto no Google Cloud precisa pertencer à organização do Workspace;
  quem cadastra deve ser administrador. Contas Gmail pessoais não são atendidas.
- Microsoft: consultar ocupação usa
  [`Calendars.ReadBasic`](https://learn.microsoft.com/en-us/graph/api/calendar-getschedule?view=graph-rest-1.0);
  criar evento exige
  [`Calendars.ReadWrite`](https://learn.microsoft.com/en-us/graph/api/user-post-events?view=graph-rest-1.0),
  que permite também ler compromissos. Pela
  [política padrão](https://learn.microsoft.com/en-us/entra/identity/enterprise-apps/manage-app-consent-policies),
  um administrador precisa aprovar.
- Os cadastros dos aplicativos no Google e na Microsoft são feitos por vocês, e as
  chaves são colocadas por vocês em um arquivo de configuração fora do código.
- Para uso real, o sistema precisa estar publicado com HTTPS.

## 6. Abordagens consideradas

| Forma | A favor | Contra |
|---|---|---|
| **Conexão direta** com Google e Microsoft | Sem intermediário, consulta na hora | Dois cadastros e duas integrações |
| Serviço intermediário pago | Uma integração | Custo recorrente, dados em terceiro |
| Link publicado da agenda e convite por e-mail | Sem cadastro de aplicativo | Atualização pode atrasar e furar o rodízio |

**Escolhida [você]:** conexão direta.

## 7. Como funciona

### 7.1 Acessos **[proposta]**

| | Gestor | Vendedor |
|---|---|---|
| Ver atividades | Todas | Só as suas |
| Criar e redirecionar | Sim | Não |
| Mudar situação | Todas | Só as suas |
| Marcar bloqueio de horário | Para qualquer um | Para si |
| Clientes, equipe, fila de espera | Sim | Não |
| Conectar a própria agenda | Sim | Sim |

- Entrada por e-mail e senha. A senha única atual deixa de existir.
- O primeiro gestor é criado por comando no servidor. O gestor cria os demais com
  senha provisória, trocada no primeiro acesso.
- O gestor pode ou não participar do rodízio (opção no cadastro).
- Desativar um usuário encerra a sessão dele na hora e devolve ao rodízio as
  atividades abertas e futuras.

### 7.2 Pedido

- O formulário do cliente pede **data e horário** (obrigatórios). **[proposta]**
- Duração padrão de 60 minutos, ajustável pelo gestor. **[proposta]**
- Horário no passado é recusado. Fuso: America/Sao_Paulo. **[proposta]**
- Horários oferecidos em intervalos de 15 minutos. **[proposta]**
- **[você]** Expediente: segunda a sexta, 9h às 18h. Configurável **[proposta]**;
  sem calendário de feriados **[proposta]**. Pedido fora do expediente é aceito e
  vai para o gestor **[proposta]**.

### 7.3 Rodízio

Uma fila única para todo o time, qualquer que seja o cliente. **[proposta]**

1. Percorre a fila na ordem.
2. Participa quem está ativo, marcado para o rodízio e com agenda conectada. **[proposta]**
3. Está livre quem não tem, no intervalo, atividade não concluída no sistema,
   bloqueio marcado, nem ocupação na agenda conectada.
4. O primeiro livre recebe e vai para o fim da fila.
5. Quem foi pulado mantém a posição. **[proposta]**
6. Se a consulta de alguém falhar, essa pessoa é pulada e o gestor vê o alerta.
   Nunca se presume que está livre.
7. Ninguém livre: o pedido fica em "Aguardando direcionamento", com o motivo.

- Compromissos que apenas encostam (um termina às 10h, outro começa às 10h) não
  conflitam.
- Pedidos simultâneos são distribuídos um por vez, para não duplicar horário.
- O pedido é gravado **antes** do rodízio. O cliente recebe a confirmação mesmo que
  a distribuição falhe, e a confirmação não promete um vendedor nem o horário.
- Não há nova tentativa automática: o gestor tem o botão "Distribuir de novo". **[proposta]**
- Escolha manual do gestor vale mesmo com conflito, depois de um aviso na tela. Ela
  não altera a posição na fila. **[proposta]**
- Novos participantes entram no fim da fila.

### 7.4 Agenda pessoal

- Botões "Conectar Google" e "Conectar Microsoft"; uma agenda por pessoa. **[proposta]**
- Ocupação: consultar só intervalos ocupados da agenda principal. Na Microsoft,
  contam `busy`, `oof` e `tentative`; `free` e `workingElsewhere` não contam. **[proposta]**
- Ao atribuir, cria o evento com título "Cliente: título", descrição com
  solicitante, contato e detalhes, e lembrete 30 minutos antes. **[proposta]**
- Mudou horário ou título: atualiza o evento. Trocou o responsável: apaga de um e
  cria no outro. Excluiu a atividade: apaga o evento. Concluiu: o evento fica.
- Falha ao criar, mudar ou apagar não desfaz a atribuição: fica marcada como
  "não enviada à agenda", com o botão "Tentar de novo".
- Ao reconectar ou desconectar, eventos já criados permanecem.
- Ao editar uma atividade, o próprio evento dela não conta como ocupação.

### 7.5 Segurança

- Senhas com `hashlib.scrypt`.
- Autorizações das agendas cifradas com a biblioteca `cryptography` (primeira
  dependência externa), com chave guardada fora do banco.
- Retorno da autorização (OAuth) protegido por `state` de uso único ligado à sessão.
- Cada página e ação confere o perfil no servidor.
- Mantém proteção CSRF, limite de tentativas e limite de pedidos.

### 7.6 Dados já existentes **[proposta]**

Antes de migrar, copiar o banco. Clientes, links de pedido e atividades são
mantidos. Atividades sem horário continuam válidas como "dia inteiro", não
bloqueiam horário e não geram evento. Colaboradores atuais viram vendedores sem
acesso até o gestor informar o e-mail.

### 7.7 Horários livres no formulário (07/12/2026)

- **[você]** Layout mais prático; com vendedores ocupados, mostrar a agenda mais próxima.
- **[você]** O cliente escolhe entre os horários livres (substitui digitar data e hora, em 7.2).
- **[proposta]** De hora em hora (a duração padrão) dentro do expediente; próximos 5 dias com
  vaga, olhando até 21 dias; antecedência mínima de 1 hora; o cliente escolhe o dia e vê as
  horas livres dele (**[você]**), com o dia mais próximo já marcado; confirmação mostra dia e hora, nunca o vendedor.
- Um horário aparece se ao menos um participante do rodízio estiver livre. Quem não puder
  ser consultado não conta. A consulta externa é guardada por 1 minuto.
- Horário ocupado entre abrir e enviar: nada é gravado e a lista é atualizada.
- Sem nenhum horário: volta o formulário com data e hora, para o pedido não se perder.

## 8. Etapas

Cada etapa termina utilizável e testada.

1. Contas, perfis e migração.
2. Horário, bloqueios, expediente e rodízio (só com dados do sistema; nesta etapa a
   agenda conectada ainda não é exigida).
3. Google.
4. Microsoft.
5. Publicação com HTTPS e ligação do link no chatbot. Atualizar a apresentação.

Testes automáticos usam um substituto do Google e da Microsoft. Cada integração só é
dada como pronta depois de um teste com uma conta real de vocês.

## 9. A critério de quem constrói

Organização do código e das tabelas, desenho das telas, textos de erro, permissão
exata do Google para eventos (preferir a mais restrita que mantenha o lembrete
funcionando) e tempo limite das consultas externas.
