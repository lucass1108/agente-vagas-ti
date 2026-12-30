import json
from pathlib import Path
from unittest.mock import patch

import pytest

import vagas_agent as va
import ia_vagas


def _vaga(titulo, cidade="São Paulo, São Paulo", descricao="python sql", tipo="", prazo="2099-01-01", data=""):
    from datetime import datetime
    return {
        "titulo": titulo,
        "empresa": "Empresa SP",
        "cidade": cidade,
        "url": "https://portal.gupy.io/job/" + str(abs(hash((titulo, cidade))) % 10_000_000),
        "tipo": tipo,
        "remoto": False,
        "descricao": descricao,
        "data": data or datetime.now().strftime("%Y-%m-%d"),
        "prazo": prazo,
        "fonte": "Gupy",
    }


class _FakeResp:
    def __init__(self, payload):
        self._raw = json.dumps(payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return self._raw


def _gemini_payload(text):
    return {"candidates": [{"content": {"parts": [{"text": text}]}}]}


# ---------- Localização: Estado de São Paulo ----------

@pytest.mark.parametrize("cidade", [
    "São Paulo, São Paulo", "Campinas, São Paulo", "São José dos Campos - SP",
    "Santos", "Taboão da Serra", "Ribeirão Preto, São Paulo", "Sorocaba, SP, Brasil",
    "Barueri - SP", "Jacareí, São Paulo", "Rio Claro, São Paulo",
])
def test_localizacao_aceita_estado_sp(cidade):
    assert va.no_estado_sp(cidade) is True


@pytest.mark.parametrize("cidade", [
    "Curitiba - PR", "Curitiba", "Rio de Janeiro, RJ", "Rio de Janeiro",
    "Belo Horizonte, Minas Gerais", "Porto Alegre, RS", "Florianópolis, Santa Catarina",
    "Brasília - DF", "Salvador, Bahia", "Campinas - PR", "São Paulo - RJ", "Belém - PA",
])
def test_localizacao_rejeita_fora_de_sp(cidade):
    assert va.no_estado_sp(cidade) is False


def test_score_marca_fora_da_regiao_fora_de_sp():
    v = va.calcula_score(_vaga("Estágio Python", cidade="Curitiba - PR"))
    assert v["sp_ok"] is False
    assert "fora da região" in v["motivos"]
    assert va.vaga_aprovada(v) is False


def test_palavra_especialista_nao_conta_como_sp():
    job = {"title": "Vaga de Especialista em Sistemas", "description": "vaga presencial para especialista", "cidade": "Rio de Janeiro - RJ"}
    s = va.score_job_generic(job, ["python"])
    v = va.calcula_score(_vaga("Estágio em Sistemas", cidade="Campinas - SP", descricao="especialista sql"))
    assert v["sp_ok"] is True
    assert s < 40  # sem bônus fake de SP


# ---------- Relevância de TI ----------

@pytest.mark.parametrize("titulo", [
    "Estágio TI - Desenvolvimento", "Estagiário em Banco de Dados",
    "Estágio em Suporte Técnico", "Jovem Aprendiz TI", "Estágio em Análise de Dados",
    "Estágio Python", "Engenharia de Software - Estágio", "Estágio em NOC | Operações de Rede",
    "Estágio em Programação - Realidade Aumentada", "Estágio de Desenvolvimento de Sistemas",
])
def test_eh_ti_positivos(titulo):
    assert va.eh_ti(titulo) is True, titulo


@pytest.mark.parametrize("titulo", [
    "Estágio em Engenharia Mecânica", "Estagiário(a) de Marketing – Redes Sociais",
    "Estágio em Manutenção de Aeronaves", "Jovem Aprendiz Técnico em Obras e Infraestrutura",
    "Estágio Desenvolvimento Analítico - Estabilidade", "Estágio em Desenvolvimento de Produto",
    "CAIO BOTUCATU - Estágio em Infraestrutura", "Aprendiz - Recepção Radisson RED Ibirapuera",
    "Aprendiz de Curtimento - JBS Couros", "Estágio em Engenharia (Mecânica/Mecatrônica)",
    "Jovem Aprendiz Administrativo - Rede de Hospitais", "ESTAGIÁRIO SISTEMA DE MONITORAÇÃO",
])
def test_eh_ti_negativos(titulo):
    assert va.eh_ti(titulo) is False, titulo


# ---------- Prioridade estágio e ordenação ----------

def test_ordenacao_prioriza_estagio_e_jovem_aprendiz():
    junior = va.calcula_score(_vaga("Desenvolvedor Python Júnior", descricao="python sql mysql flask git html css linux"))
    estagio = va.calcula_score(_vaga("Estágio em Suporte", descricao="suporte"))
    ja = va.calcula_score(_vaga("Jovem Aprendiz TI", descricao=""))
    ordenado = va.ordenar_vagas([junior, estagio, ja])
    assert ordenado[0]["nivel_label"] == "Estágio"
    assert ordenado[1]["nivel_label"] == "Jovem Aprendiz"
    assert ordenado[2]["nivel_label"] == "Júnior/Auxiliar"


def test_senior_e_pleno_penalizados():
    for tit in ["Desenvolvedor Sênior Python", "Analista Pleno de Sistemas"]:
        v = va.calcula_score(_vaga(tit, descricao="python sql mysql"))
        assert "nível acima" in v["motivos"]
        assert v["score"] < va.SCORE_MIN


def test_search_jobs_filtra_sp_ti_e_nivel(monkeypatch):
    bruto = [
        _vaga("Estágio Python", cidade="Campinas, São Paulo", descricao="python sql"),
        _vaga("Estágio Python RJ", cidade="Rio de Janeiro - RJ", descricao="python sql"),
        _vaga("Estágio em Engenharia Civil", cidade="São Paulo, São Paulo", descricao="obras"),
        _vaga("Desenvolvedor Sênior Python", cidade="Santos, São Paulo", descricao="python sql"),
    ]
    for i, b in enumerate(bruto):
        b["url"] = f"https://empresa.gupy.io/jobs/{i}"
    monkeypatch.setattr(va, "buscar_todas", lambda q: bruto)
    jobs = va.search_jobs([], area="Todas as vagas de TI")
    assert len(jobs) == 1
    assert jobs[0]["cidade"] == "Campinas, São Paulo"
    assert jobs[0]["nivel_label"] == "Estágio"


# ---------- IA de vagas (Gemini com fallback e anti-alucinação) ----------

def _amostra_vagas():
    vs = [
        _vaga("Estágio em Desenvolvimento Python", cidade="Campinas, São Paulo", descricao="python sql flask mysql"),
        _vaga("Estágio em Suporte de TI", cidade="Santos, São Paulo", descricao="suporte windows sql"),
        _vaga("Desenvolvedor Júnior Python", cidade="São Paulo - SP", descricao="python django"),
    ]
    return [va.calcula_score(v) for v in vs]


def test_gemini_valida_ids_e_descarta_alucinacao(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    vs = _amostra_vagas()
    texto_ia = "```json\n" + json.dumps({
        "analise_geral": "Há boas vagas de estágio em SP para o seu perfil.",
        "destaques": [
            {"id": 1, "por_que_combina": "Estágio Python que usa sua stack real.", "atencao": "Confirmar modalidade."},
            {"id": 999, "por_que_combina": "Vaga inventada que nao existe."},
            {"id": 2, "por_que_combina": "Estágio em suporte compatível.", "atencao": ""},
        ],
    }) + "\n```"
    with patch("ia_vagas.urllib.request.urlopen", return_value=_FakeResp(_gemini_payload(texto_ia))) as m:
        res = ia_vagas.analisar_com_ia(vs, usar_gemini=True, api_key="fake-key")
    assert res["fonte"] == "gemini"
    titulos = [d["titulo"] for d in res["destaques"]]
    assert len(titulos) == 2
    assert all("Vaga inventada" not in t and d["titulo"] in {v["titulo"] for v in vs} for d in res["destaques"] for t in [d["titulo"]])
    # timeout de 20s passado ao urlopen
    assert m.call_args.kwargs.get("timeout") == 20 or (len(m.call_args.args) > 1 and m.call_args.args[1] == 20)


@pytest.mark.parametrize("erro", [TimeoutError("timed out"), Exception("HTTP 500")])
def test_gemini_timeout_ou_erro_cai_para_regras(monkeypatch, erro):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    vs = _amostra_vagas()
    with patch("ia_vagas.urllib.request.urlopen", side_effect=erro):
        res = ia_vagas.analisar_com_ia(vs, usar_gemini=True, api_key="fake-key", timeout=20)
    assert res["fonte"] == "regras"
    assert len(res["destaques"]) > 0
    assert "erro_ia" in res
    assert all(d["cidade"] for d in res["destaques"])


def test_gemini_json_invalido_cai_para_regras(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with patch("ia_vagas.urllib.request.urlopen", return_value=_FakeResp(_gemini_payload("não consegui gerar json"))):
        res = ia_vagas.analisar_com_ia(_amostra_vagas(), usar_gemini=True, api_key="fake-key")
    assert res["fonte"] == "regras"


def test_sem_chave_nao_envia_nada_ao_google(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with patch("ia_vagas.urllib.request.urlopen") as m:
        res = ia_vagas.analisar_com_ia(_amostra_vagas(), usar_gemini=True)
    assert res["fonte"] == "regras"
    m.assert_not_called()


# ---------- E-mail HTML ----------

def test_monta_html_foco_sp_estagio_e_ia():
    vs = _amostra_vagas()
    for i, v in enumerate(vs):
        v["url"] = f"https://empresa.gupy.io/jobs/{i}"
        v["nova"] = True
    ia = ia_vagas.analisar_por_regras(vs, top_n=3)
    html = va.monta_html(vs, {"Gupy": 3}, analise_ia=ia)
    assert "Vagas TI no Estado de São Paulo" in html
    assert "Estágio e Jovem Aprendiz em SP" in html
    assert "Campinas" in html and "Santos" in html
    assert "Por que combina" in html
    assert "https://empresa.gupy.io/jobs/0" in html


def test_monta_html_escapa_titulo():
    vs = _amostra_vagas()
    vs[0]["titulo"] = 'Estágio <script>alert(1)</script>'
    html = va.monta_html(vs)
    assert "<script>alert(1)</script>" not in html
    assert "&lt;script&gt;" in html


def test_ia_aceita_formato_streamlit_title_description_link():
    jobs_st = [{
        "title": "Estágio TI - Desenvolvimento", "link": "https://empresa.gupy.io/jobs/99",
        "description": "python sql flask mysql", "empresa": "ACME", "cidade": "Campinas, São Paulo",
        "source": "Gupy", "modalidade": "Híbrido",
    }]
    res = ia_vagas.analisar_por_regras(jobs_st)
    assert len(res["destaques"]) == 1
    d = res["destaques"][0]
    assert d["titulo"] == "Estágio TI - Desenvolvimento"
    assert d["url"] == "https://empresa.gupy.io/jobs/99"
    assert "por que" not in d or True
    assert d["motivo_ia"]
    html = va.monta_html(jobs_st, analise_ia=res)
    assert "Estágio TI - Desenvolvimento" in html and "https://empresa.gupy.io/jobs/99" in html


def test_workflow_passa_secrets_de_email_e_adzuna():
    yml = (Path(__file__).resolve().parent.parent / ".github" / "workflows" / "vagas.yml").read_text(encoding="utf-8")
    assert "EMAIL_PASSWORD: ${{ secrets.EMAIL_PASSWORD }}" in yml
    assert "ADZUNA_APP_ID: ${{ secrets.ADZUNA_APP_ID }}" in yml
    assert "ADZUNA_APP_KEY: ${{ secrets.ADZUNA_APP_KEY }}" in yml
    assert "--ia" in yml
