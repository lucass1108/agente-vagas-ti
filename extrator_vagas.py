"""Extrator de Vagas (melhoria #1) — núcleo de parsing local por regras.

CONTRATO DE INTERFACE CONGELADO PELO COORDENADOR (30/12/2026):
O Mini Agente A substitui a implementação de `extrair_vaga` (e pode melhorar `validar_extracao`),
mantendo EXATAMENTE estes nomes, assinaturas e formatos de retorno para B e C:
- `SENIORIDADES`: tupla ("estágio", "jovem aprendiz", "trainee", "junior", "pleno", "sênior")
- `MODALIDADES`: tupla ("remoto", "hibrido", "presencial")
- `extrair_vaga(texto: str, url: str = "") -> dict` com EXATAMENTE as 10 chaves:
  empresa (str), cargo (str), stack (list[str]), senioridade (str em SENIORIDADES ou ""),
  modalidade (str em MODALIDADES ou ""), salario (str), local (str),
  requisitos (list[str]), ats_keywords (list[str]), url (str)
- `chave_dedup(dados: dict) -> str` — normaliza empresa + cargo + local (sem acento, minúsculas,
  pontuação vira espaço, espaços colapsados) no formato "empresa|cargo|local".
- `hash_vaga_extraida(dados: dict) -> str` — sha256 hex de `chave_dedup(dados)`.
- `validar_extracao(dados: dict) -> list[str]` — avisos para o gate (nunca lança exceção).

100% local (stdlib): NUNCA envia o texto colado para Google/Gemini ou rede externa.
"""
from __future__ import annotations

import hashlib
import re
import unicodedata

SENIORIDADES = ("estágio", "jovem aprendiz", "trainee", "junior", "pleno", "sênior")
MODALIDADES = ("remoto", "hibrido", "presencial")
MAX_CARACTERES_TEXTO = 60_000  # limite anti-travamento (~4x+ um anúncio grande); texto acima disso é cortado

_CHAVES_SAIDA = (
    "empresa", "cargo", "stack", "senioridade", "modalidade",
    "salario", "local", "requisitos", "ats_keywords", "url",
)

# ---------------------------------------------------------------------------
# Normalização e utilitários
# ---------------------------------------------------------------------------


def _norm(txt: str) -> str:
    s = unicodedata.normalize("NFKD", str(txt or ""))
    s = "".join(c for c in s if not unicodedata.combining(c)).lower()
    s = re.sub(r"[^a-z0-9+#.]+", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def _linhas(texto: str) -> list[str]:
    return [ln.strip() for ln in texto.splitlines() if ln.strip()]


def _unicos_apendendo(itens: list[str], novos: list[str] | tuple[str, ...]) -> list[str]:
    """Dedup case/acento-insensível preservando ordem e grafia original."""
    vistos = {_norm(x) for x in itens}
    for item in novos:
        chave = _norm(item)
        if chave and chave not in vistos:
            vistos.add(chave)
            itens.append(item)
    return itens


# ---------------------------------------------------------------------------
# Contrato de deduplicação / gate (mantido e ampliado)
# ---------------------------------------------------------------------------


def chave_dedup(dados: dict) -> str:
    """Chave persistente (empresa + cargo + local) normalizada, conforme spec."""
    d = dados or {}
    cargo = d.get("cargo") if "cargo" in d else d.get("titulo", "")
    return "|".join([
        _norm(d.get("empresa", "")),
        _norm(cargo or ""),
        _norm(d.get("local") or d.get("cidade") or ""),
    ])


def hash_vaga_extraida(dados: dict) -> str:
    """Hash sha256 da chave (empresa+cargo+local) — usado na deduplicação da spec."""
    return hashlib.sha256(chave_dedup(dados).encode("utf-8")).hexdigest()


_CIDADES_SP = (
    "São Paulo", "Campinas", "Santos", "Guarulhos", "Osasco", "Sorocaba",
    "Ribeirão Preto", "São Bernardo do Campo", "Santo André", "Taboão da Serra",
    "São José dos Campos", "São Caetano do Sul", "Jundiaí", "Piracicaba",
    "Bauru", "Mogi das Cruzes", "Diadema", "Carapicuíba", "Itapevi", "Barueri",
    "Cotia", "Embu das Artes", "Mauá", "Suzano", "Indaiatuba", "Americana",
    "Araraquara", "Presidente Prudente", "Marília", "Franca", "Taubaté",
    "Jacareí", "Limeira", "Itu", "Salto", "Atibaia", "Bragança Paulista",
    "São Carlos", "Rio Claro", "Botucatu", "Itapetininga", "Araçatuba",
)


def validar_extracao(dados: dict) -> list[str]:
    """Gera avisos de revisão para o gate (não bloqueia; usuário sempre decide)."""
    d = dados if isinstance(dados, dict) else {}
    avisos: list[str] = []
    if not str(d.get("empresa") or "").strip():
        avisos.append("Empresa não identificada — preencha antes de salvar.")
    if not str(d.get("cargo") or "").strip():
        avisos.append("Cargo não identificado — preencha antes de salvar.")
    sen = str(d.get("senioridade") or "")
    if sen in ("pleno", "sênior"):
        avisos.append(f"Senioridade '{sen}' fora do foco prioritário (Estágio / Jovem Aprendiz).")
    local = _norm(d.get("local") or "")
    if not local:
        avisos.append("Local não identificado — confira se a vaga é no Estado de São Paulo.")
    elif "remoto" not in local and not re.search(r"\bsp\b|sao paulo", local) and not any(
        re.search(rf"(?<!\w){re.escape(_norm(cidade))}(?!\w)", local)
        for cidade in _CIDADES_SP
    ):
        avisos.append(f"Confira se o local ('{d.get('local')}') fica mesmo no Estado de São Paulo.")
    return avisos


# ---------------------------------------------------------------------------
# Empresa / Cargo
# ---------------------------------------------------------------------------

_RE_EMPRESA_LABEL = re.compile(
    r"^\s*(?:empresa|company|companhia|organiza[cç][aã]o)\s*[:\-–]\s*(.+)$",
    re.IGNORECASE,
)
_RE_CARGO_LABEL = re.compile(
    r"^\s*(?:cargo|t[ií]tulo|vaga|title)\s*[:\-–]\s*(.+)$",
    re.IGNORECASE,
)

_PREFIXOS_TITULO_VAGA = (
    "estagio", "estagiario", "analista", "desenvolvedor", "developer",
    "vaga", "oportunidade", "programador", "engenheiro", "engenharia",
)

_PALAVRAS_CARGO = re.compile(
    r"\b(?:estagio|estagiari[oa]|jovem aprendiz|aprendizes?|trainee|analista|"
    r"desenvolvedor|developer|programador|engenheiro|engenharia|tecnico|"
    r"suporte|auxiliar|assistente)\b"
)

_PREFIXOS_SECAO = (
    "requisitos", "pre requisitos", "beneficios", "local", "salario",
    "modalidade", "sobre", "qualificacoes", "atividades", "responsabilidades",
    "informacoes", "o que oferecemos", "diferenciais", "o que voce precisa",
    "o que esperamos", "perfil", "conhecimentos", "competencias", "habilidades",
)


def _eh_titulo_de_vaga(linha: str) -> bool:
    n = _norm(linha)
    if any(n.startswith(p) for p in _PREFIXOS_TITULO_VAGA):
        return True
    if re.search(r"\bjovem aprendiz\b|\baprendizes?\b", n):
        return True
    return False


def _extrair_empresa(linhas: list[str]) -> str:
    for ln in linhas:
        m = _RE_EMPRESA_LABEL.match(ln)
        if m and m.group(1).strip():
            return m.group(1).strip()
    for ln in linhas[:8]:
        if len(ln) < 3 or not re.search(r"[A-Za-zÀ-ú]", ln):
            continue
        if ln != ln.upper():
            continue
        if _eh_titulo_de_vaga(ln):
            continue
        # evita cabeçalhos de seção em caixa alta (ex.: "REQUISITOS:")
        if _eh_cabecalho(ln, _REQ_HEADERS + _FIM_HEADERS):
            continue
        return ln
    return ""


def _extrair_cargo(linhas: list[str]) -> str:
    for ln in linhas:
        m = _RE_CARGO_LABEL.match(ln)
        if m and m.group(1).strip():
            return m.group(1).strip()
    for ln in linhas[:10]:
        if len(ln) > 110:
            continue
        n = _norm(ln)
        if not n or n.startswith(_PREFIXOS_SECAO):
            continue
        if not _PALAVRAS_CARGO.search(n):
            continue
        cargo = re.sub(
            r"^(?:vaga\s+(?:de|para)|oportunidade\s+(?:de|para))\s+",
            "", ln.strip(), flags=re.IGNORECASE,
        ).strip()
        if cargo:
            return cargo
    return ""


# ---------------------------------------------------------------------------
# Stack (ordem determinística = primeira ocorrência no texto)
# ---------------------------------------------------------------------------

_STACK_PADROES: dict[str, str] = {
    "Python": r"(?<!\w)Python(?!\w)",
    "SQL Server": r"(?<!\w)SQL\s+Server(?!\w)",
    "MySQL": r"(?<!\w)MySQL(?!\w)",
    "PostgreSQL": r"(?<!\w)Postgre(?:SQL)?(?!\w)",
    "SQLite": r"(?<!\w)SQLite(?!\w)",
    "NoSQL": r"(?<!\w)NoSQL(?!\w)",
    "SQL": r"(?<!\w)SQL(?!\w)",
    "MongoDB": r"(?<!\w)MongoDB(?!\w)",
    "Redis": r"(?<!\w)Redis(?!\w)",
    "Flask": r"(?<!\w)Flask(?!\w)",
    "Django": r"(?<!\w)Django(?!\w)",
    "FastAPI": r"(?<!\w)FastAPI(?!\w)",
    "GitHub": r"(?<!\w)GitHub(?!\w)",
    "Git": r"(?<!\w)Git(?!\w)",
    "Docker": r"(?<!\w)Docker(?!\w)",
    "Kubernetes": r"(?<!\w)(?:Kubernetes|K8s)(?!\w)",
    "Linux": r"(?<!\w)Linux(?!\w)",
    "Windows": r"(?<!\w)Windows(?!\w)",
    "Excel": r"(?<!\w)Excel(?!\w)",
    "Power BI": r"(?<!\w)Power\s*BI(?!\w)",
    "Power Automate": r"(?<!\w)Power\s+Automate(?!\w)",
    "JavaScript": r"(?<!\w)JavaScript(?!\w)",
    "Java": r"(?<!\w)Java(?!\w)",
    "TypeScript": r"(?<!\w)TypeScript(?!\w)",
    "React": r"(?<!\w)React(?:\.?js)?(?!\w)",
    "Node.js": r"(?<!\w)Node\.?js(?!\w)",
    "Angular": r"(?<!\w)Angular(?!\w)",
    "HTML": r"(?<!\w)HTML\d?(?!\w)",
    "CSS": r"(?<!\w)CSS\d?(?!\w)",
    "C#": r"(?<!\w)(?:C#|C\s*Sharp)(?!\w)",
    ".NET": r"(?<!\w)\.NET(?!\w)",
    "C++": r"(?<!\w)C\+\+(?!\w)",
    "AWS": r"(?<!\w)AWS(?!\w)",
    "Azure": r"(?<!\w)Azure(?!\w)",
    "GCP": r"(?<!\w)(?:GCP|Google\s+Cloud)(?!\w)",
    "Oracle": r"(?<!\w)Oracle(?!\w)",
    "Spring": r"(?<!\w)Spring(?:\s+Boot)?(?!\w)",
    "PHP": r"(?<!\w)PHP(?!\w)",
    "Laravel": r"(?<!\w)Laravel(?!\w)",
    "Pandas": r"(?<!\w)Pandas(?!\w)",
    "NumPy": r"(?<!\w)NumPy(?!\w)",
    "PySpark": r"(?<!\w)PySpark(?!\w)",
    "Databricks": r"(?<!\w)Databricks(?!\w)",
    "Selenium": r"(?<!\w)Selenium(?!\w)",
    "SAP": r"(?<!\w)SAP(?!\w)",
}

_STACK_COMPILADOS = [
    (canon, re.compile(padrao, re.IGNORECASE))
    for canon, padrao in _STACK_PADROES.items()
]


def _extrair_stack(texto: str) -> list[str]:
    achados: list[tuple[int, int, str]] = []
    for canon, rx in _STACK_COMPILADOS:
        for m in rx.finditer(texto):
            achados.append((m.start(), m.end(), canon))
    achados.sort(key=lambda t: (t[0], -(t[1] - t[0])))
    selecionados: list[tuple[int, int, str]] = []
    for ini, fim, canon in achados:
        # descarta correspondências contidas ou sobrepostas a um token mais longo
        # (ex.: "SQL" dentro de "SQL Server", sem afetar "GitHub" nem "JavaScript")
        if any(i <= ini < f or ini <= i < fim for i, f, _ in selecionados):
            continue
        selecionados.append((ini, fim, canon))
    return _unicos_apendendo([], [c for _, _, c in selecionados])


# ---------------------------------------------------------------------------
# Senioridade / Modalidade
# ---------------------------------------------------------------------------

_SENIORIDADE_PADROES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("estágio", re.compile(r"\b(?:estagio|estagiari[oa]|internship|intern)\b")),
    ("jovem aprendiz", re.compile(r"\bjovem aprendiz\b|\baprendizes?\b")),
    ("trainee", re.compile(r"\btrainees?\b")),
    ("junior", re.compile(r"\b(?:junior|jr)\b")),
    ("pleno", re.compile(r"\b(?:pleno|plena)\b")),
    ("sênior", re.compile(r"\b(?:senior|sr)\b")),
)


def _detectar_senioridade(texto_norm: str) -> str:
    for valor, rx in _SENIORIDADE_PADROES:
        if rx.search(texto_norm):
            return valor
    return ""


def _detectar_modalidade(texto_norm: str) -> str:
    if re.search(r"\bhibrido\b|\bhybrid\b", texto_norm):
        return "hibrido"
    if re.search(r"\bremoto\b|\bremote\b|home\s*office|teletrabalho", texto_norm):
        return "remoto"
    if re.search(r"\bpresencial\b|\bpresencialmente\b|\bon\s*site\b|\bonsite\b", texto_norm):
        return "presencial"
    return ""


_RE_MODALIDADE_LABEL = re.compile(
    r"^\s*(?:modalidade|modelo|regime)\s*[:\-–]\s*(.+)$",
    re.IGNORECASE,
)


def _extrair_modalidade(linhas: list[str], texto_norm: str) -> str:
    for ln in linhas:
        m = _RE_MODALIDADE_LABEL.match(ln)
        if m:
            detectada = _detectar_modalidade(_norm(m.group(1)))
            if detectada:
                return detectada
    return _detectar_modalidade(texto_norm)


# ---------------------------------------------------------------------------
# Salário
# ---------------------------------------------------------------------------

_VALOR_MOEDA = r"R\$\s?\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|R\$\s?\d+(?:,\d{1,2})?"
_RE_SALARIO_FAIXA = re.compile(
    r"(" + _VALOR_MOEDA + r")\s*(?:(?:a|at[eé]|ao)\s*|[-–—~]\s*)"
    r"(?:R\$\s?)?(\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|\d+(?:,\d{1,2})?)",
    re.IGNORECASE,
)
_RE_SALARIO_UNICO = re.compile(_VALOR_MOEDA, re.IGNORECASE)


def _fmt_moeda(valor: str) -> str:
    return "R$ " + re.sub(r"^R\$\s*", "", valor.strip(), flags=re.IGNORECASE)


def _extrair_salario(texto: str) -> str:
    faixa = _RE_SALARIO_FAIXA.search(texto)
    if faixa:
        return f"{_fmt_moeda(faixa.group(1))} - {_fmt_moeda(faixa.group(2))}"
    unico = _RE_SALARIO_UNICO.search(texto)
    if unico:
        return _fmt_moeda(unico.group(0))
    return ""


# ---------------------------------------------------------------------------
# Local
# ---------------------------------------------------------------------------

_UF_BR = (
    "AC|AL|AP|AM|BA|CE|DF|ES|GO|MA|MT|MS|MG|PA|PB|PR|PE|PI|"
    "RJ|RN|RS|RO|RR|SC|SP|SE|TO"
)
_RE_LOCAL_LABEL = re.compile(
    r"^\s*(?:local|localiza[cç][aã]o|cidade|endere[cç]o)\s*[:\-–]\s*(.+)$",
    re.IGNORECASE,
)
_RE_CIDADE_UF = re.compile(
    r"(?<![\w])([A-Za-zÀ-ú][A-Za-zÀ-ú0-9.'\- ]{1,60}?)\s*(?:[-–—/]|,|\()\s*"
    r"(" + _UF_BR + r")(?![A-Za-zÀ-ú])"
)
_RE_CIDADE_SP_BRASIL = re.compile(
    r"^\s*([^,]+?)\s*,\s*(?:s[aã]o paulo|sp)\s*(?:,\s*brasil)?\s*$",
    re.IGNORECASE,
)


def _limpar_cidade(candidato: str) -> str:
    s = candidato.strip()
    partes = [p.strip() for p in re.split(r"[,;\-–—]", s) if p.strip()]
    for p in reversed(partes):
        if re.search(r"[A-Za-zÀ-ú]{2,}", p) and not re.search(r"\d", p):
            s = p
            break
    s = re.sub(
        r"^(?:(?:vaga|oportunidade|contrata[cç][aã]o)\s+(?:em|de|na|no|para)\s+|"
        r"(?:em|na|no|nas|nos|cidade\s+de|munic[ií]pio\s+de)\s+)",
        "", s, flags=re.IGNORECASE,
    )
    return re.sub(r"\s+", " ", s).strip(" .,;:-–—/")


def _extrair_cidade_uf(texto: str) -> str:
    for ln in _linhas(texto):
        limpa = _RE_LOCAL_LABEL.sub(r"\1", ln)
        m = _RE_CIDADE_UF.search(limpa)
        if m:
            cidade = _limpar_cidade(m.group(1))
            if cidade:
                return f"{cidade} - {m.group(2)}"
    return ""


def _cidade_sp_conhecida(texto_norm: str) -> str:
    for cidade in sorted(_CIDADES_SP, key=len, reverse=True):
        if re.search(rf"(?<!\w){re.escape(_norm(cidade))}(?!\w)", texto_norm):
            return cidade
    return ""


def _limpar_valor_local(valor: str) -> str:
    s = re.sub(
        r"\s*\((?:remoto|h[ií]brido|presencial|home\s*office)\)\s*",
        " ", valor, flags=re.IGNORECASE,
    ).strip()
    com_uf = _extrair_cidade_uf(s)
    if com_uf:
        return com_uf
    n = _norm(s)
    if "sao paulo sao paulo" in n:
        return "São Paulo - SP"
    m = _RE_CIDADE_SP_BRASIL.match(s)
    if m and _norm(m.group(1)) != "sao paulo":
        cidade = _limpar_cidade(m.group(1))
        if cidade:
            return f"{cidade} - SP"
    conhecida = _cidade_sp_conhecida(n)
    if conhecida:
        return conhecida
    if re.search(r"\bremoto\b|home\s*office", n):
        return "Remoto"
    return re.sub(r"\s+", " ", s).strip(" .,;:-")


def _extrair_local(linhas: list[str], texto: str, texto_norm: str, modalidade: str) -> str:
    for ln in linhas:
        m = _RE_LOCAL_LABEL.match(ln)
        if m and m.group(1).strip():
            return _limpar_valor_local(m.group(1))
    com_uf = _extrair_cidade_uf(texto)
    if com_uf:
        return com_uf
    conhecida = _cidade_sp_conhecida(texto_norm)
    if conhecida:
        return conhecida
    if modalidade == "remoto":
        return "Remoto"
    return ""


# ---------------------------------------------------------------------------
# Requisitos
# ---------------------------------------------------------------------------

_REQ_HEADERS = (
    "requisitos", "pre requisitos", "qualificacoes", "o que voce precisa",
    "o que esperamos", "perfil desejado", "conhecimentos", "responsabilidades",
    "atividades", "o que voce vai fazer", "requirements", "qualifications",
    "perfil", "competencias", "habilidades", "o que buscamos",
)
_FIM_HEADERS = (
    "beneficios", "sobre", "o que oferecemos", "informacoes", "salario",
    "local", "modalidade", "diferenciais", "processo seletivo",
    "como se candidatar", "etapas", "vantagens", "contrato", "jornada",
    "about", "compensacao", "remuneracao",
)
_RE_MARCADOR = re.compile(r"^(?:[•▪◦●∙\*\-–—]+|\d+[.)]\s*|[a-zA-Z][.)]\s*)\s*")

_COMPLEMENTO_HEADER = (
    r"(?:\s+(?:e|de|do|da|dos|das|para|obrigatorios?|desejados?|tecnicos?|"
    r"gerais?|especificos?|minimos?|que|voce|ter|saber|oferecemos|adicionais?|"
    r"seletivo|trabalho|empresa|vaga|cargo|qualificacoes|responsabilidades|"
    r"atividades|beneficios|competencias|habilidades|informacoes))*"
)
_RE_COMPLEMENTO_HEADER = re.compile(_COMPLEMENTO_HEADER + r"\s*:?$")


def _eh_cabecalho(linha: str, prefixos: tuple[str, ...]) -> bool:
    n = _norm(linha).lstrip("•*-–— ").rstrip(":").strip()
    if not n or len(n) > 80:
        return False
    for p in prefixos:
        if n == p or (n.startswith(p + " ") and _RE_COMPLEMENTO_HEADER.fullmatch(n[len(p):]) is not None):
            return True
    return False


def _limpar_item(linha: str) -> str:
    return _RE_MARCADOR.sub("", linha.strip()).strip()


def _adicionar_requisito(itens: list[str], linha: str) -> None:
    if len(itens) >= 15:
        return
    item = _limpar_item(linha)
    if 5 <= len(item) <= 300 and not _eh_cabecalho(linha, _REQ_HEADERS + _FIM_HEADERS):
        _unicos_apendendo(itens, [item])


def _extrair_requisitos(linhas: list[str]) -> list[str]:
    itens: list[str] = []
    dentro = False
    for ln in linhas:
        if _eh_cabecalho(ln, _REQ_HEADERS):
            dentro = True
            continue
        if dentro and _eh_cabecalho(ln, _FIM_HEADERS):
            dentro = False
            continue
        if dentro:
            _adicionar_requisito(itens, ln)
    if itens:
        return itens
    # fallback: lista com marcadores sem cabeçalho explícito
    for ln in linhas:
        if ln.startswith(("•", "-", "*", "–", "—")):
            _adicionar_requisito(itens, ln)
    return itens


# ---------------------------------------------------------------------------
# ATS keywords
# ---------------------------------------------------------------------------

_ATS_PADROES: tuple[tuple[str, str], ...] = (
    # soft skills
    ("comunicação", r"\bcomunicacao\b"),
    ("trabalho em equipe", r"\btrabalho em equipe\b|\btrabalhar em equipe\b"),
    ("proatividade", r"\bproatividade\b|\bproativo\b"),
    ("organização", r"\borganizacao\b|\borganizado\b"),
    ("resolução de problemas", r"\bresolucao de problemas\b|\bresolver problemas\b"),
    ("autonomia", r"\bautonomia\b|\bautonomo\b"),
    ("criatividade", r"\bcriatividade\b|\bcriativo\b"),
    ("adaptabilidade", r"\badaptabilidade\b|\badaptavel\b"),
    ("atenção aos detalhes", r"\batencao a(os|o) detalhes?\b"),
    ("inglês", r"\bingles\b"),
    ("espanhol", r"\bespanhol\b"),
    # domínio / métodos
    ("scrum", r"\bscrum\b"),
    ("kanban", r"\bkanban\b"),
    ("ágil", r"\bagil\b|\bageis\b"),
    ("api", r"\bapis?\b"),
    ("rest", r"\brest\b|\brestful\b"),
    ("crud", r"\bcrud\b"),
    ("banco de dados", r"\bbancos? de dados\b"),
    ("automação", r"\bautomacao\b"),
    ("lgpd", r"\blgpd\b"),
    ("cloud", r"\bcloud\b|\bnuvem\b"),
    ("devops", r"\bdevops\b"),
    ("testes", r"\btestes?\b"),
    ("suporte", r"\bsuporte\b"),
    ("redes", r"\bredes\b"),
    ("kpis", r"\bkpis?\b"),
    ("dashboards", r"\bdashboards?\b|\bpaineis\b|\bpainel\b"),
    ("otimização", r"\botimizacao\b"),
)


def _extrair_ats_keywords(texto_norm: str, stack: list[str]) -> list[str]:
    palavras: list[str] = list(stack)
    for canon, padrao in _ATS_PADROES:
        if len(palavras) >= 30:
            break
        if re.search(padrao, texto_norm):
            _unicos_apendendo(palavras, [canon])
    return palavras


# ---------------------------------------------------------------------------
# URL
# ---------------------------------------------------------------------------

_RE_URL = re.compile(r"https?://[^\s<>()\"']+")


def _extrair_url(texto: str, url: str = "") -> str:
    if isinstance(url, str) and url.strip():
        return url.strip()
    if texto:
        m = _RE_URL.search(texto)
        if m:
            return m.group(0).rstrip(".,;)")
    return ""


# ---------------------------------------------------------------------------
# Interface principal
# ---------------------------------------------------------------------------


def extrair_vaga(texto: str, url: str = "") -> dict:
    """Extrai campos estruturados de um anúncio colado, 100% local (stdlib).

    Nunca envia `texto` para rede externa. Retorna sempre as 10 chaves exatas.
    """
    texto = texto if isinstance(texto, str) else ""
    if len(texto) > MAX_CARACTERES_TEXTO:
        texto = texto[:MAX_CARACTERES_TEXTO]
    linhas = _linhas(texto)
    texto_norm = _norm(texto)

    saida: dict = {k: ([] if k in ("stack", "requisitos", "ats_keywords") else "") for k in _CHAVES_SAIDA}

    saida["empresa"] = _extrair_empresa(linhas)
    saida["cargo"] = _extrair_cargo(linhas)
    saida["stack"] = _extrair_stack(texto)
    saida["senioridade"] = (
        _detectar_senioridade(_norm(saida["cargo"])) if saida["cargo"] else ""
    ) or _detectar_senioridade(texto_norm)
    saida["modalidade"] = _extrair_modalidade(linhas, texto_norm)
    saida["salario"] = _extrair_salario(texto)
    saida["local"] = _extrair_local(linhas, texto, texto_norm, saida["modalidade"])
    saida["requisitos"] = _extrair_requisitos(linhas)
    saida["ats_keywords"] = _extrair_ats_keywords(texto_norm, saida["stack"])
    saida["url"] = _extrair_url(texto, url)
    return saida
