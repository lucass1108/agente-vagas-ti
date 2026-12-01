import json
from pathlib import Path

from curriculo.leitor import ler_markdown, salvar_base, carregar_base
from curriculo.analisador import analisar_regras
from curriculo.sugestoes import sugestoes
from curriculo.adaptador import adaptar


def test_sugestoes_retorna_lista():
    base = {"cabecalho": "Lucas", "resumo": "Estágio em Dados.", "projetos": [], "competencias": ["Python"],
            "formacao": [], "experiencia": [], "destaques": [], "idiomas": []}
    s = sugestoes(base)
    assert isinstance(s, list)
    assert len(s) > 0
    assert all("prioridade" in x and "sugestao" in x for x in s)


def test_adaptador_compatibilidade():
    base = {"cabecalho": "Lucas", "resumo": "Estágio.", "projetos": [], "competencias": ["Python", "SQL"],
            "formacao": [], "experiencia": [], "destaques": [], "idiomas": []}
    r = adaptar(base, "vaga de python e docker")
    assert "python" in r["keywords"]
    assert "docker" in r["keywords"]
    assert r["compatibilidade_depois"] >= r["compatibilidade_antes"]


def test_leitor_markdown():
    texto = "# Lucas\n\n## Resumo\nEstudante de ADS.\n\n## Competências\nPython, SQL\n"
    dados = ler_markdown(texto)
    assert "Estudante" in dados["resumo"]
    assert "Python, SQL" in dados["competencias"]


def test_analisador_nota_range():
    base = {"cabecalho": "Lucas github.com/x", "resumo": "Estágio em Dados.", "projetos": ["FinanceTracker - 5 tabelas"],
            "competencias": ["Python", "SQL", "Flask", "MySQL", "Git"], "formacao": ["ADS"],
            "experiencia": ["Sercom"], "destaques": ["Medalha CUCO"], "idiomas": ["Inglês intermediário"]}
    res = analisar_regras(base)
    assert 0 <= res["nota"] <= 100
    assert len(res["criterios"]) == 8


def test_versoes_desfazer():
    import curriculo.versoes as v
    # reset
    if v.VERSOES_FILE.exists():
        v.VERSOES_FILE.unlink()
    v1 = v.nova_versao({"a": 1}, "v1")
    v2 = v.nova_versao({"a": 2}, "v2")
    assert v2 == 2
    r = v.desfazer()
    assert r == {"a": 1}
    assert len(v.listar()) == 1

def test_github_linkedin_topo():
    base_topo = {"cabecalho": "Lucas github.com/x linkedin.com/in/x", "resumo": "Estagio.", "projetos": [],
                 "competencias": [], "formacao": [], "experiencia": [], "destaques": [], "idiomas": []}
    from curriculo.analisador import analisar_regras
    r = analisar_regras(base_topo)
    crit = next(c for c in r["criterios"] if c["nome"] == "github_linkedin_topo")
    assert crit["nota"] == 10

    base_outro = {"cabecalho": "Lucas", "resumo": "Estagio.", "projetos": ["p1", "p2", "p3"], "competencias": [],
                  "formacao": [], "experiencia": [], "destaques": [], "idiomas": ["github.com/x"]}
    r2 = analisar_regras(base_outro)
    crit2 = next(c for c in r2["criterios"] if c["nome"] == "github_linkedin_topo")
    assert crit2["nota"] == 5

    base_sem = {"cabecalho": "Lucas", "resumo": "Estagio.", "projetos": [], "competencias": [],
                "formacao": [], "experiencia": [], "destaques": [], "idiomas": []}
    r3 = analisar_regras(base_sem)
    crit3 = next(c for c in r3["criterios"] if c["nome"] == "github_linkedin_topo")
    assert crit3["nota"] == 0


def test_ingles_qualquer_secao():
    base = {"cabecalho": "Lucas", "resumo": "Estagio.", "projetos": [], "competencias": ["Ingles intermediario"],
            "formacao": [], "experiencia": [], "destaques": [], "idiomas": []}
    from curriculo.analisador import analisar_regras
    r = analisar_regras(base)
    crit = next(c for c in r["criterios"] if c["nome"] == "ingles_declarado")
    assert crit["nota"] == 10


def test_sugestoes_sem_placeholder():
    from curriculo.sugestoes import sugestoes
    base = {"cabecalho": "Lucas", "resumo": "Estagio.", "projetos": [], "competencias": ["Python"],
            "formacao": [], "experiencia": [], "destaques": [], "idiomas": []}
    s = sugestoes(base)
    for item in s:
        assert "X%" not in item["sugestao"]


def test_editor_confirmacao_simulada(monkeypatch):
    from curriculo import editor
    base = {"resumo": "Estagio.", "competencias": ["Python"]}
    prop = editor.editar(base, "deixe o resumo mais curto")
    assert "antes" in prop and "depois" in prop
    # simula "n"
    monkeypatch.setattr("builtins.input", lambda *a, **k: "n")
    assert editor.confirmar(prop) is False


def test_adaptador_retorna_compatibilidade():
    from curriculo.adaptador import adaptar
    base = {"cabecalho": "Lucas", "resumo": "Estagio.", "projetos": [], "competencias": ["Python"],
            "formacao": [], "experiencia": [], "destaques": [], "idiomas": []}
    r = adaptar(base, "vaga python sql docker")
    assert "compatibilidade_antes" in r
    assert "compatibilidade_depois" in r
    assert "keywords" in r
    assert "python" in r["keywords"]


def test_exportacao_pdf_uma_pagina():
    from curriculo.exportador import exportar_pdf
    base = {"cabecalho": "Lucas", "resumo": "Estagio em TI.", "projetos": ["FinanceTracker"],
            "competencias": ["Python"], "formacao": ["ADS"], "experiencia": ["Sercom"],
            "destaques": [], "idiomas": ["Ingles intermediario"]}
    p = exportar_pdf(base, idioma="pt")
    assert p.exists()
    # conta paginas com pypdf se disponivel
    try:
        from pypdf import PdfReader
        reader = PdfReader(str(p))
        assert len(reader.pages) == 1
        texto = reader.pages[0].extract_text()
        assert len(texto) > 0
    except ImportError:
        pass


def test_exportacao_pt_en():
    from curriculo.exportador import exportar_pdf
    base = {"cabecalho": "Lucas", "resumo": "Estagio.", "projetos": [], "competencias": ["Python"],
            "formacao": [], "experiencia": [], "destaques": [], "idiomas": []}
    pt = exportar_pdf(base, idioma="pt")
    en = exportar_pdf(base, idioma="en")
    assert pt.exists() and en.exists()
    assert pt != en
