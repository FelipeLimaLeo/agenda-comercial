# Agenda da equipe comercial

Calendário que recebe pedidos dos clientes (pelo link do chatbot), distribui as atividades
entre os vendedores por rodízio e coloca cada atividade na agenda pessoal do responsável
(Google ou Microsoft 365), com a cor do cliente no calendário do sistema.

Python 3.9 ou mais novo. Uma dependência: `cryptography`.

## Rodar

    pip install -r requirements.txt
    python3 criar_gestor.py
    python3 iniciar.py

O `criar_gestor.py` pergunta nome, e-mail e senha do primeiro gestor. Depois abra
http://127.0.0.1:8000 e entre com esse e-mail e senha.

## Como funciona

1. **Equipe** (gestor): cria os vendedores. Cada um recebe uma senha provisória, mostrada
   uma vez, e troca no primeiro acesso.
2. **Minha agenda** (cada pessoa): conecta o Google ou o Microsoft 365. Quem não conecta
   não entra no rodízio. Passo a passo para o administrador: `docs/integracoes.md`.
3. **Clientes** (gestor): a Prosper Capital já vem cadastrada em dourado (#B3A369). Cada
   cliente tem um **link de pedido**, que vai no chatbot.
4. O cliente **escolhe o dia e depois uma das horas livres** (próximos 5 dias com vaga, a
   partir de 1 hora à frente; o mais próximo já vem marcado) e informa nome e assunto. Se não houver
   nenhum horário, ele informa a preferência. O sistema grava o pedido
   e escolhe, na ordem da fila, o primeiro vendedor livre naquele horário (sem compromisso
   no sistema nem na agenda conectada). Quem foi pulado por estar ocupado mantém a vez.
5. A atividade aparece no calendário na cor do cliente e na agenda do vendedor, com
   lembrete de 30 minutos.
6. Pedidos que não entram no rodízio (fora do expediente, horário passado, ninguém livre,
   agenda fora do ar) ficam em **Aguardando direcionamento**, com o motivo. O gestor
   escolhe o responsável ou usa **Distribuir de novo**.

Expediente, dias úteis e duração padrão: tela **Configurações** (padrão: segunda a sexta,
9h às 18h, 60 min). **Bloqueios** marcam horários em que a pessoa não recebe atividades.

## Link para o chatbot

Em **Clientes**, copie o link de pedido e use-o na plataforma de chatbot. A IA só envia o
link; quem escolhe o responsável é o rodízio. O endereço `127.0.0.1` só funciona no seu
computador: o link para clientes só vale depois que o sistema for publicado.

## Publicar

- Hospedagem que rode Python (ponto de entrada WSGI: `wsgi.py`), com **HTTPS**.
- **Um único processo**: a trava do rodízio fica em memória. Com vários processos, dois
  pedidos simultâneos poderiam ir ao mesmo vendedor.
- Guarde cópia da pasta `dados/` (banco, `segredo.txt`, `chave_cofre.txt`,
  `integracoes.json`). Sem a chave do cofre, as agendas conectadas precisam ser
  conectadas de novo.
- Os limites de tentativas de senha e de pedidos são contados por endereço IP. Atrás de um
  proxy, defina a variável `CALENDARIO_PROXY=1` para usar o endereço real do cliente
  (último valor de `X-Forwarded-For`, acrescentado pelo proxy). Use só se o proxy for seu:
  sem proxy, não defina, ou qualquer cliente poderia forjar o cabeçalho.
- Cada conta também tem um limite de 100 senhas erradas em 10 minutos, somando todos os
  endereços.
- Há cópia automática do banco (`calendario.db.bak-v...`) antes de cada atualização do
  esquema; apague-as quando não precisar mais.

## Testes

    python3 -m unittest

## Demonstração

Página estática com dados fictícios, só para apresentação: https://felipelimaleo.github.io/agenda-comercial/
(fonte em `demo/index.html`; não é o sistema real).
