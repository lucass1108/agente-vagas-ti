"""Avaliação de proximidade de Taboão da Serra e custo de deslocamento para o score (Etapa 1).

Módulo 100% puro e stdlib: NÃO importa `vagas_agent` (evita import circular) e não faz I/O.
Integração em `vagas_agent.calcula_score`:
- quando `sp_ok` é False: `vagas_agent` mantém `-25` e motivo `"fora da região"` (não chama este ajuste);
- quando `sp_ok` é True: soma `res["ajuste"]` ao score e inclui `res["motivo"]` em `motivos`.

Contrato de `avaliar_local(vaga: dict) -> dict`:
- `ajuste`: int (pontos a somar; negativo penaliza). Faixa esperada: -25 a +20.
- `motivo`: str curta em PT-BR (ex.: "Taboão da Serra (perto de casa, +20)" ou sem sinal — o supervisor
  não formata o sinal, então inclua o motivo descritivo sem depender de formatação externa).
- `zona`: str — "taboao" | "vizinho_taboao" | "sp_capital" | "grande_sp_media" | "sp_interior_longe" |
  "remoto_sem_local" | "nao_informado".
- `faixa_distancia`: str — "perto" | "media" | "longe" | "remoto" | "indefinida".
- `modalidade`: str — "Presencial" | "Híbrido" | "Remoto" | "Não informado" (lê `vaga["modalidade"]`
  ou `workplaceType`/`remoto`/texto; aceita também "hibrido", "hybrid", "on-site", "remote", "home office").
- `presencial_dias_semana`: int | None (ex.: 5 se detectar "5x presencial"/"presencial diário"/"segunda a sexta presencial";
  3 para híbrido "3x presencial"; None se não informado).
- `presencial_diario`: bool — True se modalidade Presencial e (frequência >= 4 ou "diário"/"todos os dias"/
  "5x"/"segunda a sexta"), ou Presencial sem frequência explicitamente reduzida (ex.: presencial comum conta
  como diário a menos que diga ex.: "2x presencial", "presencial 1x semana").

Regras de peso (Lucas, 31/12/2026: "pesando mais vagas perto de Taboão da Serra e perdendo ponto em presencial diário longe"):
- Taboão da Serra: maior bônus (ex.: +20 presencial/híbrido, +16 se modalidade não informada).
- Vizinhos imediatos (Embu das Artes, Itapecerica da Serra, Cotia, zona sul/sudoeste de SP como Capão Redondo,
  Campo Limpo, Morumbi, Jardim Ângela, Taboão da Serra região): bônus alto (+11 a +14), reduzido se presencial 5x longe? Não: vizinhos são perto.
- São Paulo capital (cidade "São Paulo" sem zona sul explícita): moderado positivo (+8 a +12; híbrido maior que presencial;
  modalidade não informada >= +6).
- Remoto: positivo estável (+12 a +14) quando `sp_ok` (o filtro de estado SP é do `vagas_agent`).
- Grande SP distância média (Osasco, Barueri, Santana de Parnaíba, Carapicuíba, Guarulhos, Santo André,
  São Caetano do Sul, Diadema, Mauá): híbrido/remoto positivos moderados (+6 a +12); presencial diário penaliza
  levemente (-4 a -10; mais negativo se 5x/semana explícito); modalidade NÃO informada neutra/levemente positiva (0 a +6).
- Longe no interior/litoral de SP (Campinas, Jundiaí, Sorocaba, Santos, São José dos Campos, Ribeirão Preto,
  Bauru, São José do Rio Preto, Piracicaba, Americana, etc.): presencial diário perde MUITO ponto (-15 a -22;
  mais severo se 5x explícito); híbrido pequeno bônus ou neutro (+1 a +5); modalidade NÃO informada positivo pequeno
  (+2 a +5) — NUNCA negativo grande quando modalidade não informada (Campinas modalidade não informada com
  python+sql precisa continuar score >= 35 no `calcula_score`, o que é fácil pois base+TI+stack já dá >= 60).
"""
from __future__ import annotations

import re
import unicodedata

ZONAS = (
    "taboao", "vizinho_taboao", "sp_capital", "grande_sp_media",
    "sp_interior_longe", "remoto_sem_local", "nao_informado",
)

# --- normalização ---


def _norm(text: str | None) -> str:
    if not text:
        return ""
    t = unicodedata.normalize("NFKD", str(text))
    t = "".join(ch for ch in t if not unicodedata.combining(ch))
    return t.lower().strip()


def _has(pattern: str, text: str) -> bool:
    return re.search(pattern, text) is not None


def _city_in(text: str, city: str) -> bool:
    """Match cidade como token/palavra (fronteiras por não-letra)."""
    if not city or not text:
        return False
    pat = r"(?<![a-z])" + re.escape(city) + r"(?![a-z])"
    return re.search(pat, text) is not None


# --- listas de cidades ---

_VIZINHOS_BAIRROS = (
    "capao redondo",
    "campo limpo",
    "jardim angela",
    "morumbi",
    "vila sonia",
    "butanta",
    "jaguare",
)

_GRANDE_SP_MEDIA = (
    "santana de parnaiba",
    "sao caetano do sul",
    "sao bernardo do campo",
    "francisco morato",
    "franco da rocha",
    "ribeirao pires",
    "mogi das cruzes",
    "carapicuiba",
    "guarulhos",
    "santo andre",
    "osasco",
    "barueri",
    "alphaville",
    "diadema",
    "maua",
    "itapevi",
    "jandira",
    "cajamar",
    "suzano",
    "poa",
    "aruja",
    "ferraz de vasconcelos",
    "itaquaquecetuba",
    "vargem grande paulista",
    "embu guacu",
    "mairipora",
    "santa isabel",
    "biritiba mirim",
)

_INTERIOR_LONGE = (
    "sao jose do rio preto",
    "sao jose dos campos",
    "braganca paulista",
    "santa barbara d'oeste",
    "santa barbara d oeste",
    "sao carlos",
    "sao vicente",
    "sao roque",
    "sao manuel",
    "sao sebastiao",
    "praia grande",
    "ribeirao preto",
    "presidente prudente",
    "pindamonhangaba",
    "guaratingueta",
    "americana",
    "araraquara",
    "aracatuba",
    "atibaia",
    "bauru",
    "bertioga",
    "birigui",
    "botucatu",
    "campinas",
    "catanduva",
    "cruzeiro",
    "cubatao",
    "franca",
    "guaruja",
    "hortolandia",
    "indaiatuba",
    "itanhaem",
    "itapetininga",
    "itatiba",
    "jacarei",
    "jau",
    "jundiai",
    "leme",
    "limeira",
    "lins",
    "lorena",
    "marilia",
    "matao",
    "mogi guacu",
    "mogi mirim",
    "mongagua",
    "ourinhos",
    "paulinia",
    "peruibe",
    "piracicaba",
    "pirassununga",
    "porto feliz",
    "registro",
    "rio claro",
    "salto",
    "santos",
    "sertaozinho",
    "sorocaba",
    "sumare",
    "tatui",
    "taubate",
    "tupa",
    "valinhos",
    "vinhedo",
    "votorantim",
    "votuporanga",
    "amparo",
    "avare",
    "barretos",
    "bebedouro",
    "caraguatatuba",
    "fernandopolis",
    "ibiuna",
    "iguape",
    "itapira",
    "itapeva",
    "itu",
    "jaboticabal",
    "jaguariuna",
    "lencois paulista",
    "mococa",
    "olimpia",
    "penapolis",
    "santa cruz do rio pardo",
    "taquaritinga",
    "ubatuba",
    "andradina",
    "assis",
    "dracena",
    "ituverava",
    "jales",
    "holambra",
    "sarapui",
    "piedade",
    "varzea paulista",
    "nova odessa",
    "socorro",
    "cerquilho",
    "itai",
    "paranapanema",
    "barra bonita",
    "nazare paulista",
    "capao bonito",
    "boituva",
    "cacapava",
    "campos do jordao",
    "garca",
    "getulina",
)

_CIDADES_SP_AGENTE = {
    "sao paulo", "guarulhos", "campinas", "sao bernardo do campo", "santo andre",
    "osasco", "sao jose dos campos", "ribeirao preto", "sorocaba", "santos", "maua",
    "sao caetano do sul", "diadema", "jundiai", "piracicaba", "mogi das cruzes",
    "carapicuiba", "bauru", "barueri", "suzano", "taboao da serra", "taubate",
    "praia grande", "sao vicente", "franca",
    "limeira", "mogi guacu", "itapetininga", "jacarei", "cotia", "itapevi", "sumare",
    "varzea paulista", "santana de parnaiba", "embu das artes", "cajamar",
    "itanhaem", "mongagua", "peruibe", "bertioga", "guaruja", "cubatao", "votorantim",
    "salto", "indaiatuba", "itapira", "mogi mirim", "rio claro", "araras",
    "leme", "pirassununga", "sao carlos", "sertaozinho", "barretos", "bebedouro",
    "catanduva", "sao jose do rio preto", "presidente prudente",
    "marilia", "botucatu", "ourinhos", "assis", "aracatuba", "birigui", "tupa",
    "penapolis", "lins", "jaboticabal", "matao", "barra bonita", "iguape",
    "itapeva", "sao roque", "holambra", "atibaia", "braganca paulista",
    "vinhedo", "valinhos", "paulinia", "hortolandia", "americana",
    "santa barbara d'oeste", "nova odessa", "amparo", "socorro", "porto feliz",
    "tatui", "cerquilho", "sao manuel", "avare", "itai", "paranapanema",
    "guaratingueta", "lorena", "pindamonhangaba", "cruzeiro", "ribeirao pires",
    "santa isabel", "biritiba mirim", "ferraz de vasconcelos", "poa", "aruja",
    "francisco morato", "franco da rocha", "mairipora", "nazare paulista",
    "vargem grande paulista", "sarapui", "ibiuna", "piedade",
}

_CIDADES_SP_CONHECIDAS_NAO_LONGE = {
    "sao paulo", "taboao da serra", "embu das artes", "embu", "itapecerica da serra", "cotia",
    "osasco", "barueri", "santana de parnaiba", "carapicuiba", "guarulhos",
    "santo andre", "sao caetano do sul", "sao bernardo do campo", "diadema", "maua",
    "mogi das cruzes", "ribeirao pires", "itapevi", "jandira", "cajamar", "suzano",
    "poa", "francisco morato", "franco da rocha", "aruja", "ferraz de vasconcelos",
    "itaquaquecetuba", "vargem grande paulista", "mairipora", "santa isabel",
    "biritiba mirim", "embu guacu",
}


def _labelize_city(name_norm: str) -> str:
    labels = {
        "santana de parnaiba": "Santana de Parnaíba",
        "sao caetano do sul": "São Caetano do Sul",
        "sao bernardo do campo": "São Bernardo do Campo",
        "francisco morato": "Francisco Morato",
        "franco da rocha": "Franco da Rocha",
        "ribeirao pires": "Ribeirão Pires",
        "mogi das cruzes": "Mogi das Cruzes",
        "carapicuiba": "Carapicuíba",
        "guarulhos": "Guarulhos",
        "santo andre": "Santo André",
        "osasco": "Osasco",
        "barueri": "Barueri",
        "alphaville": "Barueri (Alphaville)",
        "diadema": "Diadema",
        "maua": "Mauá",
        "itapevi": "Itapevi",
        "jandira": "Jandira",
        "cajamar": "Cajamar",
        "suzano": "Suzano",
        "poa": "Poá",
        "aruja": "Arujá",
        "ferraz de vasconcelos": "Ferraz de Vasconcelos",
        "itaquaquecetuba": "Itaquaquecetuba",
        "vargem grande paulista": "Vargem Grande Paulista",
        "embu guacu": "Embu-Guaçu",
        "sao jose do rio preto": "São José do Rio Preto",
        "sao jose dos campos": "São José dos Campos",
        "braganca paulista": "Bragança Paulista",
        "santa barbara d'oeste": "Santa Bárbara d'Oeste",
        "santa barbara d oeste": "Santa Bárbara d'Oeste",
        "sao carlos": "São Carlos",
        "sao vicente": "São Vicente",
        "sao roque": "São Roque",
        "sao manuel": "São Manuel",
        "sao sebastiao": "São Sebastião",
        "praia grande": "Praia Grande",
        "ribeirao preto": "Ribeirão Preto",
        "presidente prudente": "Presidente Prudente",
        "pindamonhangaba": "Pindamonhangaba",
        "guaratingueta": "Guaratinguetá",
        "americana": "Americana",
        "araraquara": "Araraquara",
        "aracatuba": "Araçatuba",
        "atibaia": "Atibaia",
        "bauru": "Bauru",
        "bertioga": "Bertioga",
        "birigui": "Birigui",
        "botucatu": "Botucatu",
        "campinas": "Campinas",
        "catanduva": "Catanduva",
        "cruzeiro": "Cruzeiro",
        "cubatao": "Cubatão",
        "franca": "Franca",
        "guaruja": "Guarujá",
        "hortolandia": "Hortolândia",
        "indaiatuba": "Indaiatuba",
        "itanhaem": "Itanhaém",
        "itapetininga": "Itapetininga",
        "itatiba": "Itatiba",
        "jacarei": "Jacareí",
        "jau": "Jaú",
        "jundiai": "Jundiaí",
        "leme": "Leme",
        "limeira": "Limeira",
        "lins": "Lins",
        "lorena": "Lorena",
        "marilia": "Marília",
        "matao": "Matão",
        "mogi guacu": "Mogi Guaçu",
        "mogi mirim": "Mogi Mirim",
        "mongagua": "Mongaguá",
        "ourinhos": "Ourinhos",
        "paulinia": "Paulínia",
        "peruibe": "Peruíbe",
        "piracicaba": "Piracicaba",
        "pirassununga": "Pirassununga",
        "porto feliz": "Porto Feliz",
        "registro": "Registro",
        "rio claro": "Rio Claro",
        "salto": "Salto",
        "santos": "Santos",
        "sertaozinho": "Sertãozinho",
        "sorocaba": "Sorocaba",
        "sumare": "Sumaré",
        "tatui": "Tatuí",
        "taubate": "Taubaté",
        "tupa": "Tupã",
        "valinhos": "Valinhos",
        "vinhedo": "Vinhedo",
        "votorantim": "Votorantim",
        "votuporanga": "Votuporanga",
        "amparo": "Amparo",
        "avare": "Avaré",
        "barretos": "Barretos",
        "bebedouro": "Bebedouro",
        "caraguatatuba": "Caraguatatuba",
        "fernandopolis": "Fernandópolis",
        "ibiuna": "Ibiúna",
        "iguape": "Iguape",
        "itapira": "Itapira",
        "itapeva": "Itapeva",
        "itu": "Itu",
        "jaboticabal": "Jaboticabal",
        "jaguariuna": "Jaguariúna",
        "lencois paulista": "Lençóis Paulista",
        "mococa": "Mococa",
        "olimpia": "Olímpia",
        "penapolis": "Penápolis",
        "santa cruz do rio pardo": "Santa Cruz do Rio Pardo",
        "taquaritinga": "Taquaritinga",
        "ubatuba": "Ubatuba",
        "andradina": "Andradina",
        "assis": "Assis",
        "dracena": "Dracena",
        "ituverava": "Ituverava",
        "jales": "Jales",
        "embu das artes": "Embu das Artes",
        "embu": "Embu das Artes",
        "itapecerica da serra": "Itapecerica da Serra",
        "mairipora": "Mairiporã",
        "santa isabel": "Santa Isabel",
        "biritiba mirim": "Biritiba Mirim",
        "nazare paulista": "Nazaré Paulista",
        "sarapui": "Sarapuí",
        "piedade": "Piedade",
        "varzea paulista": "Várzea Paulista",
        "nova odessa": "Nova Odessa",
        "socorro": "Socorro",
        "cerquilho": "Cerquilho",
        "itai": "Itaí",
        "paranapanema": "Paranapanema",
        "barra bonita": "Barra Bonita",
        "holambra": "Holambra",
        "capao bonito": "Capão Bonito",
        "boituva": "Boituva",
        "cacapava": "Caçapava",
        "campos do jordao": "Campos do Jordão",
        "garca": "Garça",
        "getulina": "Getulina",
    }
    return labels.get(name_norm, name_norm.title())


def _labelize_bairro(bairro_norm: str) -> str:
    labels = {
        "capao redondo": "Capão Redondo",
        "campo limpo": "Campo Limpo",
        "jardim angela": "Jardim Ângela",
        "morumbi": "Morumbi",
        "vila sonia": "Vila Sônia",
        "butanta": "Butantã",
        "jaguare": "Jaguaré",
    }
    return labels.get(bairro_norm, bairro_norm.title())


def _labelize_raw(cn: str) -> str:
    first = cn.split(",")[0].split(" - ")[0].strip()
    if not first:
        return ""
    return " ".join(w.capitalize() for w in first.split())


def _extract_city_norm(vaga: dict) -> str:
    for key in ("cidade", "local"):
        raw = vaga.get(key)
        if raw is None:
            continue
        n = _norm(str(raw))
        if not n:
            continue
        if n in {"brasil", "brazil"}:
            continue
        if n in {"sp"}:
            # genérico; só aceita se indicar capital explicitamente
            continue
        # "sp - capital" / "capital - sp"
        if ("capital" in n) and ("sp" in n or "sao paulo" in n):
            return "sao paulo"
        # aceita inclusive "sao paulo" (capital) como localização
        return n

    blob = _norm(str(vaga.get("titulo") or "")) + " " + _norm(str(vaga.get("descricao") or vaga.get("description") or "")[:400])
    if blob.strip():
        found = _find_known_city_in_text(blob)
        if found:
            return found

    # fallback: se cidade/local era "sao paulo" ou "sp" sozinho
    for key in ("cidade", "local"):
        raw = vaga.get(key)
        n = _norm(str(raw)) if raw is not None else ""
        if n == "sao paulo":
            return n
        if "capital" in n and "sp" in n:
            return "sao paulo"
    return ""


def _find_known_city_in_text(blob: str) -> str:
    candidates: list[str] = ["taboao da serra", "embu das artes", "itapecerica da serra", "cotia"]
    for c in sorted(list(_INTERIOR_LONGE) + list(_GRANDE_SP_MEDIA) + list(_VIZINHOS_BAIRROS), key=len, reverse=True):
        candidates.append(_norm(c))
    candidates.append("embu")
    # dedupe preservando ordem
    seen: set[str] = set()
    ordered: list[str] = []
    for c in candidates:
        if c and c not in seen:
            seen.add(c)
            ordered.append(c)
    ordered.sort(key=len, reverse=True)
    for c in ordered:
        if c == "embu":
            if _city_in(blob, "embu das artes"):
                return "embu das artes"
            if _city_in(blob, "embu") and not _city_in(blob, "embu guacu"):
                return "embu"
            continue
        if c == "sao paulo":
            continue
        if _city_in(blob, c):
            return c
    if _is_sao_paulo_capital(blob):
        return "sao paulo"
    return ""


def _is_sao_paulo_capital(text: str) -> bool:
    if not _city_in(text, "sao paulo"):
        return False
    if _city_in(text, "sao paulo das missoes") or _city_in(text, "morro de sao paulo"):
        return False
    # Se outra cidade conhecida aparece como primeiro token, não é capital.
    # Ex.: "campinas, sao paulo" / "santos - sao paulo" -> a cidade é Campinas/Santos.
    first = re.split(r"\s*[,\-/|]\s*", text.strip())[0].strip()
    if first and first != "sao paulo" and not first.startswith("sao paulo "):
        # primeiro token é outra cidade; só é capital se o primeiro token NÃO for uma cidade conhecida
        # (ex.: "sp - capital" não tem outra cidade)
        other_known = _find_any_known_city(first)
        if other_known and other_known != "sao paulo":
            return False
    return True


def _find_any_known_city(text: str) -> str:
    """Retorna nome normalizado de cidade SP conhecida encontrada no texto, ou ''."""
    if not text:
        return ""
    # ordem: nomes compostos longos primeiro
    all_names = (
        ["taboao da serra", "embu das artes", "itapecerica da serra"]
        + sorted([_norm(n) for n in _INTERIOR_LONGE], key=len, reverse=True)
        + sorted([_norm(n) for n in _GRANDE_SP_MEDIA if n != "alphaville"], key=len, reverse=True)
        + ["cotia", "embu"]
    )
    seen: set[str] = set()
    for name in all_names:
        if name in seen or not name:
            continue
        seen.add(name)
        if name == "embu":
            if _city_in(text, "embu das artes"):
                return "embu das artes"
            if _city_in(text, "embu") and not _city_in(text, "embu guacu"):
                return "embu"
            continue
        if _city_in(text, name):
            return name
    if _city_in(text, "sao paulo") and not _city_in(text, "sao paulo das missoes"):
        # só retorna sao paulo se realmente for o primeiro/único
        return "sao paulo"
    return ""


def _detect_zone(cidade_norm: str) -> tuple[str, str]:
    """Retorna (zona, cidade_label)."""
    cn = cidade_norm or ""

    if _city_in(cn, "taboao da serra") or _city_in(cn, "taboao"):
        return "taboao", "Taboão da Serra"

    # Vizinhos (cidades)
    if _city_in(cn, "embu das artes"):
        return "vizinho_taboao", "Embu das Artes"
    if _city_in(cn, "embu") and not _city_in(cn, "embu guacu"):
        # "embu" como cidade inteira ou começo
        # já normalizado sem acento; "embu guacu" já excluído
        return "vizinho_taboao", "Embu das Artes"
    if _city_in(cn, "itapecerica da serra") or _city_in(cn, "itapecerica"):
        return "vizinho_taboao", "Itapecerica da Serra"
    if _city_in(cn, "cotia"):
        return "vizinho_taboao", "Cotia"

    # Bairros/zona sul/sudoeste próximos
    for b in _VIZINHOS_BAIRROS:
        if _city_in(cn, b):
            return "vizinho_taboao", _labelize_bairro(b)

    # Capital SP (antes de interior)
    if _is_sao_paulo_capital(cn):
        return "sp_capital", "São Paulo"

    # Alphaville -> Barueri
    if _city_in(cn, "alphaville"):
        return "grande_sp_media", "Barueri (Alphaville)"

    # Grande SP média
    for name in sorted(_GRANDE_SP_MEDIA, key=len, reverse=True):
        if name == "alphaville":
            continue
        if _city_in(cn, name):
            return "grande_sp_media", _labelize_city(name)

    # Interior/litoral longe
    for name in sorted(_INTERIOR_LONGE, key=len, reverse=True):
        nn = _norm(name)
        if _city_in(cn, nn):
            return "sp_interior_longe", _labelize_city(nn)

    # Fallback: cidade conhecida do CIDADES_SP do agente que não caiu nos grupos acima -> interior longe
    for name in sorted(_CIDADES_SP_AGENTE, key=len, reverse=True):
        if name in _CIDADES_SP_CONHECIDAS_NAO_LONGE:
            continue
        if _city_in(cn, name):
            return "sp_interior_longe", _labelize_city(name)

    if not cn:
        return "nao_informado", ""

    return "nao_informado", _labelize_raw(cn)


# --- modalidade e frequência ---

def _detect_modalidade(vaga: dict) -> str:
    # 1) modalidade explícita
    mod = vaga.get("modalidade")
    if mod is not None and str(mod).strip():
        m = _norm(str(mod))
        if "hibrid" in m:
            return "Híbrido"
        if "remot" in m or "home office" in m or "home-office" in m:
            return "Remoto"
        if "presencial" in m or "on-site" in m or "onsite" in m or "on site" in m:
            return "Presencial"
        if "nao informado" in m or "não informado" in str(mod).lower() or m == "n/a":
            return "Não informado"
        # se veio algo não reconhecido mas não vazio, tenta texto depois

    # 2) workplaceType
    wt = vaga.get("workplaceType")
    if wt is not None and str(wt).strip():
        w = _norm(str(wt))
        if "hybrid" in w or "hibrid" in w:
            return "Híbrido"
        if "remote" in w or "home" in w:
            return "Remoto"
        if "on-site" in w or "onsite" in w or "on site" in w or "presencial" in w:
            return "Presencial"

    # 2b) remoto bool
    remoto_flag = vaga.get("remoto")
    if remoto_flag is True:
        # só usa se não houver sinal forte de presencial no campo modalidade (já tratado acima)
        return "Remoto"

    # 3) texto
    blob = " ".join([
        str(vaga.get("titulo") or ""),
        str(vaga.get("descricao") or vaga.get("description") or ""),
    ])
    b = _norm(blob)

    # híbrido tem prioridade sobre "presencial" solto
    has_hibrido = bool(_has(r"\bhibrid", b)) or "modelo hibrido" in b
    has_remoto = bool(_has(r"\bremoto\b", b)) or "home office" in b or "home-office" in b or "100% remoto" in b
    has_presencial = bool(_has(r"\bpresencial\b", b)) or bool(_has(r"\bon[- ]?site\b", b))

    # "100% presencial" sem remoto explicito -> presencial
    if "100% presencial" in b and not has_remoto:
        return "Presencial"

    if has_hibrido:
        return "Híbrido"
    # "3 dias presenciais..." sem palavra hibrido mas com home office/ remoto dias = hibrido
    if has_presencial and (has_remoto or _has(r"\d\s*(?:dias?)?\s*(?:home\s*office|remoto)", b)):
        return "Híbrido"
    if has_presencial and _has(r"\bhome\s*office\b", b):
        return "Híbrido"
    if has_remoto:
        return "Remoto"
    if has_presencial:
        return "Presencial"

    return "Não informado"


def _extract_presencial_info(vaga: dict, modalidade: str) -> tuple[int | None, bool]:
    """Retorna (presencial_dias_semana, presencial_diario)."""
    blob = " ".join([
        str(vaga.get("titulo") or ""),
        str(vaga.get("descricao") or vaga.get("description") or ""),
        str(vaga.get("modalidade") or ""),
    ])
    b = _norm(blob)

    if modalidade == "Remoto":
        return 0, False

    # detectar número de dias presenciais
    dias: int | None = None
    # padrões: "3x presencial", "3 vezes presencial", "3 dias presenciais"
    m = re.search(r"(\d+)\s*(?:x|vezes)\s*(?:por\s+semana\s*)?(?:na\s+semana\s*)?(?:presencial|no\s+escritorio|no\s+office)?", b)
    if m:
        # só aceita se contexto indica presencial/semana ou número pequeno (1-6)
        n = int(m.group(1))
        if 1 <= n <= 6:
            # validar contexto: "3x" isolado pode ser outra coisa, mas em vagas geralmente é presencial
            # se tiver "presencial"/"hibrido"/"escritorio"/"semana" perto, confia
            around = b[max(0, m.start() - 20): m.end() + 40]
            if any(k in around for k in ["presencial", "hibrid", "escritorio", "office", "semana", "dia"]):
                dias = n
            elif n <= 5:
                # números como "3x" em contexto de modalidade
                dias = n
    if dias is None:
        m2 = re.search(r"presencial\s*(\d+)\s*(?:x|vezes|dias?)", b)
        if m2:
            n = int(m2.group(1))
            if 1 <= n <= 6:
                dias = n
    if dias is None:
        m3 = re.search(r"(\d+)\s*dias?\s*(?:presenciais|presencial|no\s+escritorio)", b)
        if m3:
            n = int(m3.group(1))
            if 1 <= n <= 6:
                dias = n

    # sinais de diário/5x
    diario_sinal = bool(
        _has(r"\b5\s*x\b", b)
        or _has(r"\b5\s*dias?\b", b)
        or "presencial diario" in b
        or "diario presencial" in b
        or "todos os dias" in b
        or "segunda a sexta presencial" in b
        or "segunda a sexta" in b and "presencial" in b and not _has(r"\bhibrid", b)
        or "presencial de segunda" in b
    )
    if diario_sinal and (dias is None or dias >= 5):
        dias = 5

    if modalidade == "Híbrido":
        if dias is not None and dias >= 4:
            # híbrido 4x/5x é quase presencial
            return dias, False
        return dias, False

    if modalidade == "Presencial":
        if dias is not None:
            if dias <= 2:
                return dias, False
            if dias >= 4:
                return dias, True
            # 3 dias presenciais explícito mas modalidade dita presencial (raro) -> tratar como não diário
            return dias, False
        # presencial sem frequência explícita => diário por padrão
        return None, True

    # Não informado
    if dias is not None:
        if dias >= 4:
            return dias, True
        return dias, False
    # sem sinal
    return None, False


# --- avaliação principal ---

def _is_sp_context(cidade_norm: str, vaga: dict) -> bool:
    """Heurística: há sinal de que é em SP (útil quando cidade não mapeada)."""
    cn = cidade_norm or ""
    if _has(r"\bsp\b", cn) or "sao paulo" in cn:
        return True
    # sufixo " - sp" / ", sp"
    for key in ("cidade", "local"):
        raw = _norm(str(vaga.get(key) or ""))
        if re.search(r"[,/\-]\s*sp\b", raw) or raw.endswith(" sp"):
            return True
    return False


def avaliar_local(vaga: dict) -> dict:
    """Avalia a localização da vaga em relação a Taboão da Serra (SP).

    Retorna dict com: ajuste, motivo, zona, faixa_distancia, modalidade,
    presencial_dias_semana, presencial_diario. Ver docstring do módulo.
    """
    vaga = vaga or {}

    modalidade = _detect_modalidade(vaga)
    presencial_dias, presencial_diario = _extract_presencial_info(vaga, modalidade)

    cidade_norm = _extract_city_norm(vaga)
    zona, cidade_label = _detect_zone(cidade_norm)

    # Se modalidade Remoto e não há cidade reconhecida, zona remoto_sem_local
    if modalidade == "Remoto" and zona == "nao_informado" and not cidade_norm:
        zona = "remoto_sem_local"

    # Se cidade não reconhecida mas parece ser SP, tratar como nao_informado (não penalizar pesado)
    # (mantém zona nao_informado e ajuste neutro/leve mais abaixo)

    # Calcular ajuste/motivo/faixa
    if modalidade == "Remoto":
        faixa = "remoto"
        presencial_dias = 0
        presencial_diario = False
        if zona == "taboao":
            ajuste = 16
            motivo = "Taboão da Serra (remoto, perto de casa)"
        elif zona == "vizinho_taboao":
            ajuste = 14
            motivo = f"{cidade_label} (remoto, perto de Taboão)"
        elif zona == "sp_capital":
            ajuste = 13
            motivo = "remoto (São Paulo)"
        elif zona == "grande_sp_media":
            ajuste = 13
            motivo = f"remoto ({cidade_label})"
        elif zona == "sp_interior_longe":
            ajuste = 13
            motivo = f"remoto ({cidade_label})"
        elif zona == "remoto_sem_local":
            ajuste = 13
            motivo = "remoto (sem local informado)"
        else:
            ajuste = 13
            motivo = f"remoto ({cidade_label})" if cidade_label else "remoto (local não informado)"
        return _result(ajuste, motivo, zona, faixa, modalidade, presencial_dias, presencial_diario)

    # Não-remoto: decidir por zona
    if zona == "taboao":
        faixa = "perto"
        if modalidade == "Híbrido":
            ajuste = 20
            motivo = "Taboão da Serra (híbrido, perto de casa)"
        elif modalidade == "Presencial":
            ajuste = 20
            motivo = "Taboão da Serra (presencial, perto de casa)"
            # presencial em Taboão não é penalizado; diário ok
        else:  # Não informado
            ajuste = 16
            motivo = "Taboão da Serra (perto de casa)"
        return _result(ajuste, motivo, zona, faixa, modalidade, presencial_dias, presencial_diario)

    if zona == "vizinho_taboao":
        faixa = "perto"
        if modalidade == "Híbrido":
            ajuste = 14
            motivo = f"{cidade_label} (híbrido, perto de Taboão)"
        elif modalidade == "Presencial":
            ajuste = 13
            motivo = f"{cidade_label} (presencial, perto de Taboão)"
        else:
            ajuste = 12
            motivo = f"{cidade_label} (perto de Taboão)"
        return _result(ajuste, motivo, zona, faixa, modalidade, presencial_dias, presencial_diario)

    if zona == "sp_capital":
        if modalidade == "Híbrido":
            faixa = "media"
            # 4x presencial reduz um pouco
            if presencial_dias is not None and presencial_dias >= 4:
                ajuste = 10
            else:
                ajuste = 12
            motivo = "SP capital (híbrido)"
        elif modalidade == "Presencial":
            faixa = "media"
            if presencial_diario or (presencial_dias is not None and presencial_dias >= 5):
                ajuste = 4
                motivo = "SP capital (presencial diário)"
            elif presencial_dias is not None and presencial_dias >= 4:
                ajuste = 4
                motivo = "SP capital (presencial diário)"
            else:
                # presencial sem frequência explícita conta como diário segundo contrato,
                # mas o peso para SP capital fica em +4; se não diário explícito (raro) +7
                if presencial_diario:
                    ajuste = 4
                    motivo = "SP capital (presencial diário)"
                else:
                    ajuste = 7
                    motivo = "SP capital (presencial)"
        else:
            faixa = "indefinida"
            ajuste = 9
            motivo = "SP: São Paulo (modalidade não informada)"
        return _result(ajuste, motivo, zona, faixa, modalidade, presencial_dias, presencial_diario)

    if zona == "grande_sp_media":
        if modalidade == "Híbrido":
            faixa = "media"
            if presencial_dias is not None and presencial_dias <= 2:
                ajuste = 8
            else:
                ajuste = 7
            motivo = f"{cidade_label} (híbrido, distância média)"
        elif modalidade == "Presencial":
            faixa = "media"
            if presencial_dias is not None and presencial_dias <= 2:
                ajuste = 2
                presencial_diario = False
                motivo = f"{cidade_label} (presencial {presencial_dias}x/semana, distância média)"
            elif presencial_diario:
                # 5x/diário explícito -> -8; default presencial sem freq -> -6
                if presencial_dias is not None and presencial_dias >= 5:
                    ajuste = -8
                elif _has_diario_explicito(vaga):
                    ajuste = -8
                else:
                    # presencial sem frequência explícita conta como diário (contrato) => -6
                    ajuste = -6
                motivo = f"{cidade_label} (presencial diário a distância média de Taboão)"
            else:
                # presencial mas não marcado diário (ex.: 3 dias) — tratar como parcial
                if presencial_dias is not None and presencial_dias <= 3:
                    ajuste = 2
                    motivo = f"{cidade_label} (presencial parcial, distância média)"
                else:
                    ajuste = -6
                    presencial_diario = True
                    motivo = f"{cidade_label} (presencial diário a distância média de Taboão)"
        else:
            faixa = "indefinida"
            ajuste = 6
            motivo = f"SP: {cidade_label} (modalidade não informada)"
        return _result(ajuste, motivo, zona, faixa, modalidade, presencial_dias, presencial_diario)

    if zona == "sp_interior_longe":
        if modalidade == "Híbrido":
            faixa = "media"
            ajuste = 3
            motivo = f"{cidade_label} (híbrido, longe de Taboão)"
            return _result(ajuste, motivo, zona, faixa, modalidade, presencial_dias, False)
        elif modalidade == "Presencial":
            faixa = "longe"
            if presencial_dias is not None and presencial_dias <= 2:
                ajuste = -4
                motivo = f"{cidade_label} (presencial parcial longe de Taboão)"
                return _result(ajuste, motivo, zona, faixa, modalidade, presencial_dias, False)
            # diário (default)
            if presencial_dias is not None and presencial_dias >= 5:
                ajuste = -20
            elif _has_diario_explicito(vaga):
                ajuste = -20
            else:
                # presencial sem frequência explícita = diário por padrão -> -18
                ajuste = -18
            motivo = f"{cidade_label} (presencial diário longe de Taboão)"
            return _result(ajuste, motivo, zona, faixa, modalidade, presencial_dias, True)
        else:
            faixa = "indefinida"
            ajuste = 4
            motivo = f"SP: {cidade_label} (modalidade não informada)"
            return _result(ajuste, motivo, zona, faixa, modalidade, presencial_dias, False)

    # nao_informado / desconhecido
    # Se não tem cidade e modalidade não remota -> neutro/leve
    if not cidade_norm:
        if modalidade == "Não informado":
            return _result(2, "localização não informada", "nao_informado", "indefinida", modalidade, presencial_dias, False)
        if modalidade == "Presencial":
            return _result(0, "localização não informada (presencial)", "nao_informado", "indefinida", modalidade, presencial_dias, presencial_diario)
        if modalidade == "Híbrido":
            return _result(4, "localização não informada (híbrido)", "nao_informado", "indefinida", modalidade, presencial_dias, False)
        return _result(2, "localização não informada", "nao_informado", "indefinida", modalidade, presencial_dias, False)

    # Cidade existe mas não reconhecida: se parece SP, ajuste leve +4; se fora SP, não quebrar (neutro)
    if _is_sp_context(cidade_norm, vaga):
        faixa = "indefinida"
        ajuste = 4
        label = cidade_label or _labelize_raw(cidade_norm)
        if modalidade == "Híbrido":
            motivo = f"SP: {label} (híbrido, localização não mapeada)"
            ajuste = 5
        elif modalidade == "Presencial":
            motivo = f"SP: {label} (presencial, localização não mapeada)"
            ajuste = 0
            return _result(ajuste, motivo, "nao_informado", faixa, modalidade, presencial_dias, presencial_diario)
        else:
            motivo = f"SP: {label} (modalidade não informada)"
        return _result(ajuste, motivo, "nao_informado", faixa, modalidade, presencial_dias, False)

    # Fora de SP ou totalmente desconhecido: não quebrar, devolve neutro seguro
    label = cidade_label or _labelize_raw(cidade_norm) or "local não informado"
    return _result(0, f"{label} (localização fora do mapa SP)", "nao_informado", "indefinida", modalidade, presencial_dias, False)


def _has_diario_explicito(vaga: dict) -> bool:
    blob = " ".join([
        str(vaga.get("titulo") or ""),
        str(vaga.get("descricao") or vaga.get("description") or ""),
        str(vaga.get("modalidade") or ""),
    ])
    b = _norm(blob)
    return bool(
        _has(r"\b5\s*x\b", b)
        or _has(r"\b5\s*dias?\b", b)
        or "presencial diario" in b
        or "diario presencial" in b
        or "todos os dias presencial" in b
        or ("segunda a sexta" in b and ("presencial" in b or not _has(r"\bhibrid", b)))
        or "segunda a sexta presencial" in b
    )


def _result(
    ajuste: int,
    motivo: str,
    zona: str,
    faixa_distancia: str,
    modalidade: str,
    presencial_dias_semana: int | None,
    presencial_diario: bool,
) -> dict:
    return {
        "ajuste": int(ajuste),
        "motivo": str(motivo),
        "zona": str(zona),
        "faixa_distancia": str(faixa_distancia),
        "modalidade": str(modalidade),
        "presencial_dias_semana": presencial_dias_semana if presencial_dias_semana is None else int(presencial_dias_semana),
        "presencial_diario": bool(presencial_diario),
    }
