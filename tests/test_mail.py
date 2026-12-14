"""E-mail -> proposta -> aprovação no Telegram. Nada é criado sem o 'sim'."""
import json
from datetime import date, datetime
from zoneinfo import ZoneInfo

from app import mailbox, service
from app.agent.llm import LLMReply
from app.config import Settings
from app.models import MailItem

NOW = datetime(2026, 12, 12, 21, 0, tzinfo=ZoneInfo("America/Sao_Paulo"))
CFG = Settings(database_url="sqlite://", gmail_user="a@gmail.com", gmail_app_password="x")


class L:
    def __init__(self, text): self.text = text; self.calls = 0
    def complete(self, system, messages, tools):
        self.calls += 1
        return LLMReply(text=self.text)


def mails(*items):
    return lambda u, p: [dict(id=i, subject=s, **{"from": "rh@x.com"}, text=t) for i, s, t in items]


def test_parse_proposal_valida_e_descarta():
    t = date(2026, 12, 12)
    ok = mailbox.parse_proposal('ok {"title":"Entrevista Blip","day":"2026-12-17","start":"14:00","end":null,"emoji":"💼"}', t)
    assert ok["day"] == "2026-12-17" and ok["start"] == "14:00" and ok["end"] is None
    assert mailbox.parse_proposal('{"none": true}', t) is None
    assert mailbox.parse_proposal('{"title":"x","day":"2026-12-01"}', t) is None      # passado
    assert mailbox.parse_proposal("lixo", t) is None
    assert mailbox.parse_proposal('{"title":"x","day":"2026-12-20","start":"10:00","end":"09:00"}', t)["end"] is None


def test_scan_so_propoe_e_so_cria_depois_do_sim(db):
    llm = L('{"title":"Entrevista Blip","day":"2026-12-17","start":"14:00","end":null,"emoji":"💼"}')
    fetch = mails(("<1>", "Convite para entrevista", "Quinta 17/12 às 14h"), ("<2>", "Promoção imperdível", "compre já"))
    assert mailbox.scan(db, llm, CFG, NOW, fetch=fetch) == 1
    assert llm.calls == 1                                   # e-mail sem palavra-chave nem chega ao modelo
    assert service.events_of_day(db, date(2026, 12, 17)) == []   # nada criado ainda
    sent = []
    assert mailbox.dispatch_next(db, lambda c, t: sent.append(t), 1) is True
    assert "Entrevista Blip" in sent[0] and "17/12" in sent[0]
    assert mailbox.dispatch_next(db, lambda c, t: sent.append(t), 1) is False   # uma por vez
    assert mailbox.answer(db, "talvez", NOW) is None        # só sim/não resolve
    assert "Pronto" in mailbox.answer(db, "Sim", NOW)
    evs = service.events_of_day(db, date(2026, 12, 17))
    assert [(e.title, e.source) for e in evs] == [("Entrevista Blip", "email")]
    assert mailbox.scan(db, llm, CFG, NOW, fetch=fetch) == 0     # e-mail já visto não volta


def test_nao_ignora_e_sem_credencial_nao_faz_nada(db):
    llm = L('{"title":"Prazo","day":"2026-12-20","start":null,"end":null,"emoji":"⏰"}')
    mailbox.scan(db, llm, CFG, NOW, fetch=mails(("<9>", "Prazo do teste", "até dia 20/12")))
    mailbox.dispatch_next(db, lambda c, t: None, 1)
    assert mailbox.answer(db, "não", NOW).startswith("Ok")
    assert service.events_of_day(db, date(2026, 12, 20)) == []
    assert mailbox.scan(db, llm, Settings(database_url="sqlite://"), NOW, fetch=mails(("<8>", "x", "y"))) == 0


def test_email_so_html_e_ingresso_viram_proposta(db):
    from email.message import EmailMessage
    msg = EmailMessage()
    msg["Subject"] = "Sua compra foi concluída"
    msg.set_content("x")
    msg.clear_content()
    msg.add_alternative("<html><style>p{}</style><body><p>Vingadores: Doutor Destino</p>"
                        "<p>Cine Araújo</p><p>20/12/2026 às 19:00</p><p>Ingressos: 2</p></body></html>", subtype="html")
    text = mailbox._body(msg)
    assert "Vingadores: Doutor Destino" in text and "19:00" in text and "<p>" not in text
    llm = L('{"title":"Vingadores: Doutor Destino (cinema)","day":"2026-12-20","start":"19:00","end":null,"emoji":"🎬"}')
    assert mailbox.scan(db, llm, CFG, NOW, fetch=mails(("<c1>", "Sua compra foi concluída", text))) == 1
    sent = []
    mailbox.dispatch_next(db, lambda c, t: sent.append(t), 1)
    assert "Doutor Destino" in sent[0] and "20/12" in sent[0] and "19:00" in sent[0]


def test_email_ignorado_por_regra_antiga_e_reavaliado_uma_vez(db):
    db.add(MailItem(message_id="<old>", subject="Ingressos", status="ignored", proposal=""))
    db.commit()
    llm = L('{"title":"Cinema","day":"2026-12-20","start":"19:00","end":null,"emoji":"🎬"}')
    fetch = mails(("<old>", "Ingressos", "Sessão 20/12 às 19:00"))
    assert mailbox.scan(db, llm, CFG, NOW, fetch=fetch) == 1
    assert db.get(MailItem, "<old>").status == "pending"
    assert mailbox.scan(db, llm, CFG, NOW, fetch=fetch) == 0 and llm.calls == 1   # não reavalia de novo


def test_scan_limita_chamadas_ao_modelo_e_para_se_ele_cair(db):
    llm = L('{"none": true}')
    many = mails(*[(f"<m{i}>", f"Prazo {i}", "até dia 20/12") for i in range(10)])
    mailbox.scan(db, llm, CFG, NOW, fetch=many)
    assert llm.calls == mailbox.MAX_LLM_PER_SCAN              # o resto espera a próxima rodada
    mailbox.scan(db, llm, CFG, NOW, fetch=many)
    assert llm.calls == 10                                    # e termina na rodada seguinte

    class Down:
        calls = 0
        def complete(self, *a):
            Down.calls += 1
            raise RuntimeError("fora do ar")
    mailbox.scan(db, Down(), CFG, NOW, fetch=mails(("<x1>", "Prazo A", "dia 20/12"), ("<x2>", "Prazo B", "dia 21/12"),
                                                   ("<x3>", "Prazo C", "dia 22/12")))
    assert Down.calls == 2 and db.get(MailItem, "<x1>") is None   # 2 erros seguidos: para e não grava nada


def test_relevancia_propaganda_nao_gasta_modelo_e_forte_vem_primeiro(db):
    assert mailbox.relevance("Corre! Ofertas por tempo limitado!", "só hoje às 23:59, desconto de 50%") == 0
    assert mailbox.relevance("Newsletter", "Cancelar inscrição | 10:00") == 0       # rodapé não conta como "inscrição"
    assert mailbox.relevance("Sua compra foi concluída", "Ingressos: 2 — 20/12/2026 às 19:00 (Promoção meia)") == 2
    assert mailbox.relevance("Alinhamento", "Podemos falar às 15:30?") == 1
    llm = L('{"none": true}')
    fetch = mails(("<p1>", "Corre! Ofertas!", "desconto às 10:00"), ("<f1>", "Ingresso cinema", "sessão 20/12"))
    mailbox.scan(db, llm, CFG, NOW, fetch=fetch)
    assert llm.calls == 1 and db.get(MailItem, "<p1>").status == "ignored"


def test_excerpt_inclui_data_que_esta_longe_do_comeco():
    longo = "Olá " + "x " * 2000 + " Sessão: 20/12/2026 às 19:00 Cine Araújo " + "y " * 500
    ex = mailbox.excerpt(longo)
    assert "20/12/2026" in ex and "19:00" in ex and len(ex) <= 2500
    assert mailbox.excerpt("curto 20/12") == "curto 20/12"


def test_prompt_informa_data_de_recebimento_para_datas_relativas(db):
    seen = []

    class Spy:
        calls = 0
        def complete(self, system, messages, tools):
            seen.append((system, messages[0]["content"]))
            from app.agent.llm import LLMReply
            return LLMReply(text='{"none": true}', tool_calls=[])

    m = {"id": "<r1>", "subject": "Hoje é o último dia da avaliação", "from": "x", "date": "2026-12-08",
         "text": "Prazo: hoje, 08/12, é o último dia para concluir a 2ª fase"}
    mailbox.scan(db, Spy(), CFG, NOW, fetch=lambda *a: [m])
    assert "recebido em: 2026-12-08" in seen[0][1] and "DATA DE RECEBIMENTO" in seen[0][0]
