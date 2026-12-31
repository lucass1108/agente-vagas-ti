from __future__ import annotations

import pytest

from localizacao_taboao import ZONAS, avaliar_local


CHAVES = {
    "ajuste",
    "motivo",
    "zona",
    "faixa_distancia",
    "modalidade",
    "presencial_dias_semana",
    "presencial_diario",
}


def _assert_contrato(res: dict) -> None:
    assert isinstance(res, dict)
    assert set(res.keys()) == CHAVES
    assert isinstance(res["ajuste"], int)
    assert isinstance(res["motivo"], str)
    assert res["zona"] in ZONAS
    assert res["faixa_distancia"] in {"perto", "media", "longe", "remoto", "indefinida"}
    assert res["modalidade"] in {"Presencial", "Híbrido", "Remoto", "Não informado"}
    assert res["presencial_dias_semana"] is None or isinstance(res["presencial_dias_semana"], int)
    assert isinstance(res["presencial_diario"], bool)


def test_contrato_chaves_e_tipos():
    res = avaliar_local({"cidade": "Taboão da Serra, SP", "modalidade": "Presencial"})
    _assert_contrato(res)


def test_entrada_vazia_nao_quebra():
    res = avaliar_local({})
    _assert_contrato(res)
    assert res["zona"] in {"nao_informado", "remoto_sem_local"}


def test_none_valores_nao_quebra():
    res = avaliar_local({"cidade": None, "local": None, "modalidade": None, "descricao": None})
    _assert_contrato(res)


@pytest.mark.parametrize(
    "cidade",
    [
        "Taboão da Serra, SP",
        "Taboao da Serra - SP",
        "taboão da serra",
        "TABOAO DA SERRA, São Paulo",
    ],
)
def test_taboao_variantes_reconhecidas(cidade):
    r = avaliar_local({"cidade": cidade, "modalidade": "Híbrido"})
    _assert_contrato(r)
    assert r["zona"] == "taboao"
    assert r["faixa_distancia"] == "perto"
    assert "Taboão" in r["motivo"]


def test_taboao_maior_que_sp_barueri_campinas_santos_mesma_modalidade():
    taboao = avaliar_local({"cidade": "Taboão da Serra, SP", "modalidade": "Híbrido"})
    sp = avaliar_local({"cidade": "São Paulo, SP", "modalidade": "Híbrido"})
    barueri = avaliar_local({"cidade": "Barueri, SP", "modalidade": "Híbrido"})
    campinas = avaliar_local({"cidade": "Campinas, SP", "modalidade": "Híbrido"})
    santos = avaliar_local({"cidade": "Santos, SP", "modalidade": "Híbrido"})
    assert taboao["ajuste"] > sp["ajuste"]
    assert taboao["ajuste"] > barueri["ajuste"]
    assert taboao["ajuste"] > campinas["ajuste"]
    assert taboao["ajuste"] > santos["ajuste"]
    assert "Taboão" in taboao["motivo"]


def test_taboao_presencial_bonus_alto_e_perto():
    r = avaliar_local({"cidade": "Taboão da Serra", "modalidade": "Presencial"})
    assert r["zona"] == "taboao"
    assert r["ajuste"] >= 18
    assert r["faixa_distancia"] == "perto"
    assert "Taboão" in r["motivo"]


def test_taboao_nao_informado_positivo():
    r = avaliar_local({"cidade": "Taboão da Serra", "modalidade": "Não informado"})
    assert r["zona"] == "taboao"
    assert r["ajuste"] >= 14
    assert "Taboão" in r["motivo"]


@pytest.mark.parametrize(
    "cidade",
    ["Embu das Artes, SP", "Itapecerica da Serra - SP", "Cotia, SP", "Capão Redondo, São Paulo - SP"],
)
def test_vizinhos_perto_de_taboao(cidade):
    r = avaliar_local({"cidade": cidade, "modalidade": "Presencial"})
    _assert_contrato(r)
    assert r["zona"] == "vizinho_taboao"
    assert r["faixa_distancia"] == "perto"
    assert r["ajuste"] >= 11
    assert "perto de Taboão" in r["motivo"]


def test_vizinhos_menores_que_taboao_e_maiores_que_campinas_presencial():
    taboao = avaliar_local({"cidade": "Taboão da Serra, SP", "modalidade": "Presencial"})
    embu = avaliar_local({"cidade": "Embu das Artes, SP", "modalidade": "Presencial"})
    campinas_pres = avaliar_local({"cidade": "Campinas, SP", "modalidade": "Presencial"})
    campinas_ni = avaliar_local({"cidade": "Campinas, SP"})  # sem modalidade
    assert taboao["ajuste"] > embu["ajuste"]
    assert embu["ajuste"] > campinas_pres["ajuste"]
    assert embu["ajuste"] > campinas_ni["ajuste"] or embu["ajuste"] > campinas_pres["ajuste"]


@pytest.mark.parametrize("cidade", ["Campinas, SP", "Santos, SP", "Sorocaba, SP", "Jundiaí, SP", "São José dos Campos, SP"])
def test_interior_presencial_diario_penaliza_forte(cidade):
    r = avaliar_local({"cidade": cidade, "modalidade": "Presencial"})
    _assert_contrato(r)
    assert r["zona"] == "sp_interior_longe"
    assert r["ajuste"] <= -15
    assert r["presencial_diario"] is True
    assert "presencial diário longe" in r["motivo"]


def test_campinas_presencial_segunda_a_sexta_muito_negativo():
    r = avaliar_local({
        "cidade": "Campinas, SP",
        "modalidade": "Presencial",
        "descricao": "Atuação presencial de segunda a sexta no escritório",
    })
    assert r["ajuste"] <= -19
    assert r["presencial_diario"] is True
    assert "presencial diário longe" in r["motivo"]


@pytest.mark.parametrize("cidade", ["Campinas, São Paulo", "Santos, São Paulo"])
def test_interior_modalidade_nao_informada_nao_penaliza(cidade):
    r = avaliar_local({"cidade": cidade, "titulo": "Estágio TI", "descricao": "vaga de suporte"})
    _assert_contrato(r)
    assert r["zona"] == "sp_interior_longe"
    assert r["modalidade"] == "Não informado"
    assert r["ajuste"] >= 0
    assert r["presencial_diario"] is False
    campinas_pres = avaliar_local({"cidade": "Campinas, SP", "modalidade": "Presencial"})
    taboao = avaliar_local({"cidade": "Taboão da Serra, SP", "modalidade": "Não informado"})
    assert r["ajuste"] > campinas_pres["ajuste"]
    assert r["ajuste"] < taboao["ajuste"]


def test_campinas_hibrido_positivo_e_nao_diario():
    r = avaliar_local({"cidade": "Campinas, SP", "modalidade": "Híbrido"})
    campinas_pres = avaliar_local({"cidade": "Campinas, SP", "modalidade": "Presencial"})
    assert r["modalidade"] == "Híbrido"
    assert r["presencial_diario"] is False
    assert r["ajuste"] >= 0
    assert r["ajuste"] > campinas_pres["ajuste"]


def test_barueri_hibrido_positivo_e_nao_diario():
    r = avaliar_local({"cidade": "Barueri, SP", "modalidade": "Híbrido"})
    campinas_pres = avaliar_local({"cidade": "Campinas, SP", "modalidade": "Presencial"})
    assert r["zona"] == "grande_sp_media"
    assert r["modalidade"] == "Híbrido"
    assert r["presencial_diario"] is False
    assert r["ajuste"] > 0
    assert r["ajuste"] > campinas_pres["ajuste"]


@pytest.mark.parametrize(
    "vaga",
    [
        {"cidade": "São Paulo, SP", "modalidade": "Remoto"},
        {"cidade": "Campinas, SP", "remoto": True},
        {"cidade": "São Paulo, SP", "titulo": "Dev Python", "descricao": "trabalho 100% home office"},
    ],
)
def test_remoto_reconhecido_e_positivo(vaga):
    r = avaliar_local(vaga)
    _assert_contrato(r)
    assert r["modalidade"] == "Remoto"
    assert r["presencial_diario"] is False
    assert r["presencial_dias_semana"] == 0
    assert r["faixa_distancia"] == "remoto"
    assert r["ajuste"] > 0


def test_hibrido_3x_nao_e_presencial():
    r = avaliar_local({
        "cidade": "São Paulo, SP",
        "titulo": "Analista de Suporte",
        "descricao": "Modelo Híbrido: 3 dias presenciais e 2 dias home office",
    })
    _assert_contrato(r)
    assert r["modalidade"] == "Híbrido"
    assert r["modalidade"] != "Presencial"
    assert r["presencial_dias_semana"] == 3
    assert r["presencial_diario"] is False


def test_modalidade_explicita_tem_prioridade_sobre_texto_ambiguo():
    r = avaliar_local({
        "cidade": "São Paulo, SP",
        "modalidade": "Remoto",
        "descricao": "reuniões presenciais ocasionais no escritório",
    })
    assert r["modalidade"] == "Remoto"
    assert r["ajuste"] > 0


def test_workplace_type_hybrid_reconhecido():
    r = avaliar_local({"cidade": "São Paulo, SP", "workplaceType": "hybrid"})
    assert r["modalidade"] == "Híbrido"
    assert r["presencial_diario"] is False


def test_local_usado_quando_cidade_ausente():
    r = avaliar_local({"local": "Taboão da Serra - SP", "modalidade": "Presencial"})
    assert r["zona"] == "taboao"
    assert "Taboão" in r["motivo"]


def test_descricao_usada_para_achar_cidade_quando_cidade_vazia():
    r = avaliar_local({
        "cidade": "",
        "modalidade": "Presencial",
        "titulo": "Estágio em TI",
        "descricao": "Vaga presencial em Campinas/SP para suporte técnico.",
    })
    assert r["zona"] == "sp_interior_longe"
    assert "Campinas" in r["motivo"] or "campinas" in r["motivo"].lower()


def test_fora_de_sp_nao_quebra():
    r = avaliar_local({"cidade": "Curitiba - PR", "modalidade": "Presencial"})
    _assert_contrato(r)
    # não deve lançar exceção e deve retornar dict válido
    assert isinstance(r["ajuste"], int)


def test_sp_capital_nao_informado_motivo_e_ajuste():
    r = avaliar_local({"cidade": "São Paulo, SP", "titulo": "Estágio TI", "descricao": "vaga de suporte"})
    assert r["zona"] == "sp_capital"
    assert r["modalidade"] == "Não informado"
    assert r["ajuste"] >= 6
    assert r["motivo"] == "SP: São Paulo (modalidade não informada)"


def test_sp_capital_hibrido_positivo():
    r = avaliar_local({"cidade": "São Paulo - SP", "modalidade": "Híbrido"})
    assert r["zona"] == "sp_capital"
    assert r["ajuste"] >= 10
    assert r["faixa_distancia"] == "media"


def test_sp_capital_presencial_diario_moderado():
    r = avaliar_local({"cidade": "São Paulo, SP", "modalidade": "Presencial"})
    assert r["zona"] == "sp_capital"
    # presencial diário em SP capital não é perto de Taboão, mas não deve ser negativo forte
    assert 0 <= r["ajuste"] <= 8


def test_grande_sp_nao_informado_nao_negativo():
    r = avaliar_local({"cidade": "Osasco, SP", "titulo": "Suporte", "descricao": "atendimento"})
    assert r["zona"] == "grande_sp_media"
    assert r["modalidade"] == "Não informado"
    assert r["ajuste"] >= 0
    assert r["motivo"].startswith("SP: ")


def test_barueri_presencial_diario_penaliza():
    r = avaliar_local({"cidade": "Barueri, SP", "modalidade": "Presencial"})
    assert r["zona"] == "grande_sp_media"
    assert r["presencial_diario"] is True
    assert r["ajuste"] < 0
    assert "presencial" in r["motivo"].lower()


def test_texto_5x_presencial_detectado():
    r = avaliar_local({
        "cidade": "Campinas, SP",
        "modalidade": "Presencial",
        "descricao": "Modelo presencial 5x por semana",
    })
    assert r["presencial_dias_semana"] == 5
    assert r["presencial_diario"] is True
    assert r["ajuste"] <= -19


def test_remoto_sem_local():
    r = avaliar_local({"modalidade": "Remoto", "titulo": "Dev remoto"})
    assert r["modalidade"] == "Remoto"
    assert r["faixa_distancia"] == "remoto"
    assert r["ajuste"] > 0
    assert r["zona"] in {"remoto_sem_local", "nao_informado"}


def test_cidade_generica_sp_sem_detalhe():
    # "SP" sozinho é genérico; sem cidade e sem modalidade -> nao_informado
    r = avaliar_local({"cidade": "SP"})
    _assert_contrato(r)
    # não deve quebrar; resultado neutro/indefinido
    assert r["zona"] in {"nao_informado", "sp_capital"}


def test_sao_bernardo_do_campo_nao_confunde_com_sao_paulo():
    r = avaliar_local({"cidade": "São Bernardo do Campo, SP", "modalidade": "Híbrido"})
    assert r["zona"] == "grande_sp_media"
    assert "São Paulo (híbrido)" not in r["motivo"]


def test_comparativo_ordenacao_geral():
    # mesma modalidade (Híbrido) para comparação justa
    taboao = avaliar_local({"cidade": "Taboão da Serra, SP", "modalidade": "Híbrido"})
    vizinho = avaliar_local({"cidade": "Embu das Artes, SP", "modalidade": "Híbrido"})
    capital = avaliar_local({"cidade": "São Paulo, SP", "modalidade": "Híbrido"})
    medio = avaliar_local({"cidade": "Barueri, SP", "modalidade": "Híbrido"})
    longe_hibrido = avaliar_local({"cidade": "Campinas, SP", "modalidade": "Híbrido"})
    longe_presencial = avaliar_local({"cidade": "Campinas, SP", "modalidade": "Presencial"})
    santos_presencial = avaliar_local({"cidade": "Santos, SP", "modalidade": "Presencial"})

    assert taboao["ajuste"] > capital["ajuste"] > longe_presencial["ajuste"]
    assert taboao["ajuste"] > capital["ajuste"] > santos_presencial["ajuste"]
    assert vizinho["ajuste"] > medio["ajuste"]
    assert longe_hibrido["ajuste"] > longe_presencial["ajuste"]
    assert medio["ajuste"] > longe_presencial["ajuste"]
