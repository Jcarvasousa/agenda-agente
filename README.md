# Agenda com agente

App de organização pessoal (PWA para celular) com um **agente de IA** dentro: você agenda por texto ou voz
("adiciona dança dia 19 às 19h"), o agente **lembra sem ser chamado** e também agenda pelo **Telegram**.

## O que o agente faz
- **Agenda por conversa** (app ou Telegram): adicionar, listar, alterar, apagar, concluir e achar horários livres, usando *tool calling*.
- **Cada evento é de um dia específico**: pedir "dança dia 19" faz o evento aparecer ao abrir o dia 19 (Manhã/Tarde/Noite por dia).
- **Proativo, sem spam**: só **3 avisos por dia**, em horários fixos — manhã (06:20), tarde (13:00) e noite (18:00). Cada um lista as tarefas *daquele período* ainda não concluídas, avisa conflito de horário com sugestão, e o das 18:00 já adianta o que tem amanhã.
- **Tarefa passada é tarefa passada**: passar do horário não conclui nada (você confirma), e tarefas de dias anteriores nunca voltam em aviso. Aviso que perderia o horário (ex.: servidor fora do ar) não é enviado atrasado. Período sem nada pendente não gera mensagem.
- **Limites**: cada aviso sai uma única vez, silêncio de 00:00 às 06:00, `/pausar` e `/retomar`.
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
| `DB_SCHEMA` | opcional: guarda as tabelas num schema próprio, para dividir um Postgres com outro app (ex.: `agenda`) |
| `LLM_PROVIDER` / `LLM_API_KEY` / `LLM_MODEL` / `LLM_BASE_URL` | `fake`, `gemini` (camada gratuita), `openai` (qualquer API compatível) ou `anthropic` |
| `TELEGRAM_BOT_TOKEN` / `TELEGRAM_OWNER_ID` | bot do Telegram (defina o owner para só você usar) |
| `LLM_REASONING_EFFORT` | opcional: `low` deixa as respostas mais rápidas e gasta menos cota |
| `NOTIFY_MORNING`, `NOTIFY_AFTERNOON`, `NOTIFY_EVENING`, `NOTIFY_GRACE_MIN`, `QUIET_START`, `QUIET_END` | horários dos 3 avisos (padrão 06:20, 13:00, 18:00), tolerância de atraso em minutos e silêncio |
| `APP_TOKEN` | senha simples para a API/app |

## Deploy (Railway)
1. Crie o projeto a partir deste repositório e adicione o **Postgres**; o `DATABASE_URL` vem pronto.
2. Defina as variáveis acima (chaves só no painel, nunca no código). 
3. O `Procfile` sobe a API, o polling do Telegram e o agendador de lembretes num único processo.

## Testes
```bash
PYTHONPATH=. python -m pytest -q
```
32 testes: regras do dia, API, agente (com modelo simulado e APIs mockadas) e proatividade/Telegram.

## Estrutura
`app/rules.py` regras puras · `app/service.py` agenda · `app/agent/` ferramentas, laço, adaptadores de LLM, modo demo ·
`app/notifier.py` quando avisar · `app/telegram.py` bot em duas vias · `static/` PWA.
