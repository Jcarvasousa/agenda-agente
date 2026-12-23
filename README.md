# Agenda com Agente

App de organização pessoal (PWA para celular) com um **agente de IA** dentro: você agenda por texto ou voz
("adiciona dança dia 19 às 19h"), o agente **avisa sem ser chamado**, agenda pelo **Telegram** e **sugere compromissos que acha no seu e-mail**, sempre esperando a sua aprovação.

Projeto pessoal em produção, rodando 24 h no Railway. Mais sobre mim e os outros projetos: **[jcarvasousa.dev](https://jcarvasousa.dev)**.

## Como ver
- **Telas e conversa com o bot:** na seção Projetos do [site](https://jcarvasousa.dev), abra *Agenda com Agente*.
- **Código:** este repositório. O modo demo roda local sem nenhuma chave (veja abaixo).

## Tecnologias
Python 3.13 · FastAPI · SQLAlchemy · PostgreSQL (SQLite local) · APScheduler · Gemini (API compatível com OpenAI) · Telegram Bot API · IMAP (Gmail, somente leitura) · PWA · pytest · Railway

## O que o agente faz
- **Agenda por conversa** (app ou Telegram): adicionar, listar, alterar, apagar, concluir e achar horários livres, usando *tool calling*.
- **Cada evento é de um dia específico**, com rotinas de Manhã/Tarde/Noite que zeram todo dia.
- **Avisos em horários fixos**: resumo do dia às 06:00 e avisos só da manhã (06:30), da tarde (13:00) e da noite (18:00). Período sem nada também avisa ("sua tarde está livre"). O das 18:00 adianta o primeiro compromisso de amanhã.
- **Lembrete antes de compromissos com horário**: 1h30 antes (rotinas não geram lembrete).
- **Sugestões vindas do e-mail**: lê a caixa de entrada (somente leitura), filtra propaganda e avisos, e propõe no Telegram só o que você precisa comparecer ou entregar. Só entra na agenda se você responder "sim".
- **Código decide, modelo sugere**: data de hoje e fuso entram em todo pedido; o código valida datas, recusa passado e **não cria evento em conflito** sem confirmação. O e-mail é tratado como dado não confiável.
- **Limites**: cada aviso sai uma única vez, silêncio de 00:00 às 06:00, aviso que perderia o horário não sai atrasado, `/pausar` e `/retomar`.
- **Resiliência**: se o modelo principal falha ou estoura a cota, o agente troca para um modelo reserva.

## Rodar local (modo demo, sem chave)
```bash
pip install -r requirements.txt
uvicorn app.main:app_factory --factory --reload
# abra http://localhost:8000
```
Sem `LLM_API_KEY` o app usa um modelo simulado (entende pedidos simples em português e usa as mesmas ferramentas).

## Variáveis (`.env.example`)
| Variável | Para quê |
|---|---|
| `DATABASE_URL` | Postgres no Railway (cai para SQLite local se vazio) |
| `DB_SCHEMA` | opcional: schema próprio, para dividir um Postgres com outro app |
| `LLM_PROVIDER` / `LLM_API_KEY` / `LLM_MODEL` / `LLM_FALLBACK_MODEL` / `LLM_BASE_URL` | `fake`, `gemini` (camada gratuita), `openai` (qualquer API compatível) ou `anthropic`; modelo reserva opcional |
| `LLM_REASONING_EFFORT` | opcional: `low` deixa as respostas mais rápidas e gasta menos cota |
| `TELEGRAM_BOT_TOKEN` / `TELEGRAM_OWNER_ID` | bot do Telegram (defina o owner para só você usar) |
| `NOTIFY_DAY`, `NOTIFY_MORNING`, `NOTIFY_AFTERNOON`, `NOTIFY_EVENING`, `NOTIFY_GRACE_MIN`, `QUIET_START`, `QUIET_END` | horários dos avisos (padrão 06:00, 06:30, 13:00, 18:00), tolerância de atraso e silêncio |
| `REMIND_BEFORE_MIN` / `REMIND_GRACE_MIN` | lembrete antes de compromissos com horário (padrão 90 min; 0 desliga) |
| `GMAIL_USER` / `GMAIL_APP_PASSWORD` / `MAIL_POLL_MIN` | leitura do Gmail por senha de app (opcional; só leitura) |
| `APP_TOKEN` | senha simples para a API/app |

## Deploy (Railway)
1. Crie o projeto a partir deste repositório e adicione o **Postgres**; o `DATABASE_URL` vem pronto.
2. Defina as variáveis acima (chaves só no painel, nunca no código).
3. O `Procfile` sobe a API, o polling do Telegram e os agendadores (avisos e leitura de e-mail) num único processo.

## Testes
```bash
PYTHONPATH=. python -m pytest -q
```
67 testes: regras do dia, API, agente (com modelo simulado e APIs mockadas), proatividade, lembretes e leitura de e-mail.

## Estrutura
`app/rules.py` regras puras · `app/service.py` agenda · `app/agent/` ferramentas, laço, adaptadores de LLM, modo demo ·
`app/notifier.py` quando avisar · `app/mailbox.py` sugestões do e-mail · `app/telegram.py` bot em duas vias · `static/` PWA.
