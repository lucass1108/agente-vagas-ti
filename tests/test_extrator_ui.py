"""Testes determinísticos da página ui_extrator (gate de confirmação).

Usa um stub simples de `ui_extrator.st` e parser/store falsos injetados via
monkeypatch: zero servidor Streamlit, zero disco e zero dependência dos outros
mini agentes.
"""
from __future__ import annotations

import copy
from types import SimpleNamespace

import pytest

import ui_extrator

CHAVES = (
    "empresa", "cargo", "stack", "senioridade", "modalidade",
    "salario", "local", "requisitos", "ats_keywords", "url",
)

DADOS_EXEMPLO = {
    "empresa": "ACME Tecnologia",
    "cargo": "Estágio em Desenvolvimento de Software",
    "stack": ["Python", "SQL", "Git"],
    "senioridade": "estágio",
    "modalidade": "hibrido",
    "salario": "R$ 2.400,00",
    "local": "São Paulo - SP",
    "requisitos": ["Conhecimento em Python", "Vontade de aprender"],
    "ats_keywords": ["Python", "SQL", "Scrum"],
    "url": "https://www.linkedin.com/jobs/view/123",
}


class FakeStreamlit:
    """Substituto mínimo e fiel de `st`, com `session_state` como dict comum."""

    def __init__(self):
        self.session_state = {}
        self.msgs = {"warning": [], "success": [], "error": [], "info": []}
        self.downloads = []
        self.titles = []
        self.subheaders = []
        self.captions = []
        self.botoes = {}

    def title(self, texto):
        self.titles.append(texto)

    def subheader(self, texto):
        self.subheaders.append(texto)

    def caption(self, texto):
        self.captions.append(texto)

    def info(self, texto):
        self.msgs["info"].append(texto)

    def warning(self, texto):
        self.msgs["warning"].append(texto)

    def success(self, texto):
        self.msgs["success"].append(texto)

    def error(self, texto):
        self.msgs["error"].append(texto)

    def text_input(self, label, key=None, value="", **kw):
        if key is None:
            return value
        self.session_state.setdefault(key, value)
        return self.session_state[key]

    def text_area(self, label, key=None, value="", **kw):
        return self.text_input(label, key=key, value=value, **kw)

    def selectbox(self, label, options, index=0, key=None, format_func=None, **kw):
        opcoes = list(options)
        inicial = opcoes[index] if index is not None and 0 <= index < len(opcoes) else ""
        if key is None:
            return inicial
        self.session_state.setdefault(key, inicial)
        atual = self.session_state[key]
        return atual if atual in opcoes else inicial

    def button(self, label, type=None, **kw):
        return bool(self.botoes.get(label, False))

    def download_button(self, label, data=None, file_name=None, mime=None, **kw):
        self.downloads.append({
            "label": label, "data": data, "file_name": file_name, "mime": mime,
        })
        return False

    def todos_os_textos(self):
        return (
            self.titles + self.subheaders + self.captions
            + [t for lista in self.msgs.values() for t in lista]
        )


class FakeStore:
    def __init__(self):
        self.chamadas = []
        self.resultado = {"salvo": True, "candidatura": {}}
        self.json_data = "[]"
        self.csv_data = ""
        self.erro_json = False
        self.erro_csv = False

    def salvar_candidatura_confirmada(self, dados, status="candidatado", notas=""):
        self.chamadas.append({"dados": dados, "status": status, "notas": notas})
        return self.resultado

    def exportar_json(self):
        if self.erro_json:
            raise RuntimeError("store indisponível")
        return self.json_data

    def exportar_csv(self):
        if self.erro_csv:
            raise RuntimeError("store indisponível")
        return self.csv_data


@pytest.fixture
def ctx(monkeypatch):
    fake_st = FakeStreamlit()
    fake_store = FakeStore()
    estado = SimpleNamespace(dados=copy.deepcopy(DADOS_EXEMPLO), avisos=[])
    chamadas_parser = []

    def fake_extrair(texto, url=""):
        chamadas_parser.append((texto, url))
        return copy.deepcopy(estado.dados)

    def fake_validar(dados):
        return list(estado.avisos)

    fake_parser = SimpleNamespace(
        extrair_vaga=fake_extrair,
        validar_extracao=fake_validar,
        SENIORIDADES=("estágio", "jovem aprendiz", "trainee", "junior", "pleno", "sênior"),
        MODALIDADES=("remoto", "hibrido", "presencial"),
    )

    monkeypatch.setattr(ui_extrator, "st", fake_st)
    monkeypatch.setattr(ui_extrator, "extrator_vagas", fake_parser)
    monkeypatch.setattr(ui_extrator, "_get_store", lambda: fake_store)

    return SimpleNamespace(
        st=fake_st, store=fake_store, parser=fake_parser,
        estado=estado, chamadas_parser=chamadas_parser,
    )


def _com_rascunho(ctx, ver=1):
    """Prepara um rascunho na sessão, como se uma extração tivesse ocorrido."""
    ctx.st.session_state["extrator_rascunho"] = copy.deepcopy(DADOS_EXEMPLO)
    ctx.st.session_state["extrator_form_ver"] = ver
    return ver


# --- Conversões de dados ---------------------------------------------------

def test_dados_para_campos_converte_listas_e_preserva_acentos():
    dados = {
        "empresa": "  Empresa São Paulo  ",
        "cargo": "Desenvolvedor Júnior C#",
        "stack": ["C#", "", ".NET", "Python"],
        "senioridade": "sênior",
        "modalidade": "hibrido",
        "salario": "R$ 3.200,00",
        "local": "São José dos Campos - SP",
        "requisitos": ["  SQL  ", "", "Git"],
        "ats_keywords": ["SCRUM", "", "C#"],
        "url": "  https://gupy.io/vaga/42 ",
    }
    campos = ui_extrator.dados_para_campos(dados)
    assert set(campos) == set(CHAVES)
    assert campos["empresa"] == "Empresa São Paulo"
    assert campos["cargo"] == "Desenvolvedor Júnior C#"
    assert campos["stack"] == "C#, .NET, Python"
    assert campos["senioridade"] == "sênior"
    assert campos["requisitos"] == "SQL\nGit"
    assert campos["ats_keywords"] == "SCRUM, C#"
    assert campos["local"] == "São José dos Campos - SP"
    assert campos["url"] == "https://gupy.io/vaga/42"


def test_campos_para_dados_roundtrip_exato_com_10_chaves():
    campos = ui_extrator.dados_para_campos(DADOS_EXEMPLO)
    assert ui_extrator.campos_para_dados(campos) == DADOS_EXEMPLO
    assert set(ui_extrator.campos_para_dados(campos)) == set(CHAVES)


def test_campos_para_dados_separa_listas_sem_vazios_e_sem_duplicatas():
    campos = {
        "stack": "C++, .NET, C++\nPython; SQL\n\nPython",
        "requisitos": "- Conhecimento em SQL\n• Boa comunicação\n  -\n\n  Experiência com Git  ",
        "ats_keywords": "Python, Python; C#\nSCRUM",
        "empresa": "  ACME  ",
    }
    dados = ui_extrator.campos_para_dados(campos)
    assert set(dados) == set(CHAVES)
    assert dados["stack"] == ["C++", ".NET", "Python", "SQL"]
    assert dados["ats_keywords"] == ["Python", "C#", "SCRUM"]
    assert dados["requisitos"] == [
        "Conhecimento em SQL", "Boa comunicação", "Experiência com Git",
    ]
    assert dados["empresa"] == "ACME"
    assert dados["local"] == ""


def test_campos_para_dados_dict_parcial_devolve_exatamente_10_chaves():
    dados = ui_extrator.campos_para_dados({})
    assert set(dados) == set(CHAVES)
    assert all(dados[k] == "" for k in CHAVES if k not in ("stack", "requisitos", "ats_keywords"))
    assert dados["stack"] == []
    assert dados["requisitos"] == []
    assert dados["ats_keywords"] == []


# --- Gate: extração NUNCA salva -------------------------------------------

def test_extrair_com_texto_valido_popula_rascunho_sem_salvar(ctx):
    ctx.st.session_state["extrator_texto_input"] = "Empresa: ACME\nEstágio em Python"
    ctx.st.session_state["extrator_url_input"] = "https://gupy.io/vaga/99"
    ctx.st.botoes["🔍 Extrair dados"] = True

    ui_extrator.renderizar_extrator()

    assert ctx.chamadas_parser == [("Empresa: ACME\nEstágio em Python", "https://gupy.io/vaga/99")]
    assert ctx.st.session_state["extrator_rascunho"] == DADOS_EXEMPLO
    assert ctx.st.session_state["extrator_form_ver"] == 1
    assert ctx.store.chamadas == []
    assert ctx.st.titles == ["Extrator de Vagas"]
    assert any("Gate de confirmação" in s for s in ctx.st.subheaders)
    textos = ctx.st.todos_os_textos()
    assert any("NÃO" in t and "Google/Gemini" in t for t in textos)
    assert any("Confirmar e salvar candidatura" in t for t in textos)


def test_extrair_com_texto_vazio_aviso_sem_parser_nem_store(ctx):
    ctx.st.session_state["extrator_texto_input"] = "   \n  "
    ctx.st.botoes["🔍 Extrair dados"] = True

    ui_extrator.renderizar_extrator()

    assert any("Cole o texto da vaga antes de extrair" in m for m in ctx.st.msgs["warning"])
    assert ctx.chamadas_parser == []
    assert ctx.store.chamadas == []
    assert "extrator_rascunho" not in ctx.st.session_state


def test_extrair_parser_retorna_none_nao_quebra_e_nao_salva(ctx):
    ctx.estado.dados = None
    ctx.st.session_state["extrator_texto_input"] = "texto qualquer"
    ctx.st.botoes["🔍 Extrair dados"] = True

    ui_extrator.renderizar_extrator()

    assert ctx.chamadas_parser == [("texto qualquer", "")]
    assert ctx.st.session_state["extrator_rascunho"]["stack"] == []
    assert ctx.st.session_state["extrator_rascunho"]["empresa"] == ""
    assert ctx.store.chamadas == []


def test_renderizar_rascunho_sem_clique_apenas_revisa_e_mostra_avisos(ctx):
    _com_rascunho(ctx)
    ctx.estado.avisos = [
        "Empresa não identificada — preencha antes de salvar.",
        "Confira se o local fica no Estado de São Paulo.",
    ]

    ui_extrator.renderizar_extrator()

    assert ctx.store.chamadas == []
    assert any("Gate de confirmação" in s for s in ctx.st.subheaders)
    assert any("Somente o botão" in c for c in ctx.st.captions)
    assert any(
        "Empresa não identificada" in m and "Estado de São Paulo" in m
        for m in ctx.st.msgs["warning"]
    )


def test_nova_extracao_incrementa_versao_e_inicializa_novos_widgets(ctx):
    ctx.st.session_state["extrator_texto_input"] = "vaga 1"
    ctx.st.botoes["🔍 Extrair dados"] = True
    ui_extrator.renderizar_extrator()
    assert ctx.st.session_state["extrator_form_ver"] == 1
    assert ctx.st.session_state["ext_empresa_1"] == DADOS_EXEMPLO["empresa"]

    # Simula edição manual e depois uma nova extração (deve usar chaves _2).
    ctx.st.session_state["ext_empresa_1"] = "Editada Manualmente"
    ctx.estado.dados = {**DADOS_EXEMPLO, "empresa": "Nova Empresa", "cargo": "Analista"}
    ctx.st.session_state["extrator_texto_input"] = "vaga 2"
    ctx.st.botoes["🔍 Extrair dados"] = True
    ui_extrator.renderizar_extrator()

    assert ctx.st.session_state["extrator_form_ver"] == 2
    assert ctx.st.session_state["ext_empresa_2"] == "Nova Empresa"
    assert ctx.st.session_state["ext_cargo_2"] == "Analista"
    assert ctx.store.chamadas == []


# --- Gate: confirmação / duplicada / erro / cancelamento -------------------

def test_confirmar_salva_dados_editados_uma_vez_e_limpa_rascunho(ctx):
    ver = _com_rascunho(ctx)
    # Chaves versionadas preenchidas simulam o que o usuário digitou na tela.
    ctx.st.session_state.update({
        f"ext_empresa_{ver}": "Empresa Editada S.A.",
        f"ext_salario_{ver}": "R$ 3.500,00",
        f"ext_stack_{ver}": "Python, SQL; Python\n.NET, C++, C++",
        f"ext_senioridade_{ver}": "estágio",
        f"ext_modalidade_{ver}": "remoto",
        f"ext_status_{ver}": "em_analise",
        f"ext_notas_{ver}": "Enviar currículo hoje",
    })
    ctx.st.botoes["✅ Confirmar e salvar candidatura"] = True

    ui_extrator.renderizar_extrator()

    assert len(ctx.store.chamadas) == 1
    chamada = ctx.store.chamadas[0]
    assert set(chamada) == {"dados", "status", "notas"}
    assert set(chamada["dados"]) == set(CHAVES)
    assert chamada["dados"]["empresa"] == "Empresa Editada S.A."
    assert chamada["dados"]["salario"] == "R$ 3.500,00"
    assert chamada["dados"]["stack"] == ["Python", "SQL", ".NET", "C++"]
    assert chamada["dados"]["senioridade"] == "estágio"
    assert chamada["status"] == "em_analise"
    assert chamada["notas"] == "Enviar currículo hoje"
    assert len(ctx.st.msgs["success"]) == 1
    assert "Candidatura salva:" in ctx.st.msgs["success"][0]
    assert "extrator_rascunho" not in ctx.st.session_state


def test_confirmar_duplicada_avisa_e_mantem_rascunho(ctx):
    _com_rascunho(ctx)
    ctx.store.resultado = {"salvo": False, "duplicada": True, "motivo": "hash já registrado"}
    ctx.st.botoes["✅ Confirmar e salvar candidatura"] = True

    ui_extrator.renderizar_extrator()

    assert len(ctx.store.chamadas) == 1
    assert any("duplicada" in m.lower() and "hash já registrado" in m for m in ctx.st.msgs["warning"])
    assert ctx.st.msgs["success"] == []
    assert "extrator_rascunho" in ctx.st.session_state


def test_confirmar_erro_exibe_erro_e_mantem_rascunho(ctx):
    _com_rascunho(ctx)
    ctx.store.resultado = {"salvo": False, "duplicada": False, "erro": "Empresa e cargo são obrigatórios"}
    ctx.st.botoes["✅ Confirmar e salvar candidatura"] = True

    ui_extrator.renderizar_extrator()

    assert len(ctx.store.chamadas) == 1
    assert any("Empresa e cargo são obrigatórios" in m for m in ctx.st.msgs["error"])
    assert ctx.st.msgs["success"] == []
    assert "extrator_rascunho" in ctx.st.session_state


def test_cancelar_descarta_rascunho_sem_chamar_store(ctx):
    _com_rascunho(ctx)
    ctx.st.botoes["🗑️ Cancelar / limpar rascunho"] = True

    ui_extrator.renderizar_extrator()

    assert "extrator_rascunho" not in ctx.st.session_state
    assert any("Rascunho descartado" in m and "Nenhuma candidatura foi salva" in m for m in ctx.st.msgs["info"])
    assert ctx.store.chamadas == []


# --- Exportação / backup ---------------------------------------------------

def test_exportacao_presente_e_avisos_de_cloud_e_privacidade(ctx):
    ctx.store.json_data = '[{"cargo": "Estágio"}]'
    ctx.store.csv_data = "cargo,empresa\nEstágio,ACME"

    ui_extrator.renderizar_extrator()

    assert len(ctx.st.downloads) == 2
    js, csv = ctx.st.downloads
    assert js["label"] == "⬇️ Baixar histórico JSON"
    assert js["data"] == '[{"cargo": "Estágio"}]'
    assert js["file_name"] == "extrator_vagas_historico.json"
    assert js["mime"] == "application/json"
    assert csv["label"] == "⬇️ Baixar histórico CSV"
    assert csv["data"] == "cargo,empresa\nEstágio,ACME"
    assert csv["file_name"] == "extrator_vagas_historico.csv"
    assert csv["mime"] == "text/csv"
    textos = ctx.st.todos_os_textos()
    assert any("Streamlit Cloud" in t and "temporários" in t for t in textos)
    assert any("NÃO" in t and "Google/Gemini" in t for t in textos)


def test_exportacao_json_com_excecao_nao_quebra_pagina(ctx):
    ctx.store.erro_json = True
    ctx.store.erro_csv = True

    ui_extrator.renderizar_extrator()

    assert len(ctx.st.downloads) == 2
    assert ctx.st.downloads[0]["data"] == "[]"
    assert ctx.st.downloads[1]["data"] == ""


def test_exportacao_sem_store_disponivel_usa_fallback(ctx, monkeypatch):
    def _sem_store():
        raise ImportError("extrator_store ainda não existe")

    monkeypatch.setattr(ui_extrator, "_get_store", _sem_store)
    ui_extrator.renderizar_extrator()

    assert ctx.st.downloads[0]["data"] == "[]"
    assert ctx.st.downloads[1]["data"] == ""
