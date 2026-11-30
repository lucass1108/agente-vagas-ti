import json
from pathlib import Path

from curriculo.leitor import ler_markdown, salvar_base, carregar_base
from curriculo.analisador import analisar_regras
from curriculo.versoes import nova_versao, listar, desfazer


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