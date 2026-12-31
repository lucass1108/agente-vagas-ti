#!/usr/bin/env python3
"""Agente Vagas TI v6.3 - vagas de TI no Estado de SP (prioridade estágio/JA), IA Gemini e email HTML."""
import logging
from logging.handlers import RotatingFileHandler

_log_handler = RotatingFileHandler("agente.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    handlers=[_log_handler, logging.StreamHandler()],
)
logger = logging.getLogger("agente_vagas")

import os, sys, json, re, time, base64, smtplib, argparse, hashlib, urllib.parse, urllib.request
from datetime import datetime, timezone

FONTES_COM_FALHA = []
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from html import escape, unescape
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

import requests

BASE = Path(__file__).parent
HIST_FILE = BASE / "historico_vagas.json"
OUT_FILE = BASE / "ultimas_vagas.json"
REPO_URL = "https://github.com/lucass1108/agente-vagas-ti"
EM_ACTIONS = bool(os.getenv("GITHUB_ACTIONS"))

EMAIL_USER = os.getenv("EMAIL_USER", "lucasbarbosapedro1108@gmail.com")
EMAIL_TO = os.getenv("EMAIL_TO", EMAIL_USER)
EMAIL_PASSWORD = os.getenv("EMAIL_PASSWORD", "")
ADZUNA_ID = os.getenv("ADZUNA_APP_ID", "")
ADZUNA_KEY = os.getenv("ADZUNA_APP_KEY", "")

FONTES_DESATIVADAS = []

_LOCAL = Path(r"C:\Users\Pichau\Downloads\Nova pasta\Estudos TI")
_VAULT = Path(os.environ.get("VAULT_PATH") or (_LOCAL if _LOCAL.exists() else BASE / "dados_locais"))
_VAULT.mkdir(parents=True, exist_ok=True)
_CAND_FILE = _VAULT / "candidaturas.json"

DEBUG = False
_debug_gupy_feito = False

# ---------- PERFIL (embutido: funciona no GitHub Actions) ----------
PERFIL = {
    # Estado de São Paulo (capital + RMSP + interior). Filtrado por UF/estado/cidades SP.
    "estado": "São Paulo",
    "cidades": ["são paulo", "sao paulo", "taboão da serra", "taboao da serra",
                "osasco", "embu das artes", "embu", "barueri", "cotia",
                "carapicuíba", "itapecerica da serra", "guarulhos", "campinas",
                "santos", "sorocaba", "são josé dos campos", "sao jose dos campos",
                "ribeirão preto", "ribeirao preto", "jundiaí", "jundiai", "sp"],
    "stack": {
        "python": 8, "sql": 6, "flask": 4, "mysql": 4, "git": 3,
        "javascript": 2, "html": 3, "css": 2, "dados": 4, "excel": 3,
        "linux": 3, "windows": 3, "suporte": 4, "backend": 4, "back-end": 4,
        "desenvolvedor": 3, "sistemas": 3, "api": 2, "banco de dados": 4,
    },
    "nivel": ["estági", "estagi", "jovem aprendiz", "aprendiz", "trainee", "júnior", "junior"],
    "ti": ["ti", "t.i", "tecnologia", "software", "sistemas", "dados",
           "programação", "programacao", "programador", "desenvolvedor", "suporte",
           "qa", "informática", "informatica", "help desk", "backend", "back-end",
           "frontend", "back end", "python", "sql", "banco de dados", "noc"],
    "evitar": ["sênior", "senior", "pleno", "especialista", "líder", "lider",
               "coordenador", "gerente", "arquiteto", "staff", "tech lead"],
}
TERMOS_BUSCA = [
    "estágio python", "estágio desenvolvimento", "estágio sistemas",
    "estágio dados", "estágio suporte", "estágio ti",
    "jovem aprendiz ti", "estágio backend",
]
HEADERS = {"User-Agent": "Mozilla/5.0 (AgenteVagasTI/6.2)"}
TOP_MIN, MEDIA_MIN, SCORE_MIN = 60, 40, 35
APENAS_REGIAO = True          # descarta vagas fora do Estado de São Paulo
APENAS_SP = True
PERMITIR_REMOTO_FORA_SP = False  # usuário pediu vagas no Estado de São Paulo
GUPY_URL = "https://portal.gupy.io/api/job-search/jobs"
GUPY_LIMIT = 50
GUPY_PAGINAS = 2
GUPY_ESTADOS = ("São Paulo",)  # filtra por Estado de São Paulo na API
# Bing: só aceita links que são vaga individual (não homepage de portal)
VAGA_URL_RE = re.compile(
    r"gupy\.io/(?:jobs?|job)/|vagas\.com\.br/vagas/v\d+|indeed\.com\.br/(?:viewjob|rc/clk)"
    r"|linkedin\.com/jobs/view|catho\.com\.br/vagas/|infojobs\.com\.br/vaga|99jobs\.com/.+/jobs/",
    re.I)


# ---------- UTILIDADES ----------
def limpa_html(s):
    return unescape(re.sub(r"<[^>]+>", " ", s or ""))


def _request_com_retry(url, params=None, headers=None, timeout=15, tentativas=3):
    for i in range(tentativas):
        try:
            r = requests.get(url, params=params, headers=headers or HEADERS, timeout=timeout)
            r.raise_for_status()
            return r
        except Exception as e:
            logger.warning(f"Tentativa {i+1}/{tentativas} falhou para {url}: {e}")
            if i < tentativas - 1:
                time.sleep(2 ** i)
    return None


def _pat(termo):
    t = re.escape(termo)
    # termos curtos: palavra inteira; longos: início de palavra (radicais)
    return rf"(?<!\w){t}(?!\w)" if len(termo) <= 3 else rf"(?<!\w){t}"


def acha(termos, texto):
    return [t for t in termos if re.search(_pat(t), texto)]


def norm(s):
    """Minúsculas sem acento para comparação robusta."""
    import unicodedata
    s = unicodedata.normalize("NFKD", s or "")
    return "".join(c for c in s if not unicodedata.combining(c)).lower().strip()


# Municípios/SP comuns para casos em que a fonte informa só a cidade (ex.: "Santos")
CIDADES_SP = {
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
# UF brasileiros fora de SP
UFS_NAO_SP = {
    "AC", "AL", "AP", "AM", "BA", "CE", "DF", "ES", "GO", "MA", "MT", "MS", "MG",
    "PA", "PB", "PR", "PE", "PI", "RJ", "RN", "RS", "RO", "RR", "SC", "SE", "TO",
}
ESTADOS_NAO_SP = [
    "rio de janeiro", "minas gerais", "parana", "santa catarina", "rio grande do sul",
    "bahia", "pernambuco", "ceara", "goias", "distrito federal", "espirito santo",
    "mato grosso do sul", "mato grosso", "paraiba", "maranhao", "amazonas", "piaui",
    "alagoas", "sergipe", "roraima", "rondonia", "acre", "amapa", "tocantins",
]
CAPITAIS_NAO_SP = [
    "curitiba", "belo horizonte", "rio de janeiro", "porto alegre", "florianopolis",
    "salvador", "recife", "fortaleza", "brasilia", "manaus", "goiania", "vitoria",
    "cuiaba", "campo grande", "natal", "joao pessoa", "maceio", "teresina", "sao luis",
    "belem", "macapa", "boa vista", "palmas", "aracaju",
]


def _tem_cidade_sp(cidade_norm):
    partes = re.split(r"\s*[,\-–/|]\s*", cidade_norm)
    primeiro = partes[0].strip() if partes else cidade_norm
    if primeiro in CIDADES_SP:
        return True
    # ex.: "São Paulo - Capital" ou cidade SP seguida de complemento curto
    for c in CIDADES_SP:
        if len(c) >= 5 and re.search(rf"(?<!\w){re.escape(c)}(?!\w)", cidade_norm):
            return True
    return False


def no_estado_sp(cidade, texto="", remoto=False):
    """True se a vaga está no Estado de São Paulo (qualquer cidade/UF SP)."""
    cidade = (cidade or "").strip()
    texto = texto or ""
    if cidade:
        cn = norm(cidade)
        # UF SP explícito em maiúsculas no original ("Campinas - SP", "Santos/SP")
        if re.search(r"\bSP\b", cidade):
            # mas garante que não é outro estado após vírgula final (ex.: "São Paulo, RJ")
            m_uf_final = re.search(r"[,\-–/]\s*([A-Z]{2})\s*(?:,.*)?$", cidade)
            if not (m_uf_final and m_uf_final.group(1) in UFS_NAO_SP):
                return True
        # estado por extenso (cidade, São Paulo / State of São Paulo)
        if "sao paulo" in cn:
            m_uf_final = re.search(r"[,\-–/]\s*([A-Z]{2})\s*(?:,.*)?$", cidade)
            if m_uf_final and m_uf_final.group(1) in UFS_NAO_SP:
                return False
            # se cidade fora de SP com texto "próximo a São Paulo" não ocorre em campo cidade
            return True
        # outro UF explícito no fim/ após separador -> rejeita antes de checar nome
        m_outro = re.search(r"[,\-–/]\s*([A-Z]{2})(?:\s*$|\s*,)", cidade)
        if m_outro and m_outro.group(1) in UFS_NAO_SP:
            return False
        # estado não-SP por extenso
        if any(re.search(rf"(?<!\w){re.escape(e)}(?!\w)", cn) for e in ESTADOS_NAO_SP):
            return False
        if re.search(r"[,\-–/]\s*para\b", cn):
            return False
        if _tem_cidade_sp(cn):
            # ex.: "Santos" (sem UF) — Santos é SP; garantir que não há capital fora
            if not any(c == cn or cn.endswith(", " + c) for c in CAPITAIS_NAO_SP):
                return True
        if any(re.search(rf"(?<!\w){re.escape(c)}(?!\w)", cn) for c in CAPITAIS_NAO_SP):
            return False
        return False

    # sem cidade (ex.: Bing): usa o trecho com cautela
    tn = norm(texto)
    if re.search(r"\bsp\b", tn) and not re.search(r"(?:curitiba|rio de janeiro|belo horizonte|porto alegre|florianopolis)\s*[-/,]?\s*(?:pr|rj|mg|rs|sc)\b", tn):
        return True
    if ("sao paulo" in tn and "sao paulo" in tn[:400]
            and not any(re.search(rf"(?<!\w){re.escape(c)}(?!\w)", tn[:200]) for c in CAPITAIS_NAO_SP)
            and not re.search(r"(?:curitiba|rio de janeiro|belo horizonte|porto alegre)\b", tn[:250])):
        return True
    return bool(remoto and PERMITIR_REMOTO_FORA_SP)


_TI_FORTE = [
    r"\bti\b", r"t\.i\.?", r"tecnologia da informa", r"tecnologia\b", r"software",
    r"sistemas\b", r"programa[çc]", r"programador", r"desenvolvedor", r"back[- ]?end",
    r"front[- ]?end", r"full[- ]?stack", r"\bpython\b", r"\bsql\b", r"banco de dados",
    r"\bdados\b", r"\bdata\b", r"suporte", r"help[- ]?desk", r"inform[aá]tica",
    r"computa[çc]", r"redes? de computadores", r"\bnoc\b", r"\bqa\b", r"testes? de software",
    r"qualidade de software", r"\bcloud\b", r"nuvem", r"devops", r"ciberseguran",
    r"seguran[çc]a da informa", r"intelig[eê]ncia artificial", r"machine learning",
    r"business intelligence", r"\bbi\b", r"power bi", r"analista de sistemas",
    r"analista de ti", r"infraestrutura de ti",
]
_TI_VETO_ABSOLUTO = [
    r"redes sociais", r"m[ií]dias? sociais", r"\bmarketing\b", r"branding", r"endomarketing",
]
_TI_VETO_AREA = [
    r"mec[âa]nic", r"mecatr[ôo]nic", r"\bobras?\b", r"constru[çc]", r"aeronav", r"avia[çc]",
    r"alimentos?", r"bebidas?", r"recep[çc]", r"hotel", r"curtimento", r"jur[ií]dic",
    r"cont[áa]b", r"\brh\b", r"recursos humanos", r"seguran[çc]a do trabalho",
    r"enferm", r"\bmedicina\b", r"limpeza", r"patrimonial", r"qu[ií]mic", r"farmac",
    r"agronom", r"ambiental", r"estabilidade", r"desenvolvimento anal[íi]tic",
    r"desenvolvimento de produto", r"sistema de monitora[çc]", r"rodovia",
    r"administrativ", r"log[ií]stic", r"\bvendas\b", r"\bcomercial\b", r"produ[çc][ãa]o",
    r"gente\b", r"processos e manufatura",
]
_TI_OVERRIDE = r"software|sistemas\b|\bti\b|\bpython\b|banco de dados|programa[çc]"


def eh_ti(titulo, descricao="", tipo=""):
    """Verifica se a vaga é realmente de TI (evita engenharia civil, marketing etc.)."""
    tn = norm(titulo)
    dn = norm(descricao)[:1500]
    for p in _TI_VETO_ABSOLUTO:
        if re.search(p, tn):
            return False
    if re.search(r"\bengenharia\b", tn) and not re.search(
            r"software|sistemas\b|\bti\b|\bdados\b|computa", tn):
        return False
    for p in _TI_VETO_AREA:
        if re.search(p, tn) and not re.search(_TI_OVERRIDE, tn):
            return False
    # infraestrutura/redes isolados precisam de contexto de TI
    if re.search(r"\binfraestrutura\b", tn) and not re.search(
            r"\bti\b|sistemas\b|inform[aá]tica|computadores|tecnologia|suporte|\bnoc\b|software|redes", tn):
        return False
    tem_forte_titulo = any(re.search(p, tn) for p in _TI_FORTE)
    if tem_forte_titulo:
        return True
    # título genérico: aceita só se descrição tiver vários sinais fortes de TI
    if re.search(r"administrativ|financeir|log[ií]stic|vendas|comercial|produ[çc][ãa]o", tn):
        return False
    sinais_desc = [r"\bpython\b", r"desenvolvimento de software", r"banco de dados", r"\bsql\b",
                   r"suporte t[ée]cnico de ti", r"infraestrutura de ti", r"help[- ]?desk"]
    return sum(1 for p in sinais_desc if re.search(p, dn)) >= 2


def nivel_info(v):
    """Retorna (label, prioridade) — 0=Estágio, 1=Jovem Aprendiz, 2=Trainee/Júnior, 3=Outro."""
    tn = norm(v.get("titulo") or v.get("title") or "")
    tipo = str(v.get("tipo") or "").lower()
    if re.search(r"\bestagi", tn) or tipo == "vacancy_type_internship" or re.search(r"\bintern(ship)?\b", tn):
        return "Estágio", 0
    if re.search(r"\baprendiz\b|\baprendizes\b|jovem aprendiz", tn) or tipo == "vacancy_type_apprentice":
        return "Jovem Aprendiz", 1
    if re.search(r"\btrainee\b", tn):
        return "Trainee", 2
    if re.search(r"\bjunior\b|j[úu]nior|\bauxiliar\b|\bassistente\b", tn):
        return "Júnior/Auxiliar", 2
    return "Não informado", 3


def modalidade_info(v):
    # Campo explícito "modalidade" tem prioridade (aceita PT-BR e EN, com ou sem acento)
    mod_raw = v.get("modalidade")
    if mod_raw is not None and str(mod_raw).strip():
        m = norm(str(mod_raw))
        if "hibrid" in m or "hybrid" in m:
            return "Híbrido"
        if "remot" in m or "home office" in m or "home-office" in m:
            return "Remoto"
        if "presencial" in m or "on-site" in m or "onsite" in m or "on site" in m:
            return "Presencial"
    tipo_w = str(v.get("workplaceType", "")).lower()
    texto = norm(f"{v.get('titulo') or v.get('title') or ''} {(v.get('descricao') or v.get('description') or '')[:300]}")
    if v.get("remoto") or "remote" in tipo_w or re.search(r"\bremoto\b|home office", texto):
        return "Remoto"
    if "hybrid" in tipo_w or "hibrido" in texto:
        return "Híbrido"
    if "on-site" in tipo_w or "onsite" in tipo_w or "presencial" in texto:
        return "Presencial"
    return "Não informado"


def _g(d, *keys):
    for k in keys:
        v = d.get(k)
        if v:
            return v
    return ""


def fmt_prazo(p):
    try:
        return datetime.strptime(p[:10], "%Y-%m-%d").strftime("%d/%m")
    except Exception:
        return ""


# ---------- FONTES ----------
_GUPY_CACHE = {}


def _gupy_get(termo, offset, estado, tipo_gupy=""):
    chave = (termo, offset, estado, tipo_gupy)
    if chave in _GUPY_CACHE:
        return _GUPY_CACHE[chave]
    params = {"jobName": termo, "limit": GUPY_LIMIT, "offset": offset}
    if estado:
        params["state"] = estado
    if tipo_gupy:
        params["type"] = tipo_gupy
    r = _request_com_retry(GUPY_URL, params=params, timeout=15)
    if r is None:
        raise Exception("Gupy indisponível após retries")
    dados = r.json().get("data") or []
    _GUPY_CACHE[chave] = dados
    return dados


def _gupy_normaliza(dados):
    out = []
    for j in dados:
        tipo = str(_g(j, "type", "jobType", "job_type")).lower()
        if "talent_pool" in tipo:
            continue
        cidade = ", ".join(str(x) for x in [j.get("city"), j.get("state")] if x)
        wp = str(_g(j, "workplaceType", "workplace_type")).lower()
        out.append({
            "titulo": str(_g(j, "name", "title")).strip(),
            "empresa": str(_g(j, "careerPageName", "companyName", "company_name", "company")).strip(),
            "cidade": cidade,
            "url": str(_g(j, "jobUrl", "applyUrl", "apply_url", "url")),
            "tipo": tipo,
            "remoto": "remote" in wp,
            "workplaceType": wp,
            "descricao": limpa_html(str(j.get("description") or "")),
            "data": str(_g(j, "publishedDate", "published_date")),
            "prazo": str(j.get("applicationDeadline") or "")[:10],
            "fonte": "Gupy",
        })
    return out


def buscar_gupy(termo, paginas=GUPY_PAGINAS):
    return _buscar_gupy_interno(termo, paginas=paginas, tipo_gupy="")


def _buscar_gupy_interno(termo, paginas=1, tipo_gupy=""):
    vagas = []
    estado = GUPY_ESTADOS[0]
    offset = 0
    for p in range(paginas):
        try:
            dados = _gupy_get(termo, offset, estado, tipo_gupy)
        except Exception as e:
            print(f"[aviso] Gupy '{termo}': {e}")
            logger.error(f"Gupy falhou: {e}")
            if "Gupy" not in FONTES_COM_FALHA:
                FONTES_COM_FALHA.append("Gupy")
            break
        if not dados:
            break
        offset += len(dados)
        vagas.extend(_gupy_normaliza(dados))
        time.sleep(0.2)
    return vagas


def buscar_gupy_varredura_sp():
    """Varre estágios e jovem aprendiz em TI no Estado de SP (type=internship/apprentice)."""
    vagas = []
    termos = ["ti", "sistemas", "software", "python", "dados", "suporte", "desenvolvedor"]
    for tp in ("vacancy_type_internship", "vacancy_type_apprentice"):
        for kw in termos:
            vagas.extend(_buscar_gupy_interno(kw, paginas=1, tipo_gupy=tp))
    return vagas


def buscar_adzuna(termo):
    if not (ADZUNA_ID and ADZUNA_KEY):
        if "Adzuna" not in FONTES_DESATIVADAS:
            FONTES_DESATIVADAS.append("Adzuna")
            print("[WARNING] Fonte Adzuna desativada: chaves não configuradas")
        if "Adzuna" not in FONTES_COM_FALHA:
            FONTES_COM_FALHA.append("Adzuna")
        return []
    vagas = []
    try:
        r = _request_com_retry("https://api.adzuna.com/v1/api/jobs/br/search/1",
            params={"app_id": ADZUNA_ID, "app_key": ADZUNA_KEY, "what": termo,
                    "where": "São Paulo", "category": "it-jobs",
                    "results_per_page": 30, "sort_by": "date"},
            timeout=15)
        if r is None:
            raise Exception("Adzuna indisponível após retries")
        for j in r.json().get("results", []):
            vagas.append({
                "titulo": (j.get("title") or "").strip(),
                "empresa": ((j.get("company") or {}).get("display_name") or "").strip(),
                "cidade": ((j.get("location") or {}).get("display_name") or ""),
                "url": j.get("redirect_url") or "",
                "tipo": "", "remoto": False,
                "descricao": limpa_html(j.get("description") or ""),
                "data": j.get("created") or "", "prazo": "",
                "fonte": "Adzuna",
            })
    except Exception as e:
        print(f"[aviso] Adzuna '{termo}': {e}")
        logger.error(f"Adzuna falhou: {e}")
        if "Adzuna" not in FONTES_COM_FALHA and (ADZUNA_ID and ADZUNA_KEY):
            FONTES_COM_FALHA.append("Adzuna")
    return vagas


def decode_bing_url(url):
    if "bing.com/ck" not in url:
        return url
    try:
        params = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        u = params.get("u", [""])[0]
        if u.startswith("a1"):
            u = u[2:]
        u += "=" * (-len(u) % 4)
        dec = base64.urlsafe_b64decode(u).decode("utf-8")
        if dec.startswith("http"):
            return dec
    except Exception:
        pass
    return url


def buscar_bing(termo):
    vagas = []
    try:
        from bs4 import BeautifulSoup
        q = termo + ' "São Paulo" site:gupy.io'
        r = requests.get("https://www.bing.com/search?q=" + urllib.parse.quote_plus(q),
                         headers=HEADERS, timeout=25)
        r.raise_for_status()
        soup = BeautifulSoup(r.text, "html.parser")
        for res in soup.select("li.b_algo"):
            a = res.select_one("h2 a")
            if not a:
                continue
            link = decode_bing_url(a.get("href", ""))
            if not VAGA_URL_RE.search(link):
                continue  # descarta homepages e portais
            sn = res.select_one(".b_caption p")
            snippet = sn.get_text(strip=True) if sn else ""
            vagas.append({
                "titulo": a.get_text(strip=True), "empresa": "", "cidade": "",
                "url": link, "tipo": "",
                "remoto": bool(re.search(r"remoto|home office", (a.get_text() + snippet).lower())),
                "descricao": snippet, "data": "", "prazo": "", "fonte": "Bing",
            })
    except Exception as e:
        print(f"[aviso] Bing '{termo}': {e}")
        logger.error(f"Bing falhou: {e}")
        if "Bing" not in FONTES_COM_FALHA:
            FONTES_COM_FALHA.append("Bing")
    return vagas


def buscar_todas(termo):
    resultado = []
    for fn, nome in ((buscar_gupy, "Gupy"), (buscar_adzuna, "Adzuna"), (buscar_bing, "Bing")):
        try:
            resultado += fn(termo)
        except Exception as e:
            logger.error(f"{nome} falhou: {e}")
            if nome not in FONTES_COM_FALHA:
                FONTES_COM_FALHA.append(nome)
    return resultado


# ---------- VALIDAÇÃO / SCORE ----------
def valida(v):
    return (len(v["titulo"]) > 5 and v["url"].startswith("http")
            and not v["titulo"].isdigit())


def vaga_aprovada(v, hoje=None):
    if hoje is None:
        hoje = datetime.now().strftime("%Y-%m-%d")
    if not valida(v):
        return False
    v = calcula_score(v)
    if APENAS_SP and not v.get("sp_ok", False):
        return False
    if v.get("prazo") and v["prazo"] < hoje:
        return False
    return bool(v["ti_ok"] and v["score"] >= SCORE_MIN)


def dias_desde(data_iso):
    try:
        d = datetime.fromisoformat(data_iso.replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=timezone.utc)
        return (datetime.now(timezone.utc) - d).days
    except Exception:
        return None


def calcula_score(v):
    titulo_n = norm(v.get("titulo", ""))
    texto_n = f"{titulo_n} {norm(v.get('descricao', ''))}"
    score, motivos = 0, []

    v["ti_ok"] = eh_ti(v.get("titulo", ""), v.get("descricao", ""), v.get("tipo", ""))
    label_nivel, prio = nivel_info(v)
    v["nivel_label"] = label_nivel
    if prio == 0:
        score += 30; motivos.append("estágio (prioridade)")
    elif prio == 1:
        score += 28; motivos.append("jovem aprendiz (prioridade)")
    elif prio == 2:
        score += 18; motivos.append("nível compatível")

    if v["ti_ok"]:
        score += 22; motivos.append("área TI")

    stack = [(k, p) for k, p in PERFIL["stack"].items() if re.search(_pat(norm(k)), texto_n)]
    pts = min(25, sum(p for _, p in stack))
    if pts:
        score += pts; motivos.append("stack: " + ", ".join(k for k, _ in stack[:4]))

    sp_ok = no_estado_sp(v.get("cidade", ""), v.get("descricao", "")[:300], v.get("remoto", False))
    v["sp_ok"] = sp_ok
    modal = modalidade_info(v)
    v["modalidade"] = modal
    if not sp_ok:
        score -= 25; motivos.append("fora da região")
    else:
        # Proximidade de Taboão da Serra e custo de presencial diário longe (localizacao_taboao.py).
        # Modalidade não informada recebe ajuste leve/neutro (Campinas sem modalidade continua elegível).
        try:
            from localizacao_taboao import avaliar_local
            loc = avaliar_local({**v, "modalidade": modal})
            score += int(loc.get("ajuste", 0))
            if loc.get("motivo"):
                motivos.append(str(loc["motivo"]))
            v["distancia"] = loc.get("faixa_distancia", "")
        except Exception as e_loc:
            logger.warning(f"Ajuste Taboão indisponível: {type(e_loc).__name__}: {e_loc}")
            if modal == "Remoto" or v.get("remoto"):
                score += 13; motivos.append("remoto (SP)")
            else:
                score += 9; motivos.append("SP (localização)")

    d = dias_desde(v.get("data", ""))
    if d is not None and 0 <= d <= 7:
        score += 10; motivos.append("recente")

    evitar_norm = [norm(e) for e in PERFIL["evitar"]]
    if acha(evitar_norm, titulo_n):
        score -= 50; motivos.append("nível acima")

    v["score"] = max(0, min(100, score))
    v["motivos"] = motivos
    return v


# ---------- HISTÓRICO ----------
def carrega_hist():
    try:
        return set(json.loads(HIST_FILE.read_text(encoding="utf-8")))
    except Exception:
        return set()


def salva_hist(urls):
    HIST_FILE.write_text(json.dumps(sorted(urls)[-3000:], ensure_ascii=False), encoding="utf-8")


# ---------- COLETA ----------
def ordenar_vagas(vagas):
    """Prioriza Estágio e Jovem Aprendiz, depois score."""
    def chave(v):
        _, prio = nivel_info(v)
        return (prio, -v.get("score", 0))
    return sorted(vagas, key=chave)


def coletar():
    global FONTES_COM_FALHA
    FONTES_COM_FALHA = []
    _GUPY_CACHE.clear()
    bruto, stats = [], {}
    for t in TERMOS_BUSCA:
        for v in buscar_todas(t):
            stats[v["fonte"]] = stats.get(v["fonte"], 0) + 1
            bruto.append(v)
    # varredura extra por tipo (estágio / aprendiz) direto na Gupy em SP
    try:
        extra = buscar_gupy_varredura_sp()
        for v in extra:
            stats["Gupy"] = stats.get("Gupy", 0) + 1
        bruto.extend(extra)
    except Exception as e:
        logger.error(f"Varredura Gupy falhou: {e}")
        if "Gupy" not in FONTES_COM_FALHA:
            FONTES_COM_FALHA.append("Gupy")

    hoje = datetime.now().strftime("%Y-%m-%d")
    vistos, chaves, unicas = set(), set(), []
    descartes = {"invalida/duplicada": 0, "fora de SP": 0, "encerrada": 0, "não TI/score baixo": 0}
    for v in bruto:
        url_clean = (v.get("url") or "").split("#")[0].split("?")[0].rstrip("/")
        chave = (norm(v.get("titulo", "")), norm(v.get("empresa", "")))
        if not valida(v) or url_clean in vistos or (v.get("empresa") and chave in chaves):
            descartes["invalida/duplicada"] += 1
            continue
        vistos.add(url_clean); chaves.add(chave)
        v = calcula_score(v)
        if APENAS_SP and not v["sp_ok"]:
            descartes["fora de SP"] += 1
            continue
        if v.get("prazo") and v["prazo"] < hoje:
            descartes["encerrada"] += 1
            continue
        if not (v["ti_ok"] and v["score"] >= SCORE_MIN):
            descartes["não TI/score baixo"] += 1
            continue
        unicas.append(v)
    unicas = ordenar_vagas(unicas)
    hist = carrega_hist()
    try:
        import db as _db
        _db.init_db()
        for v in unicas:
            v["nova"] = _db.upsert_vaga(v)
    except Exception as e:
        logger.warning(f"DB indisponível, usando histórico JSON de envios confirmados: {e}")
        hist_canon = {h.split("#")[0].split("?")[0].rstrip("/") for h in hist}
        for v in unicas:
            uc = (v.get("url") or "").split("#")[0].split("?")[0].rstrip("/")
            v["nova"] = uc not in hist_canon
    print(f"Bruto por fonte: {stats or 'nenhuma'} | aprovadas: {len(unicas)}")
    print(f"Descartadas: {descartes}")
    if FONTES_COM_FALHA:
        print(f"[WARNING] Fontes com falha: {', '.join(FONTES_COM_FALHA)}")
    if FONTES_DESATIVADAS:
        print(f"[WARNING] Fontes desativadas: {', '.join(FONTES_DESATIVADAS)} (chaves não configuradas)")
    return unicas, hist, stats


# ---------- EMAIL ----------
def cor(score):
    return "#16a34a" if score >= TOP_MIN else "#f59e0b" if score >= MEDIA_MIN else "#ef4444"


def selecionar_vagas_email(vagas, top_n=12, recorrentes_n=6):
    """Divide as vagas do e-mail em (novas desde o último envio confirmado, já enviadas antes e ainda abertas).

    A mesma seleção é usada para montar o HTML e para marcar enviada_em APÓS envio confirmado —
    só é marcada como enviada a vaga que realmente apareceu no e-mail enviado.
    """
    ordenadas = ordenar_vagas(list(vagas))
    novas = [v for v in ordenadas if v.get("nova", False)][:top_n]
    recorrentes = [v for v in ordenadas if not v.get("nova", False)][:recorrentes_n]
    return novas, recorrentes


def monta_html(vagas, stats=None, top_n=12, analise_ia=None, recorrentes_n=6, radar=None):
    agora = datetime.now().strftime("%d/%m/%Y %H:%M")
    total = len(vagas)
    est_ja = [v for v in vagas if v.get("nivel_label") in ("Estágio", "Jovem Aprendiz") or nivel_info(v)[1] in (0, 1)]
    novas = sum(1 for v in vagas if v.get("nova", False))
    fontes = " · ".join(f"{k} {n}" for k, n in (stats or {}).items()) or "—"

    ia_por_url = {}
    if analise_ia:
        for d in analise_ia.get("destaques", []):
            ia_por_url[(d.get("url") or d.get("link") or "").split("?")[0].rstrip("/")] = d

    def stat(n, label):
        return (f'<td align="center" style="padding:10px 12px;background:#f1f5f9;'
                f'border-radius:8px"><div style="font-size:22px;font-weight:700;'
                f'color:#4f46e5">{n}</div><div style="font-size:11px;color:#64748b">'
                f'{label}</div></td><td width="8"></td>')

    def card(i, v):
        c = cor(v.get("score", 0))
        label_n = v.get("nivel_label") or nivel_info(v)[0]
        badge_nivel = (f'<span style="background:#eef2ff;color:#4338ca;font-size:11px;'
                       f'padding:2px 8px;border-radius:10px;margin-left:6px">{escape(label_n)}</span>')
        badge_novo = ('<span style="background:#4f46e5;color:#fff;font-size:10px;'
                      'padding:2px 6px;border-radius:8px;margin-left:6px">NOVA</span>'
                      if v.get("nova") else "")
        prazo = fmt_prazo(v.get("prazo", ""))
        modal = v.get("modalidade") or modalidade_info(v)
        url_v = v.get("url") or v.get("link") or ""
        fonte_v = v.get("fonte") or v.get("source") or ""
        meta = " · ".join(x for x in [v.get("empresa"), v.get("cidade"), modal if modal != "Não informado" else "",
                                      fonte_v, f"inscrições até {prazo}" if prazo else ""] if x)
        mot = escape(" • ".join(v.get("motivos", []))) or "—"
        chave_u = url_v.split("?")[0].rstrip("/")
        extra_ia = ""
        if chave_u in ia_por_url:
            d = ia_por_url[chave_u]
            extra_ia = f'<div style="font-size:12px;color:#1e3a8a;margin-bottom:6px"><b>Por que combina:</b> {escape(d.get("motivo_ia", ""))}</div>'
            if d.get("atencao_ia"):
                extra_ia += f'<div style="font-size:11px;color:#92400e;margin-bottom:6px"><b>Atenção:</b> {escape(d["atencao_ia"])}</div>'
        return f'''
<tr><td style="padding:6px 0">
<table width="100%" cellpadding="0" cellspacing="0" style="background:#f8fafc;
border-left:4px solid {c};border-radius:8px"><tr><td style="padding:12px 14px">
<div style="font-size:15px;font-weight:700;color:#0f172a">{i}. {escape(v.get("titulo") or v.get("title") or "")}{badge_nivel}{badge_novo}</div>
<div style="font-size:12px;color:#64748b;margin:3px 0">{escape(meta)}</div>
<div style="font-size:12px;color:#475569;margin-bottom:6px">{mot}</div>{extra_ia}
<span style="background:{c};color:#fff;font-size:12px;font-weight:700;
padding:3px 10px;border-radius:12px">{v.get("score", 0)}/100</span>
&nbsp;<a href="{url_v}" target="_blank" style="color:#4f46e5;font-size:13px;
text-decoration:none;font-weight:600">Ver vaga →</a>
</td></tr></table></td></tr>'''

    bloco_ia = ""
    if analise_ia:
        fonte_lbl = "Gemini (IA)" if analise_ia.get("fonte") == "gemini" else "Regras do perfil"
        bloco_ia = f'''<tr><td style="padding:14px 18px 0"><div style="background:#eff6ff;border:1px solid #bfdbfe;
border-radius:8px;padding:12px 14px"><div style="font-size:12px;font-weight:700;color:#1d4ed8">
Resumo da análise ({escape(fonte_lbl)})</div>
<div style="font-size:13px;color:#1e293b;margin-top:4px">{escape(analise_ia.get("analise_geral", ""))}</div>
</div></td></tr>'''

    novas_ex, rec_ex = selecionar_vagas_email(vagas, top_n=top_n, recorrentes_n=recorrentes_n)
    cards_novas = "".join(card(i, v) for i, v in enumerate(novas_ex, 1))
    if not cards_novas:
        cards_novas = ('<tr><td style="padding:10px 4px;color:#64748b;font-size:13px">'
                       'Nenhuma vaga nova desde o último envio confirmado. '
                       'Abaixo estão as melhores vagas ainda abertas que você já recebeu.</td></tr>')

    sec_novas = f'''<tr><td style="padding:0 18px"><div style="font-size:16px;font-weight:700;color:#0f172a;
border-bottom:2px solid #4f46e5;padding-bottom:6px;margin-bottom:4px">🆕 Novas desde o último envio</div>
<div style="font-size:12px;color:#64748b;margin-bottom:6px">Prioridade: Estágio e Jovem Aprendiz em SP, seguido de trainee/júnior · entram aqui só vagas ainda não enviadas com confirmação.</div>
<table width="100%" cellpadding="0" cellspacing="0">{cards_novas}</table></td></tr>'''
    sec_recorrentes = ""
    if rec_ex:
        cards_rec = "".join(card(i, v) for i, v in enumerate(rec_ex, 1))
        sec_recorrentes = f'''<tr><td style="padding:16px 18px 0"><div style="font-size:15px;font-weight:700;color:#0f172a;
border-bottom:2px solid #94a3b8;padding-bottom:6px;margin-bottom:4px">🔁 Ainda abertas (já enviadas antes)</div>
<div style="font-size:12px;color:#64748b;margin-bottom:6px">Já entregues em envios anteriores e ainda abertas — separadas das novidades, sem etiqueta NOVA.</div>
<table width="100%" cellpadding="0" cellspacing="0">{cards_rec}</table></td></tr>'''

    bloco_radar = ""
    if radar is not None:
        try:
            from radar_candidaturas import renderizar_html_radar, resumo_funil, carregar_apps
            if isinstance(radar, dict):
                alertas_r = radar.get("alertas") or []
                resumo_r = radar.get("resumo")
                if resumo_r is None and ("por_status" in radar or "ativas" in radar):
                    resumo_r = radar
            elif isinstance(radar, list):
                alertas_r, resumo_r = radar, None
            else:
                alertas_r, resumo_r = [], None
            if resumo_r is None:
                try:
                    resumo_r = resumo_funil(carregar_apps(_CAND_FILE))
                except Exception:
                    resumo_r = None
            bloco_radar = renderizar_html_radar(list(alertas_r or []), resumo=resumo_r)
        except Exception as e_radar_html:
            logger.warning(f"Bloco radar não incluído no HTML: {type(e_radar_html).__name__}: {e_radar_html}")
            bloco_radar = ""

    return f'''<!DOCTYPE html><html><body style="margin:0;background:#e2e8f0;
font-family:Arial,Helvetica,sans-serif"><table width="100%" cellpadding="0"
cellspacing="0"><tr><td align="center" style="padding:16px">
<table width="600" cellpadding="0" cellspacing="0" style="max-width:600px;
background:#fff;border-radius:12px;overflow:hidden">
<tr><td align="center" style="background:#4f46e5;padding:24px;color:#fff">
<div style="font-size:21px;font-weight:700">Vagas TI no Estado de São Paulo</div>
<div style="font-size:13px;opacity:.95;margin-top:4px">Seu perfil: Estágio / Jovem Aprendiz · Python · SQL · Suporte/Dados</div>
<div style="font-size:12px;opacity:.85;margin-top:4px">{agora} | {total} vagas em SP | {len(est_ja)} estágio/aprendiz | {novas} novas</div>
</td></tr>
<tr><td style="padding:18px 18px 14px"><table cellpadding="0" cellspacing="0"><tr>
{stat(total, "Vagas em SP")}{stat(len(est_ja), "Estágio/Aprendiz")}{stat(sum(v.get("score", 0) >= TOP_MIN for v in vagas), f"Top ({TOP_MIN}+)")}{stat(novas, "Novas p/ envio")}
</tr></table></td></tr>
{bloco_ia}
{sec_novas}
{sec_recorrentes}
{bloco_radar}
<tr><td align="center" style="padding:20px"><a href="{REPO_URL}"
style="background:#4f46e5;color:#ffffff;text-decoration:none;font-weight:700;
padding:12px 24px;border-radius:8px;display:inline-block">Ver repositório do agente</a></td></tr>
<tr><td align="center" style="padding:0 18px 18px;font-size:11px;color:#94a3b8">
Filtro: somente vagas no Estado de São Paulo e área de TI · Fontes: {escape(fontes)}<br>Agente Vagas TI · gerado automaticamente
{"<br>Fontes desativadas: " + ", ".join(FONTES_DESATIVADAS) + " (chaves não configuradas)" if FONTES_DESATIVADAS else ""}
{"<br>Fontes com falha: " + ", ".join(FONTES_COM_FALHA) if FONTES_COM_FALHA and FONTES_COM_FALHA != FONTES_DESATIVADAS else ""}</td></tr>
</table></td></tr></table></body></html>'''


def envia_email(html, assunto):
    if not EMAIL_PASSWORD:
        raise RuntimeError("EMAIL_PASSWORD não definido.")
    msg = MIMEMultipart("alternative")
    msg["Subject"], msg["From"], msg["To"] = assunto, EMAIL_USER, EMAIL_TO
    resumo_txt = f"Vagas TI em São Paulo - {datetime.now():%d/%m/%Y}\n\nAbra em um cliente com suporte a HTML."
    msg.attach(MIMEText(resumo_txt, "plain", "utf-8"))
    msg.attach(MIMEText(html, "html", "utf-8"))
    with smtplib.SMTP_SSL("smtp.gmail.com", 465, timeout=30) as s:
        s.login(EMAIL_USER, EMAIL_PASSWORD)
        s.sendmail(EMAIL_USER, [EMAIL_TO], msg.as_string())
    print(f"Email enviado para {EMAIL_TO}.")
    logger.info(f"Email enviado para {EMAIL_TO}")


def send_telegram(msg):
    token = os.getenv("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.getenv("TELEGRAM_CHAT_ID", "")
    if not token or not chat_id:
        print("[INFO] Telegram não configurado.")
        return
    try:
        data = json.dumps({"chat_id": chat_id, "text": msg}).encode()
        req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage",
                                     data=data, headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=10)
        print("[OK] Telegram enviado!")
    except Exception as e:
        print(f"[ERRO] Telegram: {e}")


# ---------- OBSIDIAN NOTE (só uso local) ----------
def gera_nota_obsidian(vagas):
    agora = datetime.now().strftime("%d/%m/%Y %H:%M")
    top = [v for v in vagas if v["score"] >= TOP_MIN]
    mid = [v for v in vagas if MEDIA_MIN <= v["score"] < TOP_MIN]
    n_novas = sum(v["nova"] for v in vagas)
    lines = ["---", "tags: [vagas, ti, estagio, jovem-aprendiz]",
             f"updated: {datetime.now().strftime('%Y-%m-%d')}", f"total_vagas: {len(vagas)}",
             f"novas: {n_novas}", "---", "", "# Vagas TI",
             f"> Relatório gerado em {agora} · Agente v6.2",
             f"> Total: {len(vagas)} · Novas: {n_novas} · Top: {len(top)} · Médias: {len(mid)}", ""]

    def tabela(titulo, lista):
        out = [titulo, "", "| # | Vaga | Score | Empresa | Cidade | Até | Link |", "|---|---|---|---|---|---|---|"]
        for i, v in enumerate(lista, 1):
            novo = " 🆕" if v["nova"] else ""
            out.append(f"| {i} | {v['titulo'][:50]}{novo} | {v['score']} | {v['empresa'][:20]} | "
                       f"{v['cidade'][:20]} | {fmt_prazo(v.get('prazo', ''))} | [ver]({v['url']}) |")
        return out + [""]

    if top:
        lines += tabela("## 🟢 Top Matches (score ≥ 60)", top)
    if mid:
        lines += tabela("## 🟡 Matches médios (40-59)", mid)
    lines += ["---", "> Para rodar: `python vagas_agent.py --email`"]
    return "\n".join(lines)


# ---------- CANDIDATURAS / ENTREVISTA / CURRÍCULO (locais) ----------
APPLICATION_STATUSES = {
    "nao_candidatado": {"label": "Não candidatado", "icon": "⬜"},
    "candidatado": {"label": "Candidatado", "icon": "🟦"},
    "em_analise": {"label": "Em análise", "icon": "🟨"},
    "teste": {"label": "Teste / Avaliação", "icon": "📝"},
    "entrevista": {"label": "Entrevista", "icon": "🟩"},
    "proposta": {"label": "Proposta / Oferta", "icon": "💼"},
    "rejeitado": {"label": "Não selecionado", "icon": "🔴"},
    "aprovado": {"label": "Aprovado!", "icon": "🟢"},
}


def load_applications():
    if _CAND_FILE.exists():
        try:
            dados = json.loads(_CAND_FILE.read_text(encoding="utf-8"))
            if isinstance(dados, dict):
                lista = dados.get("candidaturas", [])
                return list(lista) if isinstance(lista, list) else []
            return []
        except Exception:
            return []
    return []


def save_applications(apps):
    """Grava candidaturas.json atomicamente, preservando chaves de topo e sem corromper em queda."""
    base = {}
    if _CAND_FILE.exists():
        try:
            raw = json.loads(_CAND_FILE.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                base = dict(raw)
        except Exception:
            pass
    base["candidaturas"] = list(apps or [])
    tmp = _CAND_FILE.with_name(_CAND_FILE.name + ".tmp")
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(json.dumps(base, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, _CAND_FILE)


def find_application(title):
    t = title.lower().strip()
    for app in load_applications():
        if t in app["vaga"].lower() or app["vaga"].lower() in t:
            return app
    return None


def _canon_link(url):
    s = str(url or "").strip()
    if not s.lower().startswith(("http://", "https://")):
        return ""
    try:
        import db as _db
        return _db.url_canonica(s)
    except Exception:
        return s.split("#")[0].split("?")[0].rstrip("/")


def _faixa_distancia_local(local_txt):
    try:
        from localizacao_taboao import avaliar_local
        return str(avaliar_local({"cidade": local_txt}).get("faixa_distancia") or "")
    except Exception:
        return ""


def _hist_append_local(item, tipo, texto, agora_iso):
    hist = item.get("historico")
    hist = [dict(x) for x in hist if isinstance(x, dict)] if isinstance(hist, list) else []
    hist.append({"data": agora_iso, "tipo": str(tipo), "texto": str(texto or "")[:220]})
    item["historico"] = hist[-20:]


def track_application(title, status="candidatado", notes="", link="", score=0, empresa="", proximo_passo="",
                      app_id="", prazo="", data_entrevista="", etapa="", retorno="", origem="",
                      local="", distancia=""):
    """Registra/atualiza candidatura identificando por **ID (`app_id`) ou URL canônica (`link`)**.

    Correção do bug apontado pelo Lucas (31/12/2026 07:20): NÃO identificar só por título.
    - Com `link` informado: casa por URL canônica (ignora UTM/fragmento) ou `app_id` se também dado.
      Se nenhuma URL/ID existente casar, cria NOVA candidatura — dois títulos iguais com links
      diferentes (ou uma com link e outra sem) NUNCA são fundidos num só registro.
    - Sem `link` e sem `app_id` (ex.: Telegram/manual antigo): casa por título+empresa normalizados
      exatos (fallback legado de substring apenas entre itens SEM link específico).
    - Campos opcionais novos: `prazo`, `data_entrevista`, `etapa`, `retorno` (→ `ultimo_retorno`),
      `origem`, `local`, `distancia` (derivada de `localizacao_taboao` quando `local` for dado).
    - Gravação atômica, `historico` (máx. 20 eventos) e `id` estável compatível com o radar.
    """
    if status not in APPLICATION_STATUSES:
        raise ValueError(f"Status inválido: {status}")
    apps = load_applications()
    ident_id = str(app_id or "").strip()
    titulo_limpo = str(title or "").strip()
    u_canon = _canon_link(link)
    link_final = u_canon or str(link or "").strip()
    agora = datetime.now().isoformat(timespec="seconds")
    hoje_iso = datetime.now().strftime("%Y-%m-%d")

    rc = None
    try:
        import radar_candidaturas as rc
    except Exception:
        rc = None

    # 1) Localiza por ID ou URL canônica (prioridade máxima, nunca por título quando há link)
    idx = None
    if ident_id:
        for i, a in enumerate(apps):
            if isinstance(a, dict) and str(a.get("id") or "").strip() == ident_id:
                idx = i
                break
    if idx is None and u_canon:
        for i, a in enumerate(apps):
            if isinstance(a, dict) and _canon_link(a.get("link")) == u_canon:
                idx = i
                break

    # 2) Fallback SEM link/ID: título+empresa exatos normalizados (evita colisão de títulos iguais com link)
    if idx is None and not u_canon and not ident_id:
        t_norm = norm(titulo_limpo)
        e_norm = norm(empresa)
        for i, a in enumerate(apps):
            if not isinstance(a, dict):
                continue
            if norm(a.get("vaga")) == t_norm and (not e_norm or norm(a.get("empresa")) in ("", "n/a", e_norm)):
                idx = i
                break
        if idx is None and not e_norm:
            # legado substring apenas onde não há URL identificadora
            for i, a in enumerate(apps):
                if not isinstance(a, dict) or _canon_link(a.get("link")):
                    continue
                av = str(a.get("vaga") or "").lower()
                if titulo_limpo.lower() in av or av in titulo_limpo.lower():
                    idx = i
                    break

    dist_final = distancia or (_faixa_distancia_local(local) if local else "")

    if idx is not None and isinstance(apps[idx], dict):
        item = dict(apps[idx])
        antes = dict(item)
        item["status"] = status
        if notes:
            item["notas"] = notes
        else:
            item.setdefault("notas", "")
        item["data_atualizacao"] = agora
        if link_final:
            item["link"] = link_final
        if empresa:
            item["empresa"] = empresa
        if proximo_passo:
            item["proximo_passo"] = proximo_passo
        if score:
            item["score"] = score
        if etapa:
            item["etapa"] = rc.normalizar_etapa(etapa) if rc else str(etapa)
        elif status != str(antes.get("status") or ""):
            if rc:
                item["etapa"] = rc.STATUS_PARA_ETAPA.get(status, item.get("etapa", ""))
        if prazo:
            item["prazo"] = rc.normalizar_data_iso(prazo) if rc else str(prazo).strip()
        if data_entrevista:
            item["data_entrevista"] = rc._normalizar_data_hora(data_entrevista) if rc else str(data_entrevista).strip()
        if retorno:
            item["ultimo_retorno"] = str(retorno).strip()[:300]
        if origem:
            item["origem"] = origem
        if local:
            item["local"] = local
        if dist_final:
            item["distancia"] = dist_final
        if not str(item.get("id") or "").strip():
            if ident_id:
                item["id"] = ident_id
            elif rc:
                item["id"] = rc._id_estavel(rc.chave_candidatura(item))
            else:
                item["id"] = "app-" + hashlib.sha256((link_final or f"{titulo_limpo}|{item.get('empresa','')}").encode("utf-8")).hexdigest()[:10]
        if rc:
            item = rc._preencher_metricas_ausentes([item])[0]
        else:
            for k in ("etapa", "prazo", "distancia", "data_candidatura", "data_entrevista", "ultimo_retorno"):
                item.setdefault(k, "")
            item.setdefault("origem", "manual")
            item.setdefault("score", 0)
        mudou_status = str(antes.get("status") or "") != str(item.get("status") or "")
        _hist_append_local(
            item, "track_application",
            (f"status: {antes.get('status')} -> {item['status']}" if mudou_status else "dados atualizados via track_application"),
            agora,
        )
        apps[idx] = item
        acao_lbl = "Atualizada"
    else:
        raw = {
            "vaga": titulo_limpo, "empresa": empresa or "N/A", "link": link_final,
            "status": status, "score": score or 0, "notas": notes or "",
            "proximo_passo": proximo_passo or "", "prazo": prazo or "",
            "data_entrevista": data_entrevista or "", "etapa": etapa or "",
            "ultimo_retorno": retorno or "", "origem": origem or "manual",
            "data_candidatura": hoje_iso,
        }
        if local:
            raw["local"] = local
        raw["distancia"] = dist_final or ""
        if rc:
            item = rc._normalizar_item_base(raw, hoje=hoje_iso, para_novo=True)
        else:
            item = dict(raw)
            item.setdefault("etapa", "inscricao")
        item["data_candidatura"] = item.get("data_candidatura") or hoje_iso
        item["data_atualizacao"] = agora
        if rc:
            item = rc._preencher_metricas_ausentes([item])[0]
        if ident_id:
            item["id"] = ident_id
        elif rc:
            item["id"] = rc._id_estavel(rc.chave_candidatura(item))
        else:
            item["id"] = "app-" + hashlib.sha256((link_final or f"{titulo_limpo}|{item.get('empresa','')}").encode("utf-8")).hexdigest()[:10]
        item["historico"] = []
        _hist_append_local(item, "criacao", f"Candidatura registrada ({item.get('status')})", agora)
        apps.append(item)
        acao_lbl = "Registrada"

    save_applications(apps)
    print(f"[OK] {acao_lbl}: {titulo_limpo} → {APPLICATION_STATUSES[status]['label']}")
    return item


def get_application_stats():
    apps = load_applications()
    stats = {s: 0 for s in APPLICATION_STATUSES}
    for app in apps:
        st = app.get("status", "nao_candidatado")
        if st in stats:
            stats[st] += 1
    total = len(apps)
    stats["total"] = total
    resp = sum(stats[s] for s in ["em_analise", "teste", "entrevista", "proposta", "rejeitado", "aprovado"])
    stats["taxa_resposta"] = round(resp / total * 100, 1) if total else 0
    stats["taxa_entrevista"] = round((stats["entrevista"] + stats["aprovado"]) / total * 100, 1) if total else 0
    return stats


def list_applications():
    apps = load_applications()
    if not apps:
        print("Nenhuma candidatura registrada.")
        return
    print("\n" + "=" * 70 + "\n  CANDIDATURAS\n" + "=" * 70)
    for i, app in enumerate(apps, 1):
        st = APPLICATION_STATUSES.get(app["status"], APPLICATION_STATUSES["nao_candidatado"])
        print(f"\n  {i}. {st['icon']} {app['vaga']}")
        print(f"     Empresa: {app.get('empresa', 'N/A')} | Status: {st['label']} | Data: {app.get('data_candidatura', 'N/A')}")
        if app.get("notas"): print(f"     Notas: {app['notas']}")
        if app.get("link"): print(f"     Link: {app['link']}")
    s = get_application_stats()
    print("\n" + "=" * 70)
    print(f"  Total: {s['total']} | Resposta: {s['taxa_resposta']}% | Entrevista: {s['taxa_entrevista']}%")


def get_followup_reminders():
    reminders, now = [], datetime.now()
    for app in load_applications():
        if app["status"] in ("candidatado", "em_analise"):
            try:
                d = datetime.fromisoformat(app.get("data_candidatura", app.get("data_atualizacao", "")))
                if (now - d).days >= 7:
                    reminders.append((app, (now - d).days))
            except (ValueError, TypeError):
                pass
    return reminders


def _acha_app(titulo):
    return next((a for a in load_applications() if titulo.lower() in a["vaga"].lower()), None)


def generate_interview_prep(vaga_title):
    app = _acha_app(vaga_title)
    vaga = app["vaga"] if app else vaga_title
    empresa = app.get("empresa", "N/A") if app else "N/A"
    lines = [f"# Prep de Entrevista — {vaga}", f"> Empresa: {empresa}", "",
             "## Perguntas gerais",
             "- Fale sobre você.", "- Por que esta empresa?", "- Pontos fortes/fracos?",
             "- Onde se vê em 5 anos?", "- Por que TI?",
             "", "## Perguntas técnicas",
             "- Diferença frontend/backend?", "- O que é BD relacional?",
             "- Como funciona Git?", "- O que é API REST?", "- SQL: SELECT, INSERT, UPDATE, DELETE?",
             "- O que é Flask?", "- Como resolver problema de rede?",
             "", "## Perguntas comportamentais",
             "- Desafio superado?", "- Prazos apertados?", "- Trabalho em equipe?",
             "- Priorização de tarefas?", "- O que faz quando não sabe?",
             "", "## Dicas", "- Pesquise a empresa", "- Use técnica STAR",
             "- Tenha perguntas para o entrevistador", "- Chegue 10 min antes",
             "", "---", "> Gerado pelo Agente Vagas TI v6.2"]
    content = "\n".join(lines)
    _safe = re.sub(r"[^\w\s-]", "", vaga)[:40]
    p = _VAULT / f"Entrevista - {_safe}.md"
    p.write_text(content, encoding="utf-8")
    print(f"[OK] Prep de entrevista salvo em: {p}")
    print(content)
    return content


def generate_tailored_resume(vaga_title):
    app = _acha_app(vaga_title)
    vaga = app["vaga"] if app else vaga_title
    empresa = app.get("empresa", "N/A") if app else "N/A"
    score = app.get("score", 0) if app else 0
    lines = [f"# Currículo Personalizado — {vaga}", f"> Empresa: {empresa} | Score: {score}/100", "",
             "## Skills destacadas", "- Python, SQL, Flask, MySQL, Git, HTML/CSS", "",
             "## Sugestões", "- Destaque projetos do GitHub (FinanceTracker, BrutalFit)",
             "- Mencione medalha CUCO/USP", "- Enfatize vontade de aprender", "",
             "## Prompt para IA", f"Adapte meu currículo para a vaga de {vaga} na {empresa}.",
             "Meu perfil: estudante de ADS 2º sem, Python/SQL/Flask/MySQL,",
             "projetos FinanceTracker e BrutalFit no GitHub, experiência em backoffice.",
             "Diferenciais: medalhista CUCO/USP, OBMEP, OMASP.", "",
             "---", "> Gerado pelo Agente Vagas TI v6.2"]
    content = "\n".join(lines)
    _safe = re.sub(r"[^\w\s-]", "", vaga)[:40]
    p = _VAULT / f"Curriculo - {_safe}.md"
    p.write_text(content, encoding="utf-8")
    print(f"[OK] Currículo personalizado salvo em: {p}")
    print(content)
    return content


def generate_dashboard():
    content = '''filters:
  and:
    - file.hasTag("vagas")
formulas:
  score_label: 'if(score >= 60, "Top", if(score >= 40, "Medio", "Baixo"))'
views:
  - type: table
    name: "Todas as Vagas"
    sort:
      - property: score
        direction: DESC
  - type: table
    name: "Top Matches"
    filters:
      and:
        - score >= 60
'''
    p = _VAULT / "Vagas Dashboard.base"
    p.write_text(content, encoding="utf-8")
    print(f"[OK] Dashboard salvo em: {p}")


def show_analytics():
    s = get_application_stats()
    print("\n" + "=" * 60 + "\n  ANALYTICS\n" + "=" * 60)
    print(f"  Candidaturas: {s['total']}")
    print(f"  Taxa de resposta: {s['taxa_resposta']}%")
    print(f"  Taxa de entrevista: {s['taxa_entrevista']}%")
    for k, info in APPLICATION_STATUSES.items():
        if s.get(k, 0) > 0:
            print(f"  {info['icon']} {info['label']}: {s[k]}")
    for app, dias in get_followup_reminders():
        print(f"  ⏰ Follow-up: {app['vaga']} ({dias} dias sem resposta)")
    print("=" * 60)


# ---------- COMPATIBILIDADE COM O STREAMLIT ----------
def score_job(vaga):
    if isinstance(vaga, dict) and "titulo" in vaga:
        return calcula_score(vaga)["score"]
    v = {"titulo": vaga.get("title", ""), "descricao": vaga.get("description", ""),
         "cidade": "", "url": vaga.get("link", ""), "tipo": "", "remoto": False,
         "empresa": "", "data": "", "prazo": "", "fonte": vaga.get("source", "")}
    return calcula_score(v)["score"]


def score_job_generic(job, skills):
    titulo = job.get("titulo") or job.get("title") or ""
    desc = job.get("descricao") or job.get("description") or ""
    cidade = job.get("cidade") or job.get("location") or ""
    sp = no_estado_sp(cidade, f"{titulo} {desc[:200]}", False)
    v = calcula_score({
        "titulo": titulo, "descricao": desc, "cidade": cidade,
        "url": job.get("url") or job.get("link") or "https://x", "tipo": job.get("tipo", ""),
        "remoto": bool(job.get("remoto")) or modalidade_info(job) == "Remoto" or (not cidade and sp),
        "workplaceType": job.get("workplaceType", ""),
        "empresa": job.get("empresa", ""), "data": job.get("data", ""), "prazo": "", "fonte": job.get("fonte") or job.get("source", ""),
    })
    # soma bônus pequeno de skills extras do usuário (para busca pública com currículo próprio)
    tnorm = norm(titulo + " " + desc)
    extra = sum(3 for s in (skills or [])[:10] if s and re.search(_pat(norm(s)), tnorm))
    return max(0, min(100, v["score"] + min(extra, 10)))


def search_jobs(skills, area="", queries=None):
    """Busca real (Gupy/Adzuna/Bing) filtrada no Estado de São Paulo e compatível com o perfil."""
    if queries:
        q_list = list(queries)
    elif area and area != "Todas as vagas de TI":
        q_list = [area]
    else:
        q_list = list(TERMOS_BUSCA[:6])
    for s in (skills or [])[:3]:
        q = f"estágio {s}"
        if q not in q_list:
            q_list.append(q)
    hoje = datetime.now().strftime("%Y-%m-%d")
    jobs, seen = [], set()
    for q in q_list:
        # estado já é filtrado localmente e na Gupy; tirar "São Paulo" do jobName melhora recall
        q_clean = re.sub(r"\s+s[ãa]o paulo\b.*$", "", q.strip(), flags=re.I).strip()
        if not q_clean:
            q_clean = "ti"
        for v in buscar_todas(q_clean):
            url_clean = v["url"].split("?")[0].rstrip("/")
            if not valida(v) or url_clean in seen:
                continue
            seen.add(url_clean)
            if v.get("prazo") and v["prazo"] < hoje:
                continue
            v = calcula_score(v)
            if not v["sp_ok"] or not v["ti_ok"] or v["score"] < SCORE_MIN:
                continue
            jobs.append({
                "title": v["titulo"], "titulo": v["titulo"],
                "link": v["url"], "url": v["url"], "description": v["descricao"], "descricao": v["descricao"],
                "source": v["fonte"], "fonte": v["fonte"], "score": v["score"], "empresa": v["empresa"],
                "cidade": v["cidade"], "prazo": v.get("prazo", ""), "modalidade": v["modalidade"],
                "nivel_label": v["nivel_label"], "motivos": v["motivos"], "ti_ok": v["ti_ok"],
                "sp_ok": True, "tipo": v.get("tipo", ""), "remoto": v.get("remoto", False), "data": v.get("data", ""),
            })
    ordenados = ordenar_vagas(jobs)
    # re-adiciona score calculado por skills customizadas sem perder ordenação por nível
    for j in ordenados:
        j["score"] = score_job_generic(j, skills)
    ordenados.sort(key=lambda j: ({'Estágio': 0, 'Jovem Aprendiz': 1}.get(j.get('nivel_label'), 2), -j['score']))
    return ordenados


# ---------- EXECUÇÃO ----------
def executar(args):
    print("=" * 50 + "\n  Agente de Vagas TI v6.3 (SP / Estágio / IA)\n" + "=" * 50)
    vagas, hist, stats = coletar()
    if not vagas:
        print("ERRO: nenhuma vaga válida encontrada (verifique fontes/parsers).")
        return False

    OUT_FILE.write_text(json.dumps(vagas, ensure_ascii=False, indent=2), encoding="utf-8")

    print(f"{len(vagas)} vagas | top: {sum(v['score'] >= TOP_MIN for v in vagas)}")
    for v in vagas[:5]:
        print(f"  {v['score']:>3} | {v['titulo']} | {v['empresa']} | {v['cidade']} | até {fmt_prazo(v.get('prazo', '')) or '-'}")

    if not EM_ACTIONS:
        note = _VAULT / "Vagas TI - Lucas.md"
        note.write_text(gera_nota_obsidian(vagas), encoding="utf-8")
        print(f"Nota salva em: {note}")

    analise_ia = None
    if getattr(args, "ia", False) or args.email or args.dry_run:
        from ia_vagas import analisar_com_ia
        analise_ia = analisar_com_ia(vagas, usar_gemini=getattr(args, "ia", False))
        print(f"Análise ({analise_ia['fonte']}): {analise_ia['analise_geral']}")

    # Radar de candidaturas best-effort (sem enviar e-mail extra: vai embutido na seção do e-mail)
    radar_info = None
    try:
        import radar_candidaturas as _rc
        r_rad = _rc.executar_ciclo(
            apps_path=_CAND_FILE,
            estado_path=Path(_VAULT) / "dados" / "radar_estado.json",
            nota_path=Path(_VAULT) / "Radar - Candidaturas.md",
            usar_imap=bool(getattr(args, "radar_imap", False)),
            enviar_alertas=False,
        )
        if r_rad.get("ok"):
            radar_info = {
                "alertas": r_rad.get("alertas") or [],
                "resumo": _rc.resumo_funil(_rc.carregar_apps(_CAND_FILE), meta_gupy=r_rad.get("meta_gupy") or 17),
            }
    except Exception as e_rad:
        logger.warning(f"Radar de candidaturas indisponível nesta execução: {type(e_rad).__name__}: {e_rad}")

    html = monta_html(vagas, stats, analise_ia=analise_ia, radar=radar_info)
    # Mesma seleção de monta_html (ordenada por prioridade Estágio/JA):
    novas_ex, rec_ex = selecionar_vagas_email(vagas, top_n=12, recorrentes_n=6)
    vagas_no_email = novas_ex + rec_ex
    n_novas = sum(1 for v in vagas if v.get("nova"))
    est_count = sum(1 for v in vagas if (v.get("nivel_label") or nivel_info(v)[0]) in ("Estágio", "Jovem Aprendiz"))
    assunto = f"Vagas TI em SP - {n_novas} novas desde ultimo envio ({est_count} estagio/aprendiz) - {datetime.now():%d/%m/%Y}"
    if args.dry_run:
        (BASE / "preview.html").write_text(html, encoding="utf-8")
        print("preview.html gerado (dry-run: nada marcado como enviado).")
    elif args.email:
        try:
            envia_email(html, assunto)
        except Exception as e:
            logger.error(f"Falha ao enviar e-mail: {type(e).__name__}: {e}")
            print(f"ERRO ao enviar e-mail: {type(e).__name__}: {e} (nenhuma vaga marcada como enviada)")
            return False

        # Só chega aqui com envio SMTP confirmado: agora sim marca enviada_em e atualiza histórico JSON.
        urls_enviadas = [v.get("url") or v.get("link") or "" for v in vagas_no_email]
        urls_enviadas = [u for u in urls_enviadas if u]
        try:
            import db as _db
            n_marc = _db.marcar_enviadas(urls_enviadas, canal="smtp", vagas=vagas_no_email)
            logger.info(f"Envio SMTP confirmado: {n_marc} URL(s) marcadas como enviadas no banco.")
            print(f"Envio confirmado: {n_marc} vaga(s) do e-mail marcadas como enviadas.")
        except Exception as e_db:
            logger.error(f"Email enviado, mas falha ao gravar enviada_em no DB: {type(e_db).__name__}: {e_db}")
            print(f"[AVISO] E-mail enviado, mas falhou ao gravar status no banco: {e_db}")
        try:
            urls_canon = {(u or "").split("#")[0].split("?")[0].rstrip("/") for u in (carrega_hist() | set(urls_enviadas))}
            urls_canon.discard("")
            salva_hist(urls_canon)
        except Exception as e_h:
            logger.warning(f"Falha ao atualizar historico_vagas.json após envio confirmado: {e_h}")
    if args.telegram:
        linhas = [f"Vagas TI: {len(vagas)} vagas ({sum(v['nova'] for v in vagas)} novas)"]
        linhas += [f"{v['score']} | {v['titulo']} | {', '.join(v.get('motivos', []))} | {v['url']}" for v in vagas[:5]]
        send_telegram("\n".join(linhas))
    return True


def extrair_de_texto_cli(caminho_texto: str, confirmar: bool = False, status: str = "candidatado", nota: str = "", url: str = "") -> int:
    """Integração do Extrator de Vagas (melhoria #1) ao CLI principal, respeitando o Gate da spec.

    - Sem `confirmar=True` (padrão / dry-preview): só extrai localmente por regras e imprime o JSON e
      avisos — NÃO salva candidatura, NÃO grava histórico e NÃO envia e-mail nem chama Gemini.
    - Com `confirmar=True` (usuário confirmou após revisar): chama `salvar_candidatura_confirmada`
      (que aplica dedup por hash empresa+cargo+local, URL canônica e candidaturas existentes).
    Retorna 0 em sucesso (ou duplicata já existente informada) e 2 em erro/entrada inválida.
    """
    p = Path(caminho_texto)
    try:
        texto = p.read_text(encoding="utf-8")
    except OSError as e:
        print(f"ERRO: não foi possível ler o arquivo '{caminho_texto}': {type(e).__name__}: {e}")
        return 2
    if not texto or not texto.strip():
        print("ERRO: o arquivo de texto da vaga está vazio. Nada foi extraído nem salvo.")
        return 2

    from extrator_vagas import extrair_vaga, validar_extracao
    dados = extrair_vaga(texto, url=url)
    print(json.dumps(dados, ensure_ascii=False, indent=2))
    for av in validar_extracao(dados):
        print(f"[AVISO] {av}")

    if not confirmar:
        print("[GATE] Nada foi salvo. Revise o JSON acima; para gravar a candidatura, rode novamente com --confirmar-extracao.")
        return 0

    from extrator_store import salvar_candidatura_confirmada
    res = salvar_candidatura_confirmada(dados, status=status, notas=nota)
    if res.get("salvo"):
        print(f"[OK] Candidatura salva (hash {str(res.get('hash', ''))[:12]}).")
        return 0
    if res.get("duplicada"):
        print(f"[DEDUP] Candidatura já existente — nada duplicado: {res.get('motivo', '')}")
        return 0
    print(f"[ERRO] Nada foi salvo: {res.get('erro') or 'verifique empresa e cargo'}")
    return 2


def _enviador_alertas_radar(assunto, texto, html_corpo=None):
    """Envia alertas novos via e-mail SMTP confirmado (reusa `envia_email`; lança erro se falhar).

    `executar_ciclo` só grava `alertas_emitidos` quando esta função retorna sem exceção e != False.
    """
    corpo_html = (f'<!DOCTYPE html><html><body style="font-family:Arial,sans-serif">'
                  f'{html_corpo or escape(texto or "")}</body></html>')
    envia_email(corpo_html, assunto)
    if os.getenv("TELEGRAM_BOT_TOKEN") and os.getenv("TELEGRAM_CHAT_ID"):
        try:
            send_telegram(f"{assunto}\n\n{texto or ''}"[:3800])
        except Exception:
            pass
    return True


def _executar_radar_cli(usar_imap=False, enviar_alertas=False):
    """Roda ciclo do radar nos caminhos atuais (`_CAND_FILE`/`_VAULT`, lidos em tempo de chamada)."""
    import radar_candidaturas as rc
    r = rc.executar_ciclo(
        apps_path=_CAND_FILE,
        estado_path=Path(_VAULT) / "dados" / "radar_estado.json",
        nota_path=Path(_VAULT) / "Radar - Candidaturas.md",
        usar_imap=bool(usar_imap),
        enviar_alertas=bool(enviar_alertas),
        enviador_alertas=_enviador_alertas_radar if enviar_alertas else None,
    )
    apps = rc.carregar_apps(_CAND_FILE)
    resumo = rc.resumo_funil(apps, meta_gupy=r.get("meta_gupy") or 17)
    return r, resumo, apps


def main(argv=None):
    global DEBUG
    ap = argparse.ArgumentParser()
    ap.add_argument("--email", action="store_true", help="busca e envia email")
    ap.add_argument("--dry-run", action="store_true", help="gera preview.html sem enviar")
    ap.add_argument("--debug", action="store_true", help="mostra campos e estados brutos da Gupy")
    ap.add_argument("--telegram", action="store_true", help="envia resumo via Telegram")
    ap.add_argument("--ia", action="store_true", help="usa Gemini para selecionar/justificar vagas (fallback regras)")
    ap.add_argument("--schedule", action="store_true", help="modo agendado (a cada 24h)")
    ap.add_argument("--candidatura", type=str, help="registrar candidatura")
    ap.add_argument("--extrair-vaga", type=str, default="", dest="extrair_vaga",
                    help="extrai vaga de arquivo de texto .txt/.md (prévia local; só salva com --confirmar-extracao)")
    ap.add_argument("--confirmar-extracao", action="store_true", dest="confirmar_extracao",
                    help="Gate: confirma e salva a candidatura extraída por --extrair-vaga")
    ap.add_argument("--status", type=str, default=None, choices=list(APPLICATION_STATUSES),
                    help="status do funil (padrão para nova candidatura: candidatado)")
    ap.add_argument("--nota", type=str, default="")
    ap.add_argument("--empresa", type=str, default="")
    ap.add_argument("--link", type=str, default="")
    ap.add_argument("--score", type=int, default=0)
    ap.add_argument("--proximo-passo", type=str, default="", dest="proximo_passo")
    ap.add_argument("--id-candidatura", type=str, default="", dest="id_candidatura",
                    help="ID estável da candidatura (identificação por ID em vez de título)")
    ap.add_argument("--atualizar-candidatura", type=str, default="", dest="atualizar_candidatura",
                    help="atualiza manualmente candidatura existente por ID ou chave (aceita --status/--etapa/--prazo/--retorno)")
    ap.add_argument("--prazo", type=str, default="", help="prazo da etapa/teste (YYYY-MM-DD ou DD/MM/YYYY)")
    ap.add_argument("--data-entrevista", type=str, default="", dest="data_entrevista",
                    help="data/hora da entrevista (YYYY-MM-DD ou DD/MM/YYYY)")
    ap.add_argument("--etapa", type=str, default="", help="etapa do funil (inscricao, triagem, teste, entrevista, dinamica, proposta, admissional, contratado, reprovado)")
    ap.add_argument("--retorno", type=str, default="", help="último retorno recebido da empresa/plataforma")
    ap.add_argument("--local", type=str, default="", help="cidade/local da vaga (para faixa de distância)")
    ap.add_argument("--distancia", type=str, default="", help="faixa de distância explícita (perto, media, longe, remoto)")
    ap.add_argument("--radar", action="store_true", help="roda ciclo do radar de candidaturas e mostra resumo (sem buscar vagas)")
    ap.add_argument("--radar-imap", action="store_true", dest="radar_imap",
                    help="permite leitura IMAP do Gmail em modo somente leitura (pula sem EMAIL_PASSWORD)")
    ap.add_argument("--enviar-alertas", action="store_true", dest="enviar_alertas",
                    help="envia consolidado apenas de alertas novos (marca emitidos só após SMTP confirmado)")
    ap.add_argument("--listar", action="store_true")
    ap.add_argument("--stats", action="store_true")
    ap.add_argument("--entrevista", type=str)
    ap.add_argument("--curriculo", type=str)
    ap.add_argument("--dashboard", action="store_true")
    ap.add_argument("--analytics", action="store_true")
    args = ap.parse_args(argv)
    DEBUG = args.debug

    if args.extrair_vaga:
        codigo = extrair_de_texto_cli(
            args.extrair_vaga, confirmar=args.confirmar_extracao,
            status=args.status or "candidatado", nota=args.nota, url=args.link,
        )
        if codigo:
            sys.exit(codigo)
        return
    if args.listar:
        return list_applications()
    if args.stats or args.analytics:
        return show_analytics()
    if args.entrevista:
        generate_interview_prep(args.entrevista); return
    if args.curriculo:
        generate_tailored_resume(args.curriculo); return
    if args.dashboard:
        generate_dashboard(); return

    ident_atualizar = args.atualizar_candidatura or (args.id_candidatura if not args.candidatura else "")
    if ident_atualizar:
        import radar_candidaturas as rc
        item = rc.atualizar_candidatura_manual(
            ident_atualizar,
            status=args.status,
            etapa=args.etapa or None,
            prazo=args.prazo if args.prazo != "" else None,
            data_entrevista=args.data_entrevista if args.data_entrevista != "" else None,
            ultimo_retorno=args.retorno if args.retorno != "" else None,
            proximo_passo=args.proximo_passo or None,
            notas=args.nota if args.nota != "" else None,
            apps_path=_CAND_FILE,
            permitir_regressao=True,
        )
        if item is None:
            print(f"Candidatura não encontrada para ID/chave: {ident_atualizar}")
            sys.exit(2)
        print(f"[OK] Atualizada manualmente: {item.get('empresa')} | {item.get('vaga')} | {item.get('status')} | etapa={item.get('etapa')} | prazo={item.get('prazo')}")
        try:
            _executar_radar_cli(usar_imap=False, enviar_alertas=False)
        except Exception as e_nota:
            logger.warning(f"Nota do radar não regenerada após atualização manual: {e_nota}")
        return

    if args.radar or args.enviar_alertas:
        r, resumo, _ = _executar_radar_cli(usar_imap=args.radar_imap, enviar_alertas=args.enviar_alertas)
        if not r.get("ok"):
            print(f"[ERRO] Ciclo do radar falhou: {r.get('erro', 'erro desconhecido')}")
            sys.exit(1)
        print(f"Radar de candidaturas: {resumo['total']} total | ativas {resumo['ativas']} | Gupy {resumo['gupy_identificadas']}/{resumo['meta_gupy']}")
        claro = resumo.get("claro") or {}
        if claro:
            print(f"Claro 2027: status={claro.get('status')} etapa={claro.get('etapa')} prazo={claro.get('prazo')}")
        print(f"Por status: {resumo.get('por_status')}")
        print(f"Alertas ativos: {len(r.get('alertas') or [])} | enviados externamente agora: {bool(r.get('enviado_externo'))}")
        imap_info = r.get("imap") or {}
        if args.radar_imap and not imap_info.get("imap_usado"):
            print(f"IMAP não usado: {imap_info.get('motivo') or imap_info.get('erro') or 'sem mensagens novas'}")
        print(f"Nota Markdown: {r.get('nota_path')}")
        return

    if args.candidatura:
        track_application(args.candidatura, args.status or "candidatado", args.nota, args.link,
                          args.score, args.empresa, args.proximo_passo,
                          app_id=args.id_candidatura, prazo=args.prazo,
                          data_entrevista=args.data_entrevista, etapa=args.etapa,
                          retorno=args.retorno, local=args.local, distancia=args.distancia)
        return

    ok = executar(args)
    if args.schedule:
        print("Modo agendado: rodando a cada 24h")
        while True:
            time.sleep(86400)
            executar(args)
    elif not ok:
        sys.exit(1)


if __name__ == "__main__":
    main()
