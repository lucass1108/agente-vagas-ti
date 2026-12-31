import ast
import json
import os
from datetime import date
from pathlib import Path

import pytest

import radar_candidaturas as rc

try:
    import sincronizar_obsidian as so
except ImportError:
    # Script da ponte privada: existe no PC do Lucas, nao no repo publico (CI).
    so = None


def _apps_path(tmp_path):
    return tmp_path / "candidaturas.json"


def _estado_path(tmp_path):
    return tmp_path / "dados" / "radar_estado.json"


def _nota_path(tmp_path):
    return tmp_path / "Radar - Candidaturas.md"


class FakeIMAP:
    def __init__(self, messages):
        # messages: dict id(int/str) -> dict with header bytes and body bytes
        self.messages = {str(k): v for k, v in messages.items()}
        self.calls = []
        self.logged_in = False
        self.selected = None
        self.closed = False
        self.logged_out = False

    def login(self, user, password):
        self.calls.append(("login", user, password))
        self.logged_in = True
        return ("OK", [b"logged in"])

    def select(self, mailbox, readonly=False):
        self.calls.append(("select", mailbox, readonly))
        self.selected = (mailbox, readonly)
        return ("OK", [b"1"])

    def search(self, charset, *criteria):
        self.calls.append(("search", charset, *criteria))
        # simple implementation: return all ids; tests can override by subclass
        ids = b" ".join(k.encode() for k in sorted(self.messages.keys(), key=lambda x: int(x)))
        return ("OK", [ids] if ids else [b""])

    def fetch(self, msg_id, query):
        msg_id = msg_id.decode() if isinstance(msg_id, bytes) else str(msg_id)
        query_s = query.decode() if isinstance(query, bytes) else str(query)
        self.calls.append(("fetch", msg_id, query_s))
        msg = self.messages.get(str(msg_id))
        if not msg:
            return ("NO", [b"not found"])
        if "HEADER.FIELDS" in query_s.upper():
            payload = msg["header"]
        elif "BODY.PEEK[]" in query_s or "RFC822" in query_s.upper():
            payload = msg["body"]
        else:
            payload = msg.get("body", b"")
        return ("OK", [(f'{msg_id} ({query_s} {{{len(payload)}}}'.encode(), payload), b")"])

    def close(self):
        self.calls.append(("close",))
        self.closed = True

    def logout(self):
        self.calls.append(("logout",))
        self.logged_out = True
        return ("BYE", [b""])


def _mk_email(subject, from_, date_hdr="Mon, 30 Dec 2026 10:00:00 -0300", body_text="", body_html=None, message_id="<m1@example.com>"):
    from email.message import EmailMessage
    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = from_
    msg["Date"] = date_hdr
    msg["Message-ID"] = message_id
    if body_html and not body_text:
        msg.add_alternative(body_html, subtype="html")
    else:
        msg.set_content(body_text or "")
        if body_html:
            msg.add_alternative(body_html, subtype="html")
    raw = msg.as_bytes()
    # header-only bytes: use a simpler header message
    from email.message import Message
    h = Message()
    h["Subject"] = subject
    h["From"] = from_
    h["Date"] = date_hdr
    h["Message-ID"] = message_id
    return {"header": h.as_bytes(), "body": raw}


# -------------------- 1. dedup estrito --------------------

def test_dedup_urls_utm_mesmo_registro():
    apps = []
    a1 = {"vaga": "Estágio TI", "empresa": "ACME", "link": "https://acme.gupy.io/jobs/12345?utm_source=email", "status": "candidatado"}
    apps, acao1 = rc.mesclar_candidatura(apps, a1, hoje="2026-12-30")
    assert acao1 == "adicionado"
    a2 = {"vaga": "Estágio TI", "empresa": "ACME", "link": "https://acme.gupy.io/jobs/12345?utm_campaign=foo", "status": "em_analise"}
    apps, acao2 = rc.mesclar_candidatura(apps, a2, hoje="2026-12-31")
    assert acao2 == "atualizado"
    assert len(apps) == 1
    assert apps[0]["status"] == "em_analise"


def test_dedup_homepage_gupy_nao_funde_vagas_diferentes():
    apps = []
    apps, _ = rc.mesclar_candidatura(apps, {"vaga": "Estágio Dados", "empresa": "A", "link": "https://gupy.io/"}, hoje="2026-12-30")
    apps, _ = rc.mesclar_candidatura(apps, {"vaga": "Estágio Dev", "empresa": "B", "link": "https://gupy.io/"}, hoje="2026-12-30")
    assert len(apps) == 2


def test_dedup_vagas_generico_nao_funde():
    apps = []
    apps, _ = rc.mesclar_candidatura(apps, {"vaga": "Estágio Dados", "empresa": "A", "link": "https://empresa.gupy.io/vagas"}, hoje="2026-12-30")
    apps, _ = rc.mesclar_candidatura(apps, {"vaga": "Estágio Dev", "empresa": "B", "link": "https://empresa.gupy.io/vagas"}, hoje="2026-12-30")
    assert len(apps) == 2


def test_dedup_titulos_distintos_sem_link_nao_funde_por_substring():
    apps = []
    apps, _ = rc.mesclar_candidatura(apps, {"vaga": "Estagiário", "empresa": "ACME", "link": ""}, hoje="2026-12-30")
    apps, _ = rc.mesclar_candidatura(apps, {"vaga": "Estagiário em Python", "empresa": "ACME", "link": ""}, hoje="2026-12-30")
    assert len(apps) == 2


def test_dedup_mesma_empresa_vaga_equivalente_funde_por_chave_equivalencia():
    # Sem URL específica: a equivalência empresa+titulo normalizada faz o merge.
    apps = []
    apps, _ = rc.mesclar_candidatura(apps, {"vaga": "Estágio Python", "empresa": "ACME", "link": "https://empresa.gupy.io/vagas"}, hoje="2026-12-30")
    apps, acao = rc.mesclar_candidatura(apps, {"vaga": "Estagio   Python", "empresa": "ACME", "link": ""}, hoje="2026-12-30")
    assert acao == "atualizado"
    assert len(apps) == 1


def test_claro_2027_dedup_unico():
    apps = []
    apps, _ = rc.mesclar_candidatura(apps, {
        "vaga": "Programa de Estágio Claro 2027 - Tecnologia",
        "empresa": "Claro",
        "link": "https://vembrilharaqui.com.br/",
        "status": "candidatado",
    }, hoje="2026-12-30")
    apps, acao = rc.mesclar_candidatura(apps, {
        "vaga": "Estágio Claro 2027",
        "empresa": "Claro",
        "link": "https://app.eureca.me/programas/01a255a1-5d7f-7f76-9477-ed6d1f2a8ca2",
        "status": "em_analise",
    }, hoje="2026-12-30")
    assert acao == "atualizado"
    assert len([a for a in apps if rc.chave_candidatura(a) == "claro-estagio-2027"]) == 1
    assert apps[0]["status"] == "em_analise"


# -------------------- 2. progressão sem regressão --------------------

def test_merge_nao_regride_status_e_preserva_campos():
    apps = []
    base = {
        "vaga": "Estágio Dados", "empresa": "ACME", "link": "https://acme.gupy.io/jobs/1",
        "status": "entrevista", "etapa": "entrevista", "data_entrevista": "2027-01-10T10:00",
        "notas": "Enviei CV pela pagina de carreiras", "data_candidatura": "2026-12-15",
    }
    apps, _ = rc.mesclar_candidatura(apps, base, hoje="2026-12-30")
    # e-mail antigo de confirmação chega depois
    apps, acao = rc.mesclar_candidatura(apps, {
        "vaga": "Estágio Dados", "empresa": "ACME", "link": "https://acme.gupy.io/jobs/1",
        "status": "candidatado", "etapa": "inscricao", "ultimo_retorno": "Candidatura confirmada",
    }, hoje="2026-12-31")
    assert acao in {"atualizado", "sem_mudanca"}
    app = apps[0]
    assert app["status"] == "entrevista"
    assert app["etapa"] == "entrevista"
    assert app["data_entrevista"] == "2027-01-10T10:00"
    assert app["notas"] == "Enviei CV pela pagina de carreiras"
    assert app["data_candidatura"] == "2026-12-15"


def test_merge_avanco_para_entrevista_limpa_prazo_antigo():
    apps = []
    apps, _ = rc.mesclar_candidatura(apps, {
        "vaga": "Dev Jr", "empresa": "B", "link": "https://b.gupy.io/jobs/2",
        "status": "teste", "etapa": "teste", "prazo": "2027-01-05",
    }, hoje="2026-12-30")
    apps, acao = rc.mesclar_candidatura(apps, {
        "vaga": "Dev Jr", "empresa": "B", "link": "https://b.gupy.io/jobs/2",
        "status": "entrevista", "etapa": "entrevista", "data_entrevista": "2027-01-08T14:00",
    }, hoje="2026-12-31")
    assert acao == "atualizado"
    assert apps[0]["status"] == "entrevista"
    assert apps[0]["prazo"] == ""
    assert apps[0]["data_entrevista"] == "2027-01-08T14:00"


def test_merge_rejeitado_nao_regride_para_em_analise():
    apps = []
    apps, _ = rc.mesclar_candidatura(apps, {
        "vaga": "QA", "empresa": "C", "link": "https://c.gupy.io/jobs/3",
        "status": "rejeitado", "etapa": "reprovado",
    }, hoje="2026-12-30")
    apps, acao = rc.mesclar_candidatura(apps, {
        "vaga": "QA", "empresa": "C", "link": "https://c.gupy.io/jobs/3",
        "status": "em_analise", "etapa": "triagem",
    }, hoje="2026-12-31")
    assert apps[0]["status"] == "rejeitado"
    assert acao == "sem_mudanca"


def test_manual_pode_regredir_e_grava_atomicamente(tmp_path):
    apps_path = _apps_path(tmp_path)
    apps = []
    apps, _ = rc.mesclar_candidatura(apps, {
        "vaga": "Estágio", "empresa": "D", "link": "https://d.gupy.io/jobs/4",
        "status": "entrevista", "etapa": "entrevista",
    }, hoje="2026-12-30")
    rc.salvar_apps(apps, apps_path)
    app_id = apps[0]["id"]
    item = rc.atualizar_candidatura_manual(app_id, status="em_analise", apps_path=apps_path, permitir_regressao=True)
    assert item is not None
    assert item["status"] == "em_analise"
    # gravado
    recarregado = rc.carregar_apps(apps_path)
    assert recarregado[0]["status"] == "em_analise"
    # arquivo tmp/journal não sobrou
    assert not apps_path.with_suffix(".json.tmp").exists()
    assert not rc.funil_db_path(apps_path).with_name(rc.funil_db_path(apps_path).name + "-journal").exists()


# -------------------- 3. preservação --------------------

def test_preserva_notas_e_data_candidatura_e_historico_max_20(tmp_path):
    apps = []
    apps, _ = rc.mesclar_candidatura(apps, {
        "vaga": "Estágio", "empresa": "Beta Ficticia", "link": "https://beta.gupy.io/jobs/10",
        "status": "candidatado", "notas": "Enviei CV pelo portal ficticio", "data_candidatura": "2026-12-15",
    }, hoje="2026-12-15")
    # 25 atualizações
    for i in range(25):
        apps, _ = rc.mesclar_candidatura(apps, {
            "vaga": "Estágio", "empresa": "Beta Ficticia", "link": "https://beta.gupy.io/jobs/10",
            "status": "em_analise" if i % 2 == 0 else "teste",
            "ultimo_retorno": f"Retorno {i}",
            "prazo": f"2027-02-{(i % 20) + 1:02d}" if i % 2 == 1 else "",
        }, hoje=f"2027-01-{(i % 28) + 1:02d}")
    app = apps[0]
    assert app["notas"] == "Enviei CV pelo portal ficticio"
    assert app["data_candidatura"] == "2026-12-15"
    assert isinstance(app["historico"], list)
    assert len(app["historico"]) <= 20


# -------------------- 4. parser de e-mail --------------------

def test_parser_gupy_confirmacao():
    ev = rc.interpretar_email_candidatura(
        assunto="Recebemos sua candidatura para Estágio de TI - Python",
        corpo="Olá! Recebemos sua candidatura. Acompanhe em https://empresa.gupy.io/jobs/12345?utm_source=email",
        remetente="Gupy <no-reply@gupy.io>",
        data_email="Mon, 29 Dec 2026 10:00:00 -0300",
        hoje="2026-12-29",
    )
    assert ev is not None
    assert ev["status"] == "candidatado"
    assert ev["plataforma"] == "Gupy"
    assert "utm_source" not in ev["link"]
    assert ev["link"] == "https://empresa.gupy.io/jobs/12345"
    assert "empresa" in ev


def test_parser_gupy_teste_com_prazo():
    ev = rc.interpretar_email_candidatura(
        assunto="Sua candidatura na ACME: próxima etapa",
        corpo="Você foi convidado(a) para realizar o teste online de lógica. Faça o teste até 05/01/2027. <a href='https://acme.gupy.io/jobs/999?utm_source=email'>acessar</a>",
        remetente="Gupy <no-reply@gupy.io>",
        data_email="Mon, 28 Dec 2026 10:00:00 -0300",
        hoje="2026-12-28",
    )
    assert ev is not None
    assert ev["status"] == "teste"
    assert ev["etapa"] == "teste"
    assert ev["prazo"] == "2027-01-05"
    # empresa deve ser ACME (subdomínio/link ou assunto)
    assert "acme" in rc._norm(ev["empresa"])


def test_parser_entrevista_com_data_hora():
    ev = rc.interpretar_email_candidatura(
        assunto="Entrevista - Vaga Estágio TI",
        corpo="Olá! Sua entrevista está marcada para 04/01/2027 às 14:30. Compareça.",
        remetente="Recrutamento <rh@empresa.com>",
        data_email="Tue, 30 Dec 2026 09:00:00 -0300",
        hoje="2026-12-30",
    )
    assert ev is not None
    assert ev["status"] == "entrevista"
    assert ev["data_entrevista"] == "2027-01-04T14:30"


def test_parser_rejeicao_e_nao_falso_positivo():
    ev = rc.interpretar_email_candidatura(
        assunto="Atualização do processo seletivo",
        corpo="Agradecemos sua participação. Infelizmente não seguiremos com sua candidatura para esta vaga e contamos com você no banco de talentos.",
        remetente="Gupy <no-reply@gupy.io>",
        data_email="Tue, 30 Dec 2026 09:00:00 -0300",
        hoje="2026-12-30",
    )
    assert ev is not None
    assert ev["status"] == "rejeitado"
    assert ev["etapa"] == "reprovado"

    ev2 = rc.interpretar_email_candidatura(
        assunto="Não perca o prazo do seu teste!",
        corpo="Olá, você foi convidado(a) para o teste online. Não perca o prazo! Faça o teste até 06/01/2027. https://acme.gupy.io/jobs/55",
        remetente="Gupy <no-reply@gupy.io>",
        data_email="Tue, 30 Dec 2026 09:00:00 -0300",
        hoje="2026-12-30",
    )
    assert ev2 is not None
    assert ev2["status"] == "teste"
    assert ev2["status"] != "rejeitado"


def test_parser_claro_eureca():
    ev = rc.interpretar_email_candidatura(
        assunto="Programa de Estágio Claro 2027 — Inscrição confirmada",
        corpo="Sua inscrição no Programa de Estágio Claro 2027 foi confirmada. Acesse https://app.eureca.me/programas/01a255a1-5d7f-7f76-9477-ed6d1f2a8ca2",
        remetente="Eureca <noreply@eureca.me>",
        data_email="Mon, 29 Dec 2026 10:00:00 -0300",
        hoje="2026-12-29",
    )
    assert ev is not None
    assert ev["empresa"] == "Claro"
    assert rc.chave_candidatura(ev) == "claro-estagio-2027"

    ev2 = rc.interpretar_email_candidatura(
        assunto="Programa de Estágio Claro 2027 - próximo passo",
        corpo="Olá, convidamos você para o teste online do Programa de Estágio Claro 2027. Realize o teste até 14/01/2027.",
        remetente="Claro <nao-responda@claro.com.br>",
        data_email="Mon, 29 Dec 2026 10:00:00 -0300",
        hoje="2026-12-29",
    )
    assert ev2 is not None
    assert ev2["status"] == "teste"
    assert ev2["prazo"] == "2027-01-14"


def test_parser_newsletters_ignoradas():
    ev = rc.interpretar_email_candidatura(
        assunto="Vagas para você: oportunidades em TI",
        corpo="Veja novas vagas de estágio em TI para você.",
        remetente="Gupy <no-reply@gupy.io>",
        hoje="2026-12-30",
    )
    assert ev is None

    ev2 = rc.interpretar_email_candidatura(
        assunto="Alerta de vagas: novas oportunidades esta semana",
        corpo="Temos vagas novas para você.",
        remetente="Gupy <no-reply@gupy.io>",
        hoje="2026-12-30",
    )
    assert ev2 is None


def test_parser_virada_de_ano():
    assert rc.normalizar_data_iso("14/01", hoje="2026-12-31") == "2027-01-14"
    assert rc.normalizar_data_iso("28/12", hoje="2027-01-02") == "2027-12-28"
    # prazo no texto
    ev = rc.interpretar_email_candidatura(
        assunto="Teste online",
        corpo="Faça o teste até 14/01. Link: https://acme.gupy.io/jobs/77",
        remetente="Gupy <no-reply@gupy.io>",
        data_email="Wed, 31 Dec 2026 10:00:00 -0300",
        hoje="2026-12-31",
    )
    assert ev is not None
    assert ev["prazo"] == "2027-01-14"


# -------------------- 5. IMAP read-only --------------------

def test_imap_sem_senha_nao_chama_factory(monkeypatch):
    monkeypatch.delenv("EMAIL_PASSWORD", raising=False)
    called = {"n": 0}

    def factory():
        called["n"] += 1
        return FakeIMAP({})

    eventos, meta = rc.buscar_emails_radar_imap(email_password="", imap_factory=factory)
    assert eventos == []
    assert meta["imap_usado"] is False
    assert called["n"] == 0


def test_imap_readonly_fetch_peek_e_cache_uids(monkeypatch):
    monkeypatch.setenv("EMAIL_PASSWORD", "x")
    # 1: newsletter (Gupy sender but newsletter subject)  2: teste gupy relevante
    msg1 = _mk_email(
        subject="Vagas para você: oportunidades em TI",
        from_="Gupy <no-reply@gupy.io>",
        body_text="Veja vagas novas.",
        message_id="<news@gupy>",
    )
    msg2 = _mk_email(
        subject="Convite para teste online - Estágio TI",
        from_="Gupy <no-reply@gupy.io>",
        body_text="Você foi convidado(a) para realizar o teste online. Faça o teste até 05/01/2027. https://acme.gupy.io/jobs/999",
        message_id="<test@gupy>",
    )
    fake = FakeIMAP({"1": msg1, "2": msg2})

    eventos, meta = rc.buscar_emails_radar_imap(
        email_password="senha-app",
        imap_factory=lambda: fake,
        estado={"uids_vistos": []},
        hoje="2026-12-30",
    )

    # select readonly
    selects = [c for c in fake.calls if c[0] == "select"]
    assert selects and selects[0][1] == "INBOX"
    assert selects[0][2] is True

    # all fetches use BODY.PEEK
    fetches = [c for c in fake.calls if c[0] == "fetch"]
    assert fetches
    assert all("BODY.PEEK" in c[2].upper() for c in fetches)
    assert not any(("BODY[" in c[2].upper() and "BODY.PEEK" not in c[2].upper()) for c in fetches)
    # no store
    assert not any(c[0] == "store" for c in fake.calls)
    # logout called
    assert any(c[0] == "logout" for c in fake.calls)

    # body full fetched only for message 2
    body_fetches = [c for c in fetches if "HEADER.FIELDS" not in c[2].upper()]
    assert len(body_fetches) == 1
    assert body_fetches[0][1] == "2"

    assert len(eventos) == 1
    assert eventos[0]["status"] == "teste"
    assert eventos[0]["uid_ref"] == "seq:2"
    assert "seq:1" in meta["uids_vistos_novos"]
    assert "seq:2" in meta["uids_vistos_novos"]

    # segunda execução com uids vistos => não busca fetch nenhum
    fake2 = FakeIMAP({"1": msg1, "2": msg2})
    eventos2, meta2 = rc.buscar_emails_radar_imap(
        email_password="senha-app",
        imap_factory=lambda: fake2,
        estado={"uids_vistos": meta["uids_vistos_novos"]},
        hoje="2026-12-30",
    )
    fetches2 = [c for c in fake2.calls if c[0] == "fetch"]
    assert fetches2 == []
    assert meta2["processados"] == 0
    assert eventos2 == []


def test_imap_falha_conexao_nao_propaga(monkeypatch):
    monkeypatch.setenv("EMAIL_PASSWORD", "segredo123")

    def factory():
        raise OSError("timeout")

    eventos, meta = rc.buscar_emails_radar_imap(email_password="segredo123", imap_factory=factory)
    assert eventos == []
    assert meta["erro"]
    assert "segredo123" not in str(meta["erro"])


def test_imap_subject_rfc2047_decodificado():
    # assunto codificado RFC2047
    msg = _mk_email(
        subject="=?utf-8?b?Q29udml0ZSBwYXJhIHRlc3RlIG9ubGluZQ==?=",
        from_="Gupy <no-reply@gupy.io>",
        body_text="Você foi convidado para o teste online. Faça o teste até 05/01/2027. https://acme.gupy.io/jobs/999",
        message_id="<m2@gupy>",
    )
    fake = FakeIMAP({"1": msg})
    eventos, meta = rc.buscar_emails_radar_imap(email_password="x", imap_factory=lambda: fake, hoje="2026-12-30")
    assert len(eventos) == 1
    assert eventos[0]["status"] == "teste"


# -------------------- 6. alertas --------------------

def test_alertas_prazo_teste_faixas():
    base = {"id": "x1", "vaga": "Vaga", "empresa": "Emp", "status": "teste", "etapa": "teste", "link": "https://e.gupy.io/jobs/1"}
    a2 = rc.gerar_alertas([{**base, "prazo": "2027-01-03"}], hoje="2027-01-01")
    assert len(a2) == 1
    assert a2[0]["tipo"] == "teste" and a2[0]["faixa"] == "3d" and a2[0]["severidade"] == "alto"

    a1 = rc.gerar_alertas([{**base, "prazo": "2027-01-02"}], hoje="2027-01-01")
    assert a1[0]["faixa"] == "1d" and a1[0]["severidade"] == "critico"

    a0 = rc.gerar_alertas([{**base, "prazo": "2027-01-01"}], hoje="2027-01-01")
    assert a0[0]["faixa"] == "hoje" and a0[0]["severidade"] == "critico"

    av = rc.gerar_alertas([{**base, "prazo": "2026-12-31"}], hoje="2027-01-01")
    assert av[0]["faixa"] == "vencido"

    a10 = rc.gerar_alertas([{**base, "prazo": "2026-12-22"}], hoje="2027-01-01")
    assert a10 == []

    # 20 dias para candidatado => sem alerta
    a20 = rc.gerar_alertas([{**base, "status": "candidatado", "etapa": "inscricao", "prazo": "2027-01-21"}], hoje="2027-01-01")
    assert a20 == []


def test_alerta_claro_15d_para_nao_candidatado():
    apps = [{"id": "claro", "vaga": "Programa de Estágio Claro 2027", "empresa": "Claro", "status": "nao_candidatado", "etapa": "inscricao", "prazo": "2027-01-14", "link": rc.CLARO_2027["link"]}]
    alertas = rc.gerar_alertas(apps, hoje="2026-12-31")
    assert len(alertas) == 1
    assert alertas[0]["faixa"] == "15d"


def test_alerta_entrevista_amanha_prioridade_sem_duplicar_prazo():
    app = {
        "id": "e1", "vaga": "Estágio", "empresa": "X", "status": "entrevista", "etapa": "entrevista",
        "data_entrevista": "2027-01-02T14:00", "prazo": "2027-01-02", "link": "https://x.gupy.io/jobs/1",
    }
    alertas = rc.gerar_alertas([app], hoje="2027-01-01")
    assert len(alertas) == 1
    assert alertas[0]["tipo"] == "entrevista"
    assert alertas[0]["faixa"] == "1d"
    assert alertas[0]["severidade"] == "critico"


def test_alertas_nao_geram_para_rejeitado_ou_aprovado():
    apps = [
        {"id": "r1", "vaga": "A", "empresa": "E", "status": "rejeitado", "etapa": "reprovado", "prazo": "2027-01-01"},
        {"id": "r2", "vaga": "B", "empresa": "E", "status": "aprovado", "etapa": "contratado", "prazo": "2027-01-01"},
    ]
    assert rc.gerar_alertas(apps, hoje="2027-01-01") == []


def test_alertas_escalonamento_por_faixa():
    app = {"id": "t1", "vaga": "Vaga", "empresa": "Emp", "status": "teste", "etapa": "teste", "prazo": "2027-01-06", "link": ""}
    a7 = rc.gerar_alertas([app], hoje="2027-01-01")  # 5 dias -> 7d
    assert a7[0]["faixa"] == "7d"
    estado = {"alertas_emitidos": {a7[0]["chave"]: "2027-01-01T00:00:00"}}
    # mesmo faixa não repete
    assert rc.filtrar_alertas_novos(a7, estado) == []
    # quando aproxima para 3d, chave muda
    a3 = rc.gerar_alertas([{**app, "prazo": "2027-01-04"}], hoje="2027-01-01")  # 3 dias -> 3d
    assert a3[0]["faixa"] == "3d"
    novos = rc.filtrar_alertas_novos(a3, estado)
    assert len(novos) == 1
    assert novos[0]["faixa"] == "3d"


# -------------------- 7. executar_ciclo --------------------

def test_executar_ciclo_idempotente_e_envio_externo(tmp_path):
    apps_path = _apps_path(tmp_path)
    estado_path = _estado_path(tmp_path)
    nota_path = _nota_path(tmp_path)

    # Item local preexistente fictício (simula candidatura manual anterior)
    apps_iniciais = [
        {
            "vaga": "Estágio em TI Fictício",
            "empresa": "Zeta Ficticia",
            "link": "https://zeta.example.com/vagas/estagio-ti-001",
            "data_candidatura": "2026-12-15",
            "status": "candidatado",
            "origem": "manual",
            "score": 0,
            "notas": "Enviei CV pelo portal",
        }
    ]
    rc.salvar_apps(apps_iniciais, apps_path)

    # JSON da Muse
    muse_json = tmp_path / "radar_candidaturas_muse.json"
    muse_json.write_text(json.dumps({
        "meta_gupy": 17,
        "candidaturas": [
            {
                "empresa": "ACME", "vaga": "Estágio Python", "status": "teste", "etapa": "teste",
                "link": "https://acme.gupy.io/jobs/12345", "prazo": "2027-01-05", "origem": "gupy-email",
            },
            {
                "empresa": "Claro", "vaga": "Programa de Estágio Claro 2027 - Trilha Tech", "status": "candidatado",
                "link": "https://vembrilharaqui.com.br/", "prazo": "2027-01-14", "origem": "muse",
            }
        ]
    }, ensure_ascii=False), encoding="utf-8")

    r1 = rc.executar_ciclo(
        apps_path=apps_path,
        estado_path=estado_path,
        nota_path=nota_path,
        fontes_json=[muse_json],
        usar_imap=False,
        enviar_alertas=False,
        hoje="2026-12-31",
    )
    assert r1["ok"] is True
    assert r1["meta_gupy"] == 17
    assert str(muse_json) in r1["importados_json"]
    assert muse_json.exists()  # não apagou

    apps1 = rc.carregar_apps(apps_path)
    # Item local preexistente preservado
    zetas = [a for a in apps1 if "zeta" in rc._norm(a.get("empresa"))]
    assert len(zetas) == 1
    assert zetas[0]["notas"] == "Enviei CV pelo portal"
    assert zetas[0]["data_candidatura"] == "2026-12-15"
    # Claro único
    claros = [a for a in apps1 if rc.chave_candidatura(a) == "claro-estagio-2027"]
    assert len(claros) == 1
    # ACME presente
    acmes = [a for a in apps1 if "acme" in rc._norm(a.get("empresa"))]
    assert len(acmes) == 1
    # artefatos
    assert nota_path.exists()
    db_path = rc.funil_db_path(apps_path)
    assert db_path.exists()
    assert not apps_path.exists(), "funil persistido apenas no SQLite (sem JSON paralelo)"
    assert estado_path.exists()

    mtime1 = db_path.stat().st_mtime_ns
    mtime_nota1 = nota_path.stat().st_mtime_ns

    r2 = rc.executar_ciclo(
        apps_path=apps_path,
        estado_path=estado_path,
        nota_path=nota_path,
        fontes_json=[muse_json],
        usar_imap=False,
        enviar_alertas=False,
        hoje="2026-12-31",
    )
    assert r2["adicionados"] == 0
    assert r2["atualizados"] == 0
    assert r2["nota_atualizada"] is False
    assert db_path.stat().st_mtime_ns == mtime1
    assert nota_path.stat().st_mtime_ns == mtime_nota1
    apps2 = rc.carregar_apps(apps_path)
    assert len(apps2) == len(apps1)

    # envio externo: falha não marca
    chamadas = {"n": 0, "msgs": []}

    def enviador_fail(assunto, texto, html=None):
        chamadas["n"] += 1
        raise RuntimeError("falhou")

    r3 = rc.executar_ciclo(
        apps_path=apps_path,
        estado_path=estado_path,
        nota_path=nota_path,
        fontes_json=[muse_json],
        usar_imap=False,
        enviar_alertas=True,
        enviador_alertas=enviador_fail,
        hoje="2026-12-31",
    )
    assert r3["enviado_externo"] is False
    assert len(r3["alertas_novos"]) > 0
    estado = rc.carregar_estado(estado_path)
    assert estado.get("alertas_emitidos", {}) == {}

    # sucesso envia 1 vez e marca
    def enviador_ok(assunto, texto, html=None):
        chamadas["msgs"].append((assunto, texto, html))
        return True

    r4 = rc.executar_ciclo(
        apps_path=apps_path,
        estado_path=estado_path,
        nota_path=nota_path,
        fontes_json=[muse_json],
        usar_imap=False,
        enviar_alertas=True,
        enviador_alertas=enviador_ok,
        hoje="2026-12-31",
    )
    assert r4["enviado_externo"] is True
    assert len(chamadas["msgs"]) == 1
    estado2 = rc.carregar_estado(estado_path)
    assert len(estado2.get("alertas_emitidos", {})) >= 1

    r5 = rc.executar_ciclo(
        apps_path=apps_path,
        estado_path=estado_path,
        nota_path=nota_path,
        fontes_json=[muse_json],
        usar_imap=False,
        enviar_alertas=True,
        enviador_alertas=enviador_ok,
        hoje="2026-12-31",
    )
    assert len(chamadas["msgs"]) == 1  # não reenviou
    assert r5["enviado_externo"] is False or len(r5["alertas_novos"]) == 0


# -------------------- 8. markdown seguro --------------------

def test_markdown_seguro_e_contem_secoes():
    apps = [
        {"vaga": "Estágio Python", "empresa": "ACME", "status": "teste", "etapa": "teste", "prazo": "2027-01-05", "link": "https://acme.gupy.io/jobs/1", "plataforma": "Gupy"},
    ]
    md = rc.renderizar_markdown_radar(apps, hoje="2026-12-31", meta_gupy=17)
    if so is not None:
        assert so.motivo_segredo_conteudo(md) is None
    # Checagem portatil (vale tambem no CI publico, sem depender do script da ponte)
    assert "EMAIL_PASSWORD=" not in md
    assert "TOKEN=" not in md
    assert "Modo admin (chave:" not in md
    assert "Claro 2027" in md or "Claro" in md
    assert "14/01/2027" in md
    assert "jul/2028" in md
    assert "dez/2028" in md
    assert "Gupy" in md
    assert "17" in md


# -------------------- 9. manual/main --------------------

def test_atualizar_manual_e_main_cli(tmp_path, monkeypatch, capsys):
    apps_path = _apps_path(tmp_path)
    estado_path = _estado_path(tmp_path)
    nota_path = _nota_path(tmp_path)
    # monkeypatch paths do módulo
    monkeypatch.setattr(rc, "ESTADO_FILE", estado_path)
    monkeypatch.setattr(rc, "NOTA_FILE", nota_path)
    monkeypatch.setattr(rc, "IMPORT_JSON_LOCAL", tmp_path / "dados" / "radar_import.json")
    monkeypatch.setattr(rc, "fontes_json_padrao", lambda: [])
    monkeypatch.setenv("EMAIL_PASSWORD", "")
    monkeypatch.setenv("VAULT_PATH", str(tmp_path))

    apps = [{"vaga": "Estágio", "empresa": "X", "link": "https://x.gupy.io/jobs/9", "status": "candidatado", "etapa": "inscricao"}]
    apps, _ = rc.mesclar_candidatura(apps, apps[0], hoje="2026-12-30")
    rc.salvar_apps(apps, apps_path)

    # atualiza manual
    item = rc.atualizar_candidatura_manual(apps[0]["id"], status="entrevista", data_entrevista="2027-01-10T10:00", apps_path=apps_path)
    assert item["status"] == "entrevista"
    assert item["data_entrevista"] == "2027-01-10T10:00"

    # listar
    # main usa caminho_candidaturas() que depende de VAULT_PATH/_pasta_vault; nosso conftest/monkeypatch já isolou
    # mas garantir que carrega do apps_path do vault
    # salva no caminho que main vai ler
    rc.salvar_apps(rc.carregar_apps(apps_path), _apps_path(tmp_path))
    rc_argv_listar = ["--listar"]
    code = rc.main(rc_argv_listar)
    out = capsys.readouterr().out
    assert code == 0
    assert "X" in out or "Estágio" in out

    # ciclo automatico
    # garantir que main ciclo use paths isolados via monkeypatch de NOTA_FILE/ESTADO_FILE já feito e fontes vazias
    # main chama executar_ciclo sem paths explícitos, então usa defaults do módulo (monkeypatched)
    # também precisamos que caminho_candidaturas use VAULT_PATH/tmp_path
    # criar candidaturas no caminho do vault
    rc.salvar_apps(rc.carregar_apps(apps_path), _apps_path(tmp_path))
    code2 = rc.main(["--ciclo-automatico"])
    out2 = capsys.readouterr().out
    assert code2 == 0
    assert "Radar:" in out2
    assert "Gupy" in out2


# -------------------- extras: contrato/segurança --------------------

def test_url_especifica_regras():
    assert rc._url_especifica_vaga("https://www.gupy.io/") is False
    assert rc._url_especifica_vaga("https://portal.gupy.io/") is False
    assert rc._url_especifica_vaga("https://empresa.gupy.io/vagas") is False
    assert rc._url_especifica_vaga("https://vembrilharaqui.com.br/") is False
    assert rc._url_especifica_vaga("https://empresa.gupy.io/jobs/12345") is True
    assert rc._url_especifica_vaga("https://portal.gupy.io/job/abc-def") is True
    assert rc._url_especifica_vaga("https://app.eureca.me/programas/01a255a1-5d7f-7f76-9477-ed6d1f2a8ca2") is True
    assert rc._url_especifica_vaga("https://www.linkedin.com/jobs/view/123456/") is True


def test_sem_import_vagas_agent_ou_streamlit():
    src = Path(rc.__file__).read_text(encoding="utf-8")
    tree = ast.parse(src)
    mods = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.Import):
            for a in n.names:
                mods.add(a.name.split(".")[0])
        if isinstance(n, ast.ImportFrom):
            mods.add((n.module or "").split(".")[0])
    assert "vagas_agent" not in mods
    assert "streamlit" not in mods
    assert "requests" not in mods


def test_export_csv_json():
    apps = [{"id": "1", "vaga": "Estágio", "empresa": "ACME", "status": "candidatado", "etapa": "inscricao", "prazo": "2027-01-05", "data_entrevista": "", "ultimo_retorno": "ok", "proximo_passo": "aguardar", "data_candidatura": "2026-12-31", "plataforma": "Gupy", "link": "https://acme.gupy.io/jobs/1", "notas": "n"}]
    js = rc.exportar_json_candidaturas(apps)
    data = json.loads(js)
    assert data[0]["empresa"] == "ACME"
    csv_txt = rc.exportar_csv_candidaturas(apps)
    assert csv_txt.splitlines()[0].startswith("id;vaga;empresa;")
    assert "ACME" in csv_txt


def test_renderizar_html_escapa_script():
    alertas = [{"mensagem": "<script>alert(1)</script> XSS", "severidade": "critico"}]
    html = rc.renderizar_html_radar(alertas, resumo={"ativas": 1, "gupy_identificadas": 2, "meta_gupy": 17, "claro": None})
    assert "<script>" not in html
    assert "&lt;script&gt;" in html
    assert "Radar" in html


# -------------------- cobertura adicional --------------------

def test_normalizar_status_basicos():
    assert rc.normalizar_status("Em análise") == "em_analise"
    assert rc.normalizar_status("analise") == "em_analise"
    assert rc.normalizar_status("Teste") == "teste"
    assert rc.normalizar_status("avaliação") == "teste"
    assert rc.normalizar_status("Entrevista") == "entrevista"
    assert rc.normalizar_status("Proposta") == "proposta"
    assert rc.normalizar_status("oferta") == "proposta"
    assert rc.normalizar_status("Reprovado") == "rejeitado"
    assert rc.normalizar_status("não selecionado") == "rejeitado"
    assert rc.normalizar_status("Aprovado") == "aprovado"
    assert rc.normalizar_status("Contratado") == "aprovado"
    assert rc.normalizar_status("Não candidatado") == "nao_candidatado"
    assert rc.normalizar_status("pendente") == "nao_candidatado"
    assert rc.normalizar_status("Candidatado") == "candidatado"
    assert rc.normalizar_status("inscrito") == "candidatado"
    assert rc.normalizar_status("") == ""


def test_normalizar_data_iso_formatos():
    assert rc.normalizar_data_iso("2027-01-05") == "2027-01-05"
    assert rc.normalizar_data_iso("2027-01-05T10:30:00") == "2027-01-05"
    assert rc.normalizar_data_iso("05/01/2027") == "2027-01-05"
    assert rc.normalizar_data_iso("5/1/2027") == "2027-01-05"
    assert rc.normalizar_data_iso("05/01/27") == "2027-01-05"
    assert rc.normalizar_data_iso("14 de janeiro de 2027", hoje="2026-12-31") == "2027-01-14"
    assert rc.normalizar_data_iso("14 de jan", hoje="2026-12-31") == "2027-01-14"
    assert rc.normalizar_data_iso("31/02/2027") == ""
    assert rc.normalizar_data_iso("") == ""


def test_chave_candidatura_url_especifica_portal_gupy():
    # portal.gupy.io/ é home
    c = rc.chave_candidatura({"vaga": "X", "empresa": "Y", "link": "https://portal.gupy.io/"})
    assert c != "url:https://portal.gupy.io"
    assert c.startswith("eq:")


def test_seed_claro_2027_idempotente():
    apps = []
    apps, acao = rc.seed_claro_2027(apps, hoje="2026-12-31")
    assert acao == "adicionado"
    assert len(apps) == 1
    apps, acao2 = rc.seed_claro_2027(apps, hoje="2026-12-31")
    assert acao2 == "sem_mudanca"
    assert len(apps) == 1


def test_mesclar_candidatura_sem_mudanca_nao_altera_data(tmp_path):
    apps = []
    apps, _ = rc.mesclar_candidatura(apps, {"vaga": "V", "empresa": "E", "link": "https://e.gupy.io/jobs/1", "status": "candidatado"}, hoje="2026-12-01")
    dt1 = apps[0]["data_atualizacao"]
    apps, acao = rc.mesclar_candidatura(apps, {"vaga": "V", "empresa": "E", "link": "https://e.gupy.io/jobs/1", "status": "candidatado"}, hoje="2026-12-31")
    assert acao == "sem_mudanca"
    assert apps[0]["data_atualizacao"] == dt1


def test_atualizar_manual_limpa_prazo(tmp_path):
    apps_path = _apps_path(tmp_path)
    apps = []
    apps, _ = rc.mesclar_candidatura(apps, {"vaga": "V", "empresa": "E", "link": "https://e.gupy.io/jobs/2", "status": "teste", "prazo": "2027-01-05"}, hoje="2026-12-30")
    rc.salvar_apps(apps, apps_path)
    item = rc.atualizar_candidatura_manual(apps[0]["id"], prazo="", apps_path=apps_path)
    assert item["prazo"] == ""


def test_importar_de_json_formatos(tmp_path):
    p = tmp_path / "a.json"
    p.write_text(json.dumps({"candidaturas": [{"company": "X", "titulo": "Dev", "url": "https://x.gupy.io/jobs/1", "status": "em_analise"}], "meta_gupy": 17}), encoding="utf-8")
    itens, meta = rc.importar_de_json(p, hoje="2026-12-31")
    assert meta["lido"] is True
    assert meta["meta_gupy"] == 17
    assert len(itens) == 1
    assert itens[0]["vaga"] == "Dev"
    assert itens[0]["empresa"] == "X"


def test_importar_de_json_invalido(tmp_path):
    p = tmp_path / "bad.json"
    p.write_text("{", encoding="utf-8")
    itens, meta = rc.importar_de_json(p)
    assert itens == []
    assert meta["lido"] is False
    assert meta["erro"]


def test_ciclo_sem_fontes_sem_imap_nao_toca_fora(tmp_path):
    apps_path = _apps_path(tmp_path)
    estado_path = _estado_path(tmp_path)
    nota_path = _nota_path(tmp_path)
    r = rc.executar_ciclo(apps_path=apps_path, estado_path=estado_path, nota_path=nota_path, fontes_json=[], usar_imap=False, enviar_alertas=False, hoje="2026-12-31")
    assert r["ok"] is True
    assert rc.funil_db_path(apps_path).exists()
    assert nota_path.exists()
    assert estado_path.exists()


def test_main_json(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(rc, "ESTADO_FILE", _estado_path(tmp_path))
    monkeypatch.setattr(rc, "NOTA_FILE", _nota_path(tmp_path))
    monkeypatch.setattr(rc, "IMPORT_JSON_LOCAL", tmp_path / "dados" / "radar_import.json")
    monkeypatch.setattr(rc, "fontes_json_padrao", lambda: [])
    monkeypatch.setenv("EMAIL_PASSWORD", "")
    monkeypatch.setenv("VAULT_PATH", str(tmp_path))
    code = rc.main(["--radar", "--json"])
    out = capsys.readouterr().out
    assert code == 0
    data = json.loads(out)
    assert data["ok"] is True


def test_renderizar_markdown_sem_alertas():
    md = rc.renderizar_markdown_radar([], alertas=[], hoje="2026-12-31", meta_gupy=17)
    assert "Sem alertas urgentes" in md
    assert "Atualizado em 31/12/2026" in md
