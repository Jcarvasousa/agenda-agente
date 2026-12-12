# Agenda com agente

App de organização pessoal (PWA para celular) com um **agente de IA** dentro: você agenda por texto ou voz
("adiciona dança dia 19 às 19h"), o agente **lembra sem ser chamado** e também agenda pelo **Telegram**.

## O que o agente faz
- **Agenda por conversa** (app ou Telegram): adicionar, listar, alterar, apagar, concluir e achar horários livres, usando *tool calling*.
- **Cada evento é de um dia específico**: pedir "dança dia 19" faz o evento aparecer ao abrir o dia 19 (Manhã/Tarde/Noite por dia).
- **Proativo**: lembrete antes do compromisso, resumo da manhã (com aviso de conflito e sugestão de horário), prévia de amanhã à noite.
- **Com limites**: sem spam (cada aviso sai uma vez), horário de silêncio (padrão 00:00–06:00), `/pausar` e `/retomar`.
- **Código decide, modelo sugere**: data de hoje e fuso entram em todo pedido; o código valida datas, recusa passado e **não cria evento em conflito** sem confirmação.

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
| `LLM_PROVIDER` / `LLM_API_KEY` / `LLM_MODEL` / `LLM_BASE_URL` | `fake`, `openai` (qualquer API compatível) ou `anthropic` |
| `TELEGRAM_BOT_TOKEN` / `TELEGRAM_OWNER_ID` | bot do Telegram (defina o owner para só você usar) |
| `BRIEFING_TIME`, `REMINDER_MINUTES`, `EVENING_TIME`, `QUIET_START`, `QUIET_END` | quando avisar |
| `APP_TOKEN` | senha simples para a API/app |

## Deploy (Railway)
1. Crie o projeto a partir deste repositório e adicione o **Postgres**; o `DATABASE_URL` vem pronto.
2. Defina as variáveis acima (chaves só no painel, nunca no código). 
3. O `Procfile` sobe a API, o polling do Telegram e o agendador de lembretes num único processo.

## Testes
```bash
PYTHONPATH=. python -m pytest -q
```
27 testes: regras do dia, API, agente (com modelo simulado e APIs mockadas) e proatividade/Telegram.

## Estrutura
`app/rules.py` regras puras · `app/service.py` agenda · `app/agent/` ferramentas, laço, adaptadores de LLM, modo demo ·
`app/notifier.py` quando avisar · `app/telegram.py` bot em duas vias · `static/` PWA.
