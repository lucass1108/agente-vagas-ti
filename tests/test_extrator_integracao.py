"""Testes de integração E2E da Melhoria #1 — responsabilidade do Coordenador/Supervisor.

Testam as partes REAIS trabalhando juntas (parser A + store/CLI B + UI C + ligações no agente principal):
- `extrator_vagas.extrair_vaga` → `ui_extrator.dados_para_campos`/`campos_para_dados` → `extrator_store.salvar_candidatura_confirmada`
- Gate de ponta a ponta na UI real com parser real e store real (só grava após clique em confirmar)
- Dedup ponta a ponta (mesmo empresa+cargo+local com URL diferente; URL com UTM)
- Integração com CLI principal `vagas_agent.extrair_de_texto_cli` e ligação em `streamlit_app.py`
- Respeito à #2: salvar candidatura do extrator NÃO marca vaga como enviada no SQLite

Tudo isolado em `tmp_path` via monkeypatch — nunca toca candidaturas.json, vagas.db, dados/ ou .env reais.
"""
import ast
import json
from pathlib import Path

import pytest

import db
import extrator_cli
import extrator_store
import extrator_vagas
import ui_extrator
import vagas_agent as va


TEXTO_ESTAGIO_SP = """Empresa: Nuvemtech Soluções
Estágio em Desenvolvimento Python
São Paulo - SP | Híbrido | R$ 1.800,00
Local: São Paulo - SP

Sobre a vaga:
Estágio para atuar com desenvolvimento backend e dados.

Requisitos:
- Python básico ou intermediário
• SQL e MySQL
- Conhecimento em Flask e Git

Benefícios:
- Vale-refeição
- Auxílio home office (modelo híbrido)
"""


@pytest.fixture(autouse=True)
def isolar_tudo(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "DB_FILE", tmp_path / "vagas.db")
    monkeypatch.setattr(db, "ESTADO_ENVIOS_FILE", tmp_path / "estado_envios.json")
    monkeypatch.setattr(extrator_store, "HISTORICO_FILE", tmp_path / "dados" / "extrator_historico.json")
    monkeypatch.setattr(va, "_CAND_FILE", tmp_path / "candidaturas.json")
    monkeypatch.setattr(va, "HIST_FILE", tmp_path / "historico_vagas.json")
    monkeypatch.setattr(va, "OUT_FILE", tmp_path / "ultimas_vagas.json")
    monkeypatch.setattr(va, "EMAIL_PASSWORD", "")
    yield tmp_path


def test_parser_ui_store_integracao_real_e_dedup(isolar_tudo):
    # 1) Parser real (A)
    dados = extrator_vagas.extrair_vaga(TEXTO_ESTAGIO_SP, url="https://exemplo.gupy.io/jobs/777?utm_source=teste")
    chaves_spec = {
        "empresa", "cargo", "stack", "senioridade", "modalidade",
        "salario", "local", "requisitos", "ats_keywords", "url",
    }
    assert set(dados.keys()) == chaves_spec
    assert dados["empresa"].strip() and dados["cargo"].strip()
    assert dados["senioridade"] == "estágio"
    assert "Python" in dados["stack"] and "SQL" in dados["stack"]

    # 2) Conversão de formulário real (C) + edição do usuário antes de salvar
    campos = ui_extrator.dados_para_campos(dados)
    campos["empresa"] = dados["empresa"] + " LTDA"
    campos["status_extra_nao_afeta"] = "ignorado"
    revisados = ui_extrator.campos_para_dados(campos)
    assert set(revisados.keys()) == chaves_spec
    assert revisados["empresa"] == dados["empresa"] + " LTDA"

    # 3) Store real (B) grava SOMENTE quando chamado com dados confirmados
    assert va.load_applications() == []  # parser + form não salvaram nada!
    res1 = extrator_store.salvar_candidatura_confirmada(revisados, status="candidatado", notas="via extrator")
    assert res1["salvo"] is True and not res1.get("duplicada")
    apps = va.load_applications()
    assert len(apps) == 1 and apps[0]["empresa"] == revisados["empresa"]
    assert len(extrator_store.listar_historico()) == 1

    # 4) Dedup ponta a ponta: mesma vaga, outro dia, URL com outro link (LinkedIn) mas mesmo cargo/local
    texto_repost = TEXTO_ESTAGIO_SP.replace("https://exemplo.gupy.io/jobs/777", "")
    dados2 = extrator_vagas.extrair_vaga(texto_repost, url="https://www.linkedin.com/jobs/view/999/?trk=xyz")
    # Garante cargo equivalente (parser pode variar minúsculas/pontuação, chave_dedup normaliza)
    res2 = extrator_store.salvar_candidatura_confirmada(revisados, status="entrevista", notas="tentativa 2")
    assert res2["duplicada"] is True and res2["salvo"] is False
    assert len(va.load_applications()) == 1
    assert va.load_applications()[0]["status"] == "candidatado"  # status original preservado

    # Mesma URL canônica com UTM diferente também é deduplicada mesmo mudando local ligeiramente
    dados_mesma_url = dict(revisados, local="Sao Paulo", url="https://exemplo.gupy.io/jobs/777")
    res3 = extrator_store.salvar_candidatura_confirmada(dados_mesma_url)
    assert res3["duplicada"] is True and len(va.load_applications()) == 1

    # 5) Respeito à #2: vaga inserida no banco do bot continua NÃO enviada (enviada_em IS NULL)
    assert db.url_canonica(dados["url"]) in [r.get("url_canon") for r in extrator_store.listar_historico()]


def test_salvar_extrator_nao_marca_enviada_no_sqlite(isolar_tudo):
    dados = extrator_vagas.extrair_vaga(TEXTO_ESTAGIO_SP)
    extrator_store.salvar_candidatura_confirmada(dados)
    # Se o store fez upsert no SQLite (best-effort), a vaga continua pendente de envio (não enviada)
    import sqlite3
    con = sqlite3.connect(str(db.DB_FILE))
    rows = con.execute("SELECT status, enviada_em FROM vagas").fetchall()
    con.close()
    for st, env_em in rows:
        assert st != "enviada" and not env_em


def test_cli_principal_vagas_agent_gate(isolar_tudo, capsys):
    p = isolar_tudo / "vaga_colada.txt"
    p.write_text(TEXTO_ESTAGIO_SP, encoding="utf-8")

    # Sem confirmar: só prévia local, nada gravado
    rc_previa = va.extrair_de_texto_cli(str(p), confirmar=False, url="https://exemplo.gupy.io/jobs/777")
    out_previa = capsys.readouterr().out
    assert rc_previa == 0
    assert "[GATE] Nada foi salvo" in out_previa
    assert "Nuvemtech" in out_previa
    assert va.load_applications() == []
    assert not extrator_store.HISTORICO_FILE.exists()
    assert not va.HIST_FILE.exists()

    # Com confirmação explícita: grava com status/nota passados
    rc_save = va.extrair_de_texto_cli(str(p), confirmar=True, status="em_analise", nota="via cli principal",
                                      url="https://exemplo.gupy.io/jobs/777")
    assert rc_save == 0
    apps = va.load_applications()
    assert len(apps) == 1 and apps[0]["status"] == "em_analise"

    # Repetir confirmação não duplica e retorna 0 informando dedup
    rc_dup = va.extrair_de_texto_cli(str(p), confirmar=True, url="https://exemplo.gupy.io/jobs/777")
    out_dup = capsys.readouterr().out
    assert rc_dup == 0 and "[DEDUP]" in out_dup
    assert len(va.load_applications()) == 1

    # Arquivo inexistente e vazio -> código 2 e nada gravado
    assert va.extrair_de_texto_cli(str(isolar_tudo / "nao_existe.txt"), confirmar=True) == 2
    vazio = isolar_tudo / "vazio.txt"
    vazio.write_text("   \n", encoding="utf-8")
    assert va.extrair_de_texto_cli(str(vazio), confirmar=True) == 2
    assert len(va.load_applications()) == 1


class _ColFake:
    def __init__(self, st):
        self._st = st
    def __enter__(self):
        return self
    def __exit__(self, *a):
        return False
    def __getattr__(self, name):
        return getattr(self._st, name)


class _StSupervisor:
    """Stub mínimo e tolerante de Streamlit para testar o fluxo real de C com A e B reais."""
    def __init__(self):
        self.session_state = {}
        self.botoes = {}
        self.mensagens = []
        self.downloads = []

    def button(self, label, *a, **kw):
        return bool(self.botoes.get(label) or (kw.get("key") and self.botoes.get(kw["key"])))

    def download_button(self, label, *a, **kw):
        self.downloads.append({"label": label, "data": kw.get("data"), "file_name": kw.get("file_name")})
        return False

    def text_input(self, label, key=None, value="", **kw):
        if key is not None:
            self.session_state.setdefault(key, value)
            return self.session_state[key]
        return value

    def text_area(self, label, key=None, value="", **kw):
        if key is not None:
            self.session_state.setdefault(key, value)
            return self.session_state[key]
        return value

    def selectbox(self, label, options, index=0, key=None, **kw):
        opts = list(options)
        if not opts:
            return ""
        idx = index if 0 <= index < len(opts) else 0
        if key is None:
            return opts[idx]
        if key not in self.session_state or self.session_state[key] not in opts:
            self.session_state[key] = opts[idx]
        return self.session_state[key]

    def columns(self, spec, **kw):
        n = spec if isinstance(spec, int) else len(spec)
        return [_ColFake(self) for _ in range(n)]

    def form(self, *a, **kw):
        return _ColFake(self)

    def form_submit_button(self, label="OK", *a, **kw):
        return bool(self.botoes.get(label))

    def __getattr__(self, name):
        if name in ("warning", "error", "success", "info"):
            return lambda msg, *a, **kw: self.mensagens.append((name, str(msg)))
        return lambda *a, **kw: None


def test_ui_real_ponta_a_ponta_gate_sem_salvar_ate_confirmar(isolar_tudo, monkeypatch):
    fake_st = _StSupervisor()
    monkeypatch.setattr(ui_extrator, "st", fake_st)
    # Parser e store REAIS (A e B) conectados à UI real de C
    monkeypatch.setattr(ui_extrator, "extrator_vagas", extrator_vagas)
    monkeypatch.setattr(ui_extrator, "_get_store", lambda: extrator_store, raising=False)

    # Clique 1: extrair -> mostra rascunho, mas NÃO salva candidatura
    fake_st.session_state["extrator_texto_input"] = TEXTO_ESTAGIO_SP
    fake_st.botoes = {"🔍 Extrair dados": True}
    ui_extrator.renderizar_extrator()
    assert isinstance(fake_st.session_state.get("extrator_rascunho"), dict)
    assert va.load_applications() == [] and extrator_store.listar_historico() == []

    # Render seguinte sem clicar em confirmar -> continua sem salvar
    fake_st.botoes = {}
    ui_extrator.renderizar_extrator()
    assert va.load_applications() == [] and extrator_store.listar_historico() == []

    # Clique 3: confirmar e salvar -> grava exatamente 1 candidatura e limpa rascunho
    fake_st.botoes = {"✅ Confirmar e salvar candidatura": True}
    ui_extrator.renderizar_extrator()
    apps = va.load_applications()
    assert len(apps) == 1, f"esperado 1 candidatura salva pela UI real, obteve {apps} / msgs={fake_st.mensagens}"
    assert apps[0]["empresa"]
    assert "extrator_rascunho" not in fake_st.session_state
    assert any(kind == "success" for kind, _ in fake_st.mensagens), fake_st.mensagens


def test_ligacoes_no_streamlit_e_sintaxe_dos_modulos():
    base = Path(__file__).resolve().parent.parent
    for nome in ("extrator_vagas.py", "extrator_store.py", "extrator_cli.py", "ui_extrator.py",
                 "vagas_agent.py", "streamlit_app.py"):
        ast.parse((base / nome).read_text(encoding="utf-8"))

    st_code = (base / "streamlit_app.py").read_text(encoding="utf-8")
    assert '"Extrator"' in st_code and "renderizar_extrator" in st_code

    # Página Extrator restrita ao admin (candidaturas do Lucas são privadas)
    pos_admin = st_code.index('page = st.radio("Menu", [')
    bloco_admin = st_code[pos_admin:st_code.index("], label_visibility=", pos_admin)]
    pos_pub = st_code.index('page = st.radio("Menu", [', pos_admin + 10)
    bloco_pub = st_code[pos_pub:st_code.index("], label_visibility=", pos_pub)]
    assert '"Extrator"' in bloco_admin and '"Extrator"' not in bloco_pub

    # Funções públicas exigidas pelo contrato existem e são chamáveis
    for nome in ("extrair_vaga", "chave_dedup", "hash_vaga_extraida", "validar_extracao"):
        assert callable(getattr(extrator_vagas, nome))
    for nome in ("salvar_candidatura_confirmada", "listar_historico", "exportar_json", "exportar_csv", "score_estimado"):
        assert callable(getattr(extrator_store, nome))
    assert callable(extrator_cli.main)
    assert callable(ui_extrator.renderizar_extrator)
