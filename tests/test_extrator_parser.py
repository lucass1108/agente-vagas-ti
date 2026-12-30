"""Testes do núcleo local de parsing de `extrator_vagas` (Mini Agente A)."""

from __future__ import annotations

import ast
import re

import pytest

import extrator_vagas
from extrator_vagas import (
    MODALIDADES,
    SENIORIDADES,
    chave_dedup,
    extrair_vaga,
    hash_vaga_extraida,
    validar_extracao,
)

CHAVES_ESPERADAS = {
    "empresa": str,
    "cargo": str,
    "stack": list,
    "senioridade": str,
    "modalidade": str,
    "salario": str,
    "local": str,
    "requisitos": list,
    "ats_keywords": list,
    "url": str,
}


def _assert_contrato(dados: dict) -> None:
    assert set(dados) == set(CHAVES_ESPERADAS)
    for chave, tipo in CHAVES_ESPERADAS.items():
        assert type(dados[chave]) is tipo, f"{chave} deveria ser {tipo.__name__}"
    assert dados["senioridade"] in ("",) + SENIORIDADES
    assert dados["modalidade"] in ("",) + MODALIDADES
    for lista in ("stack", "requisitos", "ats_keywords"):
        assert all(type(x) is str for x in dados[lista])


# ---------------------------------------------------------------------------
# Contrato e entradas degeneradas
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("entrada", ["", None, 12345, [], {}])
def test_contrato_exato_em_entradas_vazias_ou_invalidas(entrada):
    dados = extrair_vaga(entrada)
    _assert_contrato(dados)
    assert all(v == "" or v == [] for v in dados.values())


def test_texto_lixo_nao_inventa_campos():
    dados = extrair_vaga("lorem ipsum dolor sit amet\nqualquer texto sem informacao de vaga")
    _assert_contrato(dados)
    assert dados["empresa"] == ""
    assert dados["cargo"] == ""
    assert dados["stack"] == []
    assert dados["salario"] == ""
    assert dados["local"] == ""
    assert dados["requisitos"] == []


def test_constantes_do_contrato():
    assert SENIORIDADES == ("estágio", "jovem aprendiz", "trainee", "junior", "pleno", "sênior")
    assert MODALIDADES == ("remoto", "hibrido", "presencial")


# ---------------------------------------------------------------------------
# Empresa
# ---------------------------------------------------------------------------


def test_empresa_por_label_empresa():
    dados = extrair_vaga(
        "Empresa: Aurora Digital Ltda\n"
        "Estágio em Desenvolvimento Python\n"
        "São Paulo - SP"
    )
    _assert_contrato(dados)
    assert dados["empresa"] == "Aurora Digital Ltda"
    assert dados["cargo"] == "Estágio em Desenvolvimento Python"


def test_empresa_por_label_company():
    dados = extrair_vaga("Company: Northwind Systems\nVaga: Analista de Dados Júnior")
    assert dados["empresa"] == "Northwind Systems"
    assert dados["cargo"] == "Analista de Dados Júnior"


def test_empresa_por_primeira_linha_caixa_alta():
    dados = extrair_vaga(
        "ACME TECNOLOGIA\n"
        "Estágio em Engenharia de Dados\n"
        "Campinas/SP"
    )
    assert dados["empresa"] == "ACME TECNOLOGIA"


@pytest.mark.parametrize("titulo", ["ESTÁGIO EM PYTHON", "ESTAGIÁRIO DE TI", "JOVEM APRENDIZ EM TI", "ANALISTA JÚNIOR"])
def test_empresa_nao_confunde_titulo_da_vaga_com_empresa(titulo):
    dados = extrair_vaga(f"{titulo}\nRequisitos:\n- Conhecimento em Python\n- Boa comunicação")
    _assert_contrato(dados)
    assert dados["empresa"] == ""
    assert dados["cargo"] == titulo


# ---------------------------------------------------------------------------
# Cargo
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("linha", "esperado"),
    [
        ("Vaga: Estágio em Desenvolvimento Back-end", "Estágio em Desenvolvimento Back-end"),
        ("Cargo: Analista de Suporte Júnior", "Analista de Suporte Júnior"),
        ("Title: Desenvolvedor Python Pleno", "Desenvolvedor Python Pleno"),
        ("Vaga de Estagiário de TI", "Estagiário de TI"),
        ("Estágio em Power BI", "Estágio em Power BI"),
        ("Jovem Aprendiz de Informática", "Jovem Aprendiz de Informática"),
    ],
)
def test_cargo_por_label_ou_palavra_chave(linha, esperado):
    dados = extrair_vaga(f"Empresa: Exemplo Tech\n{linha}\nLocal: São Paulo - SP")
    assert dados["cargo"] == esperado


def test_cargo_ignora_linhas_de_secao():
    dados = extrair_vaga("Empresa: Exemplo Tech\nRequisitos: suporte a usuários\nLocal: São Paulo - SP")
    assert dados["cargo"] == ""


# ---------------------------------------------------------------------------
# Stack
# ---------------------------------------------------------------------------


def test_stack_tokens_especiais_ordem_e_sem_falsos_positivos():
    texto = (
        "Usamos C#, .NET, C++ e Node.js. Versionamento no GitHub, "
        "além de Java, JavaScript, SQL Server e PostgreSQL."
    )
    stack = extrair_vaga(texto)["stack"]
    assert stack == [
        "C#", ".NET", "C++", "Node.js", "GitHub",
        "Java", "JavaScript", "SQL Server", "PostgreSQL",
    ]
    assert "Git" not in stack  # GitHub não gera Git duplicado
    assert "SQL" not in stack  # SQL faz parte de SQL Server


def test_stack_csharp_antes_de_pontuacao_e_dotnet_distinto():
    stack = extrair_vaga("Experiência com C#. Também trabalhamos com .NET Core e C++:" )["stack"]
    assert stack == ["C#", ".NET", "C++"]


def test_stack_sem_duplicatas_e_ordem_deterministica():
    texto = "Python, Docker, Git, Python e Docker novamente"
    primeiro = extrair_vaga(texto)["stack"]
    segundo = extrair_vaga(texto)["stack"]
    assert primeiro == ["Python", "Docker", "Git"]
    assert primeiro == segundo


def test_stack_dicionario_abrangente():
    texto = (
        "Flask Django FastAPI MySQL SQLite NoSQL MongoDB Redis Kubernetes Linux "
        "Windows Excel Power BI Power Automate TypeScript React Angular HTML CSS "
        "AWS Azure GCP Oracle Spring PHP Laravel Pandas NumPy PySpark Databricks "
        "Selenium SAP"
    )
    stack = extrair_vaga(texto)["stack"]
    assert len(stack) == len(set(stack))
    for tecnologia in (
        "Flask", "Django", "FastAPI", "MySQL", "SQLite", "NoSQL", "MongoDB", "Redis",
        "Kubernetes", "Linux", "Windows", "Excel", "Power BI", "Power Automate",
        "TypeScript", "React", "Angular", "HTML", "CSS", "AWS", "Azure", "GCP",
        "Oracle", "Spring", "PHP", "Laravel", "Pandas", "NumPy", "PySpark",
        "Databricks", "Selenium", "SAP",
    ):
        assert tecnologia in stack


# ---------------------------------------------------------------------------
# Senioridade
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("Estágio em Desenvolvimento de Software", "estágio"),
        ("Estagiário(a) de TI", "estágio"),
        ("Jovem Aprendiz de Informática", "jovem aprendiz"),
        ("Vaga para aprendizes em tecnologia", "jovem aprendiz"),
        ("Trainee de Tecnologia", "trainee"),
        ("Analista Júnior de Suporte", "junior"),
        ("Analista junior de dados", "junior"),
        ("Desenvolvedor Pleno", "pleno"),
        ("Engenheiro Sênior de Software", "sênior"),
        ("Desenvolvedor senior Python", "sênior"),
        ("Auxiliar Administrativo", ""),
    ],
)
def test_senioridade(texto, esperado):
    assert extrair_vaga(texto)["senioridade"] == esperado


def test_aprendizagem_nao_classifica_como_jovem_aprendiz():
    assert extrair_vaga(
        "Estágio em BI\nCapacidade de aprendizagem rápida e vontade de aprender"
    )["senioridade"] == "estágio"
    assert extrair_vaga(
        "Auxiliar de TI\nPerfil com aprendizagem rápida e autonomia"
    )["senioridade"] == ""


def test_prioridade_de_senioridade_no_cargo():
    dados = extrair_vaga(
        "Empresa: Exemplo\n"
        "Estágio em TI\n"
        "Descrição: buscamos perfil júnior para atuar com suporte"
    )
    assert dados["senioridade"] == "estágio"


# ---------------------------------------------------------------------------
# Modalidade
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("Estágio em TI\nModalidade: Remoto", "remoto"),
        ("Estágio em TI\nHome Office", "remoto"),
        ("Estágio em TI\nTeletrabalho", "remoto"),
        ("Estágio em TI\nModalidade: Híbrido", "hibrido"),
        ("Estágio em TI\nModelo: Hibrido (2 dias no escritório)", "hibrido"),
        ("Estágio em TI\nRegime: Presencial", "presencial"),
        ("Estágio em TI\nOn-site", "presencial"),
        ("Estágio em TI\nRequisitos: Python", ""),
    ],
)
def test_modalidade(texto, esperado):
    assert extrair_vaga(texto)["modalidade"] == esperado


def test_hibrido_explicito_ganha_de_mencao_a_remoto():
    dados = extrair_vaga(
        "Estágio em Dados\n"
        "Modalidade: Híbrido\n"
        "Possibilidade de trabalho remoto em alguns dias da semana"
    )
    assert dados["modalidade"] == "hibrido"


# ---------------------------------------------------------------------------
# Salário
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("Salário: R$1.500", "R$ 1.500"),
        ("Salário: R$ 1.500.", "R$ 1.500"),
        ("Salário: R$ 1.500,00", "R$ 1.500,00"),
        ("Salário: R$ 1.500 a R$ 2.000", "R$ 1.500 - R$ 2.000"),
        ("Salário: R$ 1.500 até R$ 2.000", "R$ 1.500 - R$ 2.000"),
        ("Salário: R$ 1.500 - R$ 2.000.", "R$ 1.500 - R$ 2.000"),
        ("Estágio em TI sem info de remuneração", ""),
    ],
)
def test_salario(texto, esperado):
    assert extrair_vaga(texto)["salario"] == esperado


# ---------------------------------------------------------------------------
# Local
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("Local: São Paulo - SP", "São Paulo - SP"),
        ("Local: Campinas/SP", "Campinas - SP"),
        ("Local: Ribeirão Preto (SP)", "Ribeirão Preto - SP"),
        ("Cidade: Santos, SP", "Santos - SP"),
        ("Local: São Paulo, São Paulo, Brasil", "São Paulo - SP"),
        ("Local: Santos - SP (Híbrido)", "Santos - SP"),
        ("Vaga em Osasco, SP", "Osasco - SP"),
    ],
)
def test_local_com_uf(texto, esperado):
    assert extrair_vaga(texto)["local"] == esperado


def test_local_remoto_sem_cidade_e_desconhecido_presencial():
    assert extrair_vaga("Estágio em TI\nModalidade: Remoto")["local"] == "Remoto"
    assert extrair_vaga("Estágio em TI\nModelo: Presencial")["local"] == ""
    assert extrair_vaga("Estágio em TI\nLocal: Campinas")["local"] == "Campinas"


# ---------------------------------------------------------------------------
# Requisitos
# ---------------------------------------------------------------------------


def test_requisitos_sob_cabecalho_parando_antes_de_beneficios():
    dados = extrair_vaga(
        "Empresa: Exemplo Tech\n"
        "Estágio em TI\n"
        "Requisitos:\n"
        "• Cursando Análise e Desenvolvimento de Sistemas\n"
        "- Conhecimento em Python e SQL\n"
        "* Boa comunicação e trabalho em equipe\n"
        "1. Disponibilidade para atuar em São Paulo\n"
        "Benefícios:\n"
        "• Vale alimentação\n"
        "• Plano de saúde"
    )
    assert dados["requisitos"] == [
        "Cursando Análise e Desenvolvimento de Sistemas",
        "Conhecimento em Python e SQL",
        "Boa comunicação e trabalho em equipe",
        "Disponibilidade para atuar em São Paulo",
    ]


def test_requisitos_sem_marcadores_e_com_cabecalho_composto():
    dados = extrair_vaga(
        "Requisitos e qualificações:\n"
        "Conhecimentos em Python\n"
        "Experiência com SQL\n"
        "Conhecimentos em Python\n"
        "Benefícios\n"
        "Vale transporte"
    )
    assert dados["requisitos"] == ["Conhecimentos em Python", "Experiência com SQL"]


def test_requisitos_fallback_por_bullets():
    dados = extrair_vaga(
        "Empresa: Exemplo\n"
        "Estágio em Suporte\n"
        "• Atendimento a usuários\n"
        "• Suporte a redes\n"
        "• Organização e proatividade"
    )
    assert dados["requisitos"] == [
        "Atendimento a usuários",
        "Suporte a redes",
        "Organização e proatividade",
    ]


# ---------------------------------------------------------------------------
# ATS keywords / URL
# ---------------------------------------------------------------------------


def test_ats_keywords_combina_stack_soft_skills_e_dominio_sem_duplicar():
    dados = extrair_vaga(
        "Estágio em Desenvolvimento\n"
        "Python, SQL, API REST e SCRUM\n"
        "Boa comunicação, trabalho em equipe e proatividade\n"
        "Conhecimento em banco de dados e testes"
    )
    kws = dados["ats_keywords"]
    assert all(type(k) is str for k in kws)
    assert len(kws) == len({extrator_vagas._norm(k) for k in kws})
    for termo in ("Python", "SQL", "comunicação", "trabalho em equipe", "proatividade", "scrum", "api", "rest", "banco de dados", "testes"):
        assert termo in kws
    assert all(t in kws for t in dados["stack"])


def test_url_prioriza_parametro_depois_texto():
    assert extrair_vaga("texto", " https://example.com/vaga/1 ")["url"] == "https://example.com/vaga/1"
    assert extrair_vaga("Confira em (https://gupy.io/vagas/42).")["url"] == "https://gupy.io/vagas/42"
    assert extrair_vaga("Sem link nenhum")["url"] == ""


# ---------------------------------------------------------------------------
# Deduplicação / Gate / Localidade
# ---------------------------------------------------------------------------


def test_chave_dedup_e_hash_invariantes_a_caixa_acentos_espacos():
    a = {"empresa": "Acme Tecnologia", "cargo": "Estágio em Python", "local": "São Paulo - SP"}
    b = {"empresa": "  ACME   TECNOLOGIA ", "cargo": "estagio em python", "local": "sao paulo  sp"}
    assert chave_dedup(a) == chave_dedup(b) == "acme tecnologia|estagio em python|sao paulo sp"
    assert hash_vaga_extraida(a) == hash_vaga_extraida(b)
    assert re.fullmatch(r"[0-9a-f]{64}", hash_vaga_extraida(a))


def test_hash_muda_quando_empresa_cargo_ou_local_muda():
    base = {"empresa": "Acme", "cargo": "Estágio em TI", "local": "São Paulo - SP"}
    original = hash_vaga_extraida(base)
    for campo, novo in (("empresa", "Outra"), ("cargo", "Analista"), ("local", "Campinas - SP")):
        variante = {**base, campo: novo}
        assert hash_vaga_extraida(variante) != original


def test_chave_dedup_fallback_titulo_e_cidade():
    antigo = {"empresa": "Acme", "titulo": "Estágio", "cidade": "Campinas"}
    novo = {"empresa": "Acme", "cargo": "Estágio", "local": "Campinas"}
    assert chave_dedup(antigo) == chave_dedup(novo)


def test_validar_extracao_avisos_e_seguranca():
    assert validar_extracao({})  # nunca lança em dict incompleto
    assert all(type(x) is str for x in validar_extracao(None))

    vazios = validar_extracao({"empresa": "", "cargo": "", "senioridade": "", "local": ""})
    assert any("Empresa" in a for a in vazios)
    assert any("Cargo" in a for a in vazios)
    assert any("Local" in a and "São Paulo" in a for a in vazios)

    for sen in ("pleno", "sênior"):
        avisos = validar_extracao({"empresa": "Acme", "cargo": "Analista", "senioridade": sen, "local": "São Paulo - SP"})
        assert any("fora do foco" in a for a in avisos)

    fora_aparente = validar_extracao({"empresa": "Acme", "cargo": "Estágio", "senioridade": "estágio", "local": "Curitiba - PR"})
    assert any("Confira" in a and "Estado de São Paulo" in a for a in fora_aparente)
    assert not any("não identificado" in a for a in fora_aparente)

    assert validar_extracao({"empresa": "Acme", "cargo": "Estágio", "local": "Remoto"}) == []
    assert validar_extracao({"empresa": "Acme", "cargo": "Estágio", "local": "Campinas - SP"}) == []


def test_modulo_usa_apenas_stdlib_sem_rede():
    with open(extrator_vagas.__file__, encoding="utf-8") as f:
        fonte = f.read()
    arvore = ast.parse(fonte)
    modulos = set()
    for no in ast.walk(arvore):
        if isinstance(no, ast.Import):
            modulos.update(alias.name.split(".")[0] for alias in no.names)
        elif isinstance(no, ast.ImportFrom) and no.module:
            modulos.add(no.module.split(".")[0])
    assert modulos <= {"__future__", "hashlib", "re", "unicodedata"}
    # ignora docstring/comentários (que apenas documentam a proibição de rede)
    doc = ast.get_docstring(arvore, clean=False) or ""
    codigo = fonte.replace(doc, "")
    codigo = "\n".join(ln for ln in codigo.splitlines() if not ln.strip().startswith("#"))
    for proibido in ("requests", "urllib", "socket", "gemini", "google.generativeai", "smtplib", "http://"):
        assert proibido not in codigo.lower()


# ---------------------------------------------------------------------------
# Anúncios realistas (fictícios) — integração
# ---------------------------------------------------------------------------


def test_anuncio_linkedin_completo():
    dados = extrair_vaga(
        "ACME DIGITAL SOLUTIONS\n"
        "Estágio em Desenvolvimento Back-end\n"
        "Modalidade: Híbrido\n"
        "Local: São Paulo - SP\n"
        "Salário: R$ 1.500 a R$ 2.000\n"
        "\n"
        "Sobre a empresa\n"
        "Somos uma consultoria de tecnologia focada em produtos digitais.\n"
        "\n"
        "Requisitos:\n"
        "• Cursando Análise e Desenvolvimento de Sistemas\n"
        "• Conhecimento em Python e SQL\n"
        "• Experiência com Git e GitHub\n"
        "• Boa comunicação e trabalho em equipe\n"
        "\n"
        "Benefícios:\n"
        "• Vale alimentação\n"
        "• Plano de saúde\n"
        "https://www.linkedin.com/jobs/view/123456/"
    )
    _assert_contrato(dados)
    assert dados["empresa"] == "ACME DIGITAL SOLUTIONS"
    assert dados["cargo"] == "Estágio em Desenvolvimento Back-end"
    assert dados["stack"] == ["Python", "SQL", "Git", "GitHub"]
    assert dados["senioridade"] == "estágio"
    assert dados["modalidade"] == "hibrido"
    assert dados["salario"] == "R$ 1.500 - R$ 2.000"
    assert dados["local"] == "São Paulo - SP"
    assert len(dados["requisitos"]) == 4
    assert "comunicação" in dados["ats_keywords"]
    assert "trabalho em equipe" in dados["ats_keywords"]
    assert dados["url"] == "https://www.linkedin.com/jobs/view/123456/"
    assert validar_extracao(dados) == []


def test_anuncio_gupy_jovem_aprendiz():
    dados = extrair_vaga(
        "Empresa: Estrela Varejo S.A.\n"
        "Jovem Aprendiz de Tecnologia da Informação\n"
        "Cidade: Campinas/SP\n"
        "Modelo: Presencial\n"
        "R$ 1.200,00\n"
        "\n"
        "Requisitos e qualificações\n"
        "• Idade entre 16 e 24 anos\n"
        "• Cursando ensino médio ou técnico em informática\n"
        "• Conhecimentos básicos em Excel e Windows\n"
        "• Proatividade e organização\n"
        "\n"
        "Benefícios\n"
        "• Bolsa auxílio"
    )
    _assert_contrato(dados)
    assert dados["empresa"] == "Estrela Varejo S.A."
    assert dados["senioridade"] == "jovem aprendiz"
    assert dados["modalidade"] == "presencial"
    assert dados["local"] == "Campinas - SP"
    assert dados["salario"] == "R$ 1.200,00"
    assert dados["stack"] == ["Excel", "Windows"]
    assert len(dados["requisitos"]) == 4
    assert "proatividade" in dados["ats_keywords"]
    assert "organização" in dados["ats_keywords"]


def test_anuncio_indeed_sem_salario_e_sem_cidade():
    dados = extrair_vaga(
        "Estágio em Suporte de TI\n"
        "Empresa: Horizonte Logística\n"
        "\n"
        "Descrição da vaga\n"
        "Atuação presencial no suporte a usuários internos.\n"
        "Requisitos:\n"
        "- Conhecimento em redes e Windows\n"
        "- Boa comunicação"
    )
    _assert_contrato(dados)
    assert dados["empresa"] == "Horizonte Logística"
    assert dados["senioridade"] == "estágio"
    assert dados["modalidade"] == "presencial"
    assert dados["salario"] == ""
    assert dados["local"] == ""
    assert dados["requisitos"] == ["Conhecimento em redes e Windows", "Boa comunicação"]
    assert any("Local não identificado" in a for a in validar_extracao(dados))
