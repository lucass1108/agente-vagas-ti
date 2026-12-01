import logging
try:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
except Exception:
    pass
logger = logging.getLogger("streamlit_app")

import streamlit as st
import json
import os
import sys
import re
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

def load_latest_jobs():
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ultimas_vagas.json")
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return []
    return []

# ============================================================
# CONFIGURAÇÃO DA PÁGINA
# ============================================================
st.set_page_config(
    page_title="Buscador de Vagas TI",
    page_icon="💼",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ============================================================
# CSS CUSTOMIZADO (design moderno)
# ============================================================
st.markdown("""
<style>
    @import url('https://fonts.googleapis.com/css2?family=Inter:wght@300;400;500;600;700;800&display=swap');

    * { font-family: 'Inter', sans-serif; }

    /* Fundo geral */
    .stApp {
        background: linear-gradient(180deg, #0f0c29 0%, #1a1a2e 50%, #16213e 100%);
    }

    /* Sidebar */
    section[data-testid="stSidebar"] {
        background: linear-gradient(180deg, #1a1a2e 0%, #16213e 100%);
        border-right: 1px solid rgba(255,255,255,0.1);
    }
    section[data-testid="stSidebar"] * {
        color: #e0e0e0 !important;
    }
    section[data-testid="stSidebar"] .stRadio label {
        padding: 8px 12px;
        border-radius: 8px;
        transition: all 0.2s;
    }
    section[data-testid="stSidebar"] .stRadio label:hover {
        background: rgba(102, 126, 234, 0.2);
    }

    /* Header principal */
    .main-header {
        background: linear-gradient(135deg, #667eea 0%, #764ba2 50%, #f093fb 100%);
        padding: 3rem 2rem;
        border-radius: 20px;
        color: white;
        margin-bottom: 2rem;
        text-align: center;
        box-shadow: 0 12px 40px rgba(102, 126, 234, 0.4);
        position: relative;
        overflow: hidden;
    }
    .main-header::before {
        content: '';
        position: absolute;
        top: -50%;
        left: -50%;
        width: 200%;
        height: 200%;
        background: radial-gradient(circle, rgba(255,255,255,0.1) 0%, transparent 70%);
        animation: pulse 4s ease-in-out infinite;
    }
    @keyframes pulse {
        0%, 100% { transform: scale(1); opacity: 0.5; }
        50% { transform: scale(1.1); opacity: 0.8; }
    }
    .main-header h1 { margin: 0; font-size: 2.8rem; font-weight: 800; text-shadow: 0 2px 4px rgba(0,0,0,0.2); position: relative; z-index: 1; }
    .main-header p { margin: 0.8rem 0 0 0; opacity: 0.95; font-size: 1.2rem; font-weight: 300; position: relative; z-index: 1; }

    /* Header admin */
    .admin-header {
        background: linear-gradient(135deg, #f093fb 0%, #f5576c 50%, #ff6b6b 100%);
        padding: 3rem 2rem;
        border-radius: 20px;
        color: white;
        margin-bottom: 2rem;
        text-align: center;
        box-shadow: 0 12px 40px rgba(245, 87, 108, 0.4);
        position: relative;
        overflow: hidden;
    }
    .admin-header h1 { margin: 0; font-size: 2.8rem; font-weight: 800; text-shadow: 0 2px 4px rgba(0,0,0,0.2); }
    .admin-header p { margin: 0.8rem 0 0 0; opacity: 0.95; font-size: 1.2rem; font-weight: 300; }

    /* Cards de vaga */
    .job-card {
        background: rgba(255,255,255,0.05);
        backdrop-filter: blur(10px);
        border: 1px solid rgba(255,255,255,0.1);
        border-radius: 16px;
        padding: 1.5rem;
        margin: 1rem 0;
        transition: all 0.3s ease;
        border-left: 4px solid #667eea;
    }
    .job-card:hover {
        background: rgba(255,255,255,0.08);
        transform: translateY(-4px);
        box-shadow: 0 12px 32px rgba(102, 126, 234, 0.2);
    }

    /* Score badge */
    .score-badge {
        display: inline-block;
        padding: 6px 16px;
        border-radius: 24px;
        color: white;
        font-weight: 700;
        font-size: 0.9rem;
        margin-right: 8px;
        box-shadow: 0 2px 8px rgba(0,0,0,0.2);
    }
    .score-high { background: linear-gradient(135deg, #22c55e, #10b981); }
    .score-med { background: linear-gradient(135deg, #f59e0b, #eab308); }
    .score-low { background: linear-gradient(135deg, #ef4444, #dc2626); }

    /* Skill tags */
    .skill-tag {
        display: inline-block;
        background: linear-gradient(135deg, #667eea, #764ba2);
        color: white;
        padding: 4px 12px;
        border-radius: 16px;
        font-size: 0.8rem;
        margin: 3px;
        font-weight: 500;
        box-shadow: 0 2px 4px rgba(102, 126, 234, 0.3);
    }

    /* Stat cards */
    .stat-card {
        background: rgba(255,255,255,0.05);
        backdrop-filter: blur(10px);
        border: 1px solid rgba(255,255,255,0.1);
        border-radius: 16px;
        padding: 1.5rem;
        text-align: center;
        transition: all 0.3s;
    }
    .stat-card:hover {
        background: rgba(255,255,255,0.08);
        transform: translateY(-2px);
    }
    .stat-number { font-size: 2.5rem; font-weight: 800; background: linear-gradient(135deg, #667eea, #f093fb); -webkit-background-clip: text; -webkit-text-fill-color: transparent; }
    .stat-label { color: #aaa; font-size: 0.9rem; margin-top: 4px; font-weight: 500; }

    /* Admin badge */
    .admin-badge {
        background: linear-gradient(135deg, #f5576c, #f093fb);
        color: white;
        padding: 6px 16px;
        border-radius: 20px;
        font-size: 0.85rem;
        font-weight: 600;
        box-shadow: 0 2px 8px rgba(245, 87, 108, 0.3);
    }

    /* Section title */
    .section-title {
        font-size: 1.4rem;
        font-weight: 700;
        color: #fff;
        margin: 1.5rem 0 1rem 0;
        padding-bottom: 0.5rem;
        border-bottom: 2px solid #667eea;
    }

    /* Info boxes */
    .info-box {
        background: rgba(102, 126, 234, 0.1);
        border-left: 4px solid #667eea;
        padding: 1rem 1.2rem;
        border-radius: 8px;
        margin: 1rem 0;
        color: #e0e0e0;
    }
    .success-box {
        background: rgba(34, 197, 94, 0.1);
        border-left: 4px solid #22c55e;
        padding: 1rem 1.2rem;
        border-radius: 8px;
        margin: 1rem 0;
        color: #e0e0e0;
    }
    .warning-box {
        background: rgba(234, 179, 8, 0.1);
        border-left: 4px solid #eab308;
        padding: 1rem 1.2rem;
        border-radius: 8px;
        margin: 1rem 0;
        color: #e0e0e0;
    }

    /* Sidebar logo */
    .sidebar-logo {
        text-align: center;
        padding: 1rem 0;
        margin-bottom: 1rem;
    }
    .sidebar-logo h2 {
        background: linear-gradient(135deg, #667eea, #f093fb);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        font-weight: 800;
        margin: 0;
        font-size: 1.5rem;
    }
    .sidebar-logo p {
        color: #888;
        font-size: 0.8rem;
        margin: 0;
    }

    /* Feature cards */
    .feature-card {
        background: rgba(255,255,255,0.05);
        backdrop-filter: blur(10px);
        border: 1px solid rgba(255,255,255,0.1);
        border-radius: 16px;
        padding: 1.5rem;
        margin: 0.8rem 0;
        transition: all 0.3s;
    }
    .feature-card:hover {
        background: rgba(255,255,255,0.08);
        transform: translateY(-2px);
        box-shadow: 0 8px 24px rgba(0,0,0,0.2);
    }
    .feature-card h3 {
        background: linear-gradient(135deg, #667eea, #f093fb);
        -webkit-background-clip: text;
        -webkit-text-fill-color: transparent;
        margin-top: 0;
        font-weight: 700;
    }

    /* Buttons */
    .stButton > button {
        border-radius: 10px;
        font-weight: 600;
        transition: all 0.3s;
        border: none;
    }
    .stButton > button:hover {
        transform: translateY(-2px);
        box-shadow: 0 6px 16px rgba(102, 126, 234, 0.4);
    }
    .stButton > button[kind="primary"] {
        background: linear-gradient(135deg, #667eea, #764ba2);
        color: white;
    }

    /* Expander */
    div[data-testid="stExpander"] {
        background: rgba(255,255,255,0.03);
        border: 1px solid rgba(255,255,255,0.1);
        border-radius: 12px;
        margin: 0.5rem 0;
    }

    /* Inputs */
    .stTextInput > div > div > input,
    .stTextArea > div > div > textarea,
    .stSelectbox > div > div {
        background: rgba(255,255,255,0.05);
        border: 1px solid rgba(255,255,255,0.15);
        border-radius: 10px;
        color: #e0e0e0;
    }

    /* Metrics */
    div[data-testid="stMetric"] {
        background: rgba(255,255,255,0.05);
        border: 1px solid rgba(255,255,255,0.1);
        border-radius: 12px;
        padding: 1rem;
    }
    div[data-testid="stMetric"] label {
        color: #aaa !important;
    }
    div[data-testid="stMetric"] div[data-testid="stMetricValue"] {
        color: #667eea !important;
        font-weight: 700;
    }

    /* Dataframe */
    div[data-testid="stDataFrame"] {
        border-radius: 12px;
        overflow: hidden;
    }

    /* Footer */
    .footer {
        text-align: center;
        color: #666;
        font-size: 0.85rem;
        margin-top: 3rem;
        padding-top: 1.5rem;
        border-top: 1px solid rgba(255,255,255,0.1);
    }

    /* Chat messages */
    .chat-user {
        background: rgba(102, 126, 234, 0.15);
        border-radius: 12px;
        padding: 1rem 1.2rem;
        margin: 0.5rem 0;
        border-left: 3px solid #667eea;
    }
    .chat-bot {
        background: rgba(245, 87, 108, 0.1);
        border-radius: 12px;
        padding: 1rem 1.2rem;
        margin: 0.5rem 0;
        border-left: 3px solid #f5576c;
    }
</style>
""", unsafe_allow_html=True)

# ============================================================
# ESTADO DA SESSÃO
# ============================================================
if "resume_text" not in st.session_state:
    st.session_state.resume_text = ""
if "resume_skills" not in st.session_state:
    st.session_state.resume_skills = []
if "jobs" not in st.session_state:
    st.session_state.jobs = []
if "searched" not in st.session_state:
    st.session_state.searched = False
if "admin_mode" not in st.session_state:
    st.session_state.admin_mode = False
if "selected_area" not in st.session_state:
    st.session_state.selected_area = "Todas as vagas de TI"
if "chat_history" not in st.session_state:
    st.session_state.chat_history = []
if "public_chat" not in st.session_state:
    st.session_state.public_chat = []
if "gemini_last_call" not in st.session_state:
    st.session_state.gemini_last_call = 0
if "gemini_call_count" not in st.session_state:
    st.session_state.gemini_call_count = 0

# ============================================================
# PERFIL ADMIN (Lucas)
# ============================================================
ADMIN_PROFILE = {
    "name": "Lucas Barbosa Pedro",
    "location": "São Paulo - SP",
    "skills": ["python", "sql", "html", "css", "flask", "mysql", "git", "github",
               "windows", "excel", "office", "redes", "linux", "atendimento",
               "backoffice", "suporte"],
    "education": "ADS — UNIFECAF (2º semestre)",
    "experience": "Agente de Relacionamento I (Backoffice) — Sercom/Claro",
    "projects": ["FinanceTracker (Python, Flask, MySQL)", "BrutalFit Expo (Python, MySQL)"],
    "achievements": ["Medalha de ouro CUCO/USP", "Medalhista OBMEP", "Medalhista OMASP"],
    "english": "Intermediário (CNA)",
}

ADMIN_KEY = os.environ.get("ADMIN_KEY", "")
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")

# ============================================================
# FUNÇÕES
# ============================================================
SKILL_KEYWORDS = [
    "python", "java", "javascript", "typescript", "c#", "c++", "php", "ruby", "go", "rust",
    "sql", "mysql", "postgresql", "mongodb", "redis", "oracle", "sqlite",
    "html", "css", "react", "angular", "vue", "node", "django", "flask", "spring",
    "docker", "kubernetes", "aws", "azure", "gcp", "linux", "windows", "git", "github",
    "excel", "office", "power bi", "tableau", "figma", "photoshop",
    "redes", "networking", "tcp/ip", "dns", "wifi", "firewall",
    "suporte", "help desk", "atendimento", "backoffice",
    "dados", "data", "analytics", "machine learning",
    "scrum", "agile", "kanban", "jira", "trello",
    "ingles", "english", "espanhol", "spanish",
]

def extract_skills_from_text(text):
    text_lower = text.lower()
    found = []
    for skill in SKILL_KEYWORDS:
        if skill in text_lower:
            found.append(skill)
    return list(set(found))

def extract_experience_years(text):
    patterns = [r'(\d+)\s*anos?\s*(?:de\s*)?experiência', r'(\d+)\s*years?\s*(?:of\s*)?experience']
    for pat in patterns:
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            return int(m.group(1))
    return 0

def score_job_generic(job, skills):
    text = (job.get("title", "") + " " + job.get("description", "")).lower()
    score = 0
    skill_hits = sum(1 for s in skills if s in text)
    score += min(skill_hits * 8, 40)
    ti_kw = ["ti", "tecnologia", "suporte", "desenvolvimento", "dados", "sistemas",
             "informática", "informatica", "help desk", "analista", "dev", "software"]
    area_hits = sum(1 for kw in ti_kw if kw in text)
    score += min(area_hits * 4, 20)
    level_kw = ["jovem aprendiz", "estágio", "estagiário", "aprendiz", "trainee", "estagiario"]
    if any(kw in text for kw in level_kw):
        score += 20
    if "são paulo" in text or "sao paulo" in text or "sp" in text:
        score += 10
    elif "remoto" in text or "híbrido" in text or "hibrido" in text:
        score += 8
    other_cities = ["rio de janeiro", "curitiba", "porto alegre", "belo horizonte", "salvador",
                    "fortaleza", "recife", "brasília", "manaus", "florianópolis"]
    if any(c in text for c in other_cities):
        score -= 30
    return max(0, min(100, score))

import requests
from bs4 import BeautifulSoup
from urllib.parse import quote_plus

def fetch_with_retry(url, headers, max_retries=3):
    for attempt in range(max_retries):
        try:
            resp = requests.get(url, headers=headers, timeout=15)
            if resp.status_code == 200:
                return resp
            time.sleep(2)
        except Exception:
            time.sleep(2)
    return None

def search_jobs(skills, area=""):
    area_queries = {
        "Todas as vagas de TI": [
            "jovem aprendiz ti São Paulo", "estágio ti São Paulo",
            "estágio ti suporte São Paulo", "estágio desenvolvimento São Paulo",
            "estágio dados São Paulo", "estágio help desk São Paulo",
            "trainee ti São Paulo",
        ],
        "Jovem Aprendiz TI": ["jovem aprendiz ti São Paulo", "jovem aprendiz tecnologia São Paulo", "jovem aprendiz informatica São Paulo"],
        "Estagio Suporte Tecnico": ["estágio suporte técnico São Paulo", "estágio suporte ti São Paulo", "estágio help desk São Paulo"],
        "Estagio Desenvolvimento (Backend)": ["estágio desenvolvimento backend São Paulo", "estágio desenvolvedor python São Paulo", "estágio back-end São Paulo"],
        "Estagio Desenvolvimento (Frontend)": ["estágio desenvolvimento frontend São Paulo", "estágio desenvolvedor web São Paulo", "estágio frontend react São Paulo"],
        "Estagio Desenvolvimento (Full Stack)": ["estágio desenvolvimento full stack São Paulo", "estágio desenvolvedor fullstack São Paulo"],
        "Estagio Dados / BI": ["estágio dados São Paulo", "estágio analista dados São Paulo", "estágio business intelligence São Paulo"],
        "Estagio Infraestrutura / Redes": ["estágio infraestrutura São Paulo", "estágio redes São Paulo", "estágio infra ti São Paulo"],
        "Estagio Help Desk": ["estágio help desk São Paulo", "estágio suporte técnico São Paulo"],
        "Estagio Analista de Sistemas": ["estágio analista sistemas São Paulo", "estágio analista ti São Paulo"],
        "Trainee TI": ["trainee ti São Paulo", "trainee tecnologia São Paulo"],
    }
    queries = area_queries.get(area, ["estágio ti São Paulo", "jovem aprendiz ti São Paulo"])
    for skill in skills[:3]:
        queries.append(f"estágio {skill} São Paulo")
    if area and area not in area_queries:
        queries.insert(0, f"estágio {area} São Paulo")

    jobs = []
    seen = set()
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36",
        "Accept-Language": "pt-BR,pt;q=0.9",
    }
    for query in queries:
        try:
            url = f"https://www.bing.com/search?q={quote_plus(query)}"
            resp = fetch_with_retry(url, headers)
            if not resp:
                continue
            soup = BeautifulSoup(resp.text, "html.parser")
            for result in soup.select("li.b_algo"):
                title_el = result.select_one("h2 a")
                snippet_el = result.select_one(".b_caption p")
                if not title_el:
                    continue
                title = title_el.get_text(strip=True)
                link = title_el.get("href", "")
                snippet = snippet_el.get_text(strip=True) if snippet_el else ""
                combined = (title + " " + snippet).lower()
                ti_kw = ["ti", "tecnologia", "suporte", "desenvolvimento", "dados", "sistemas",
                         "informática", "informatica", "help desk", "analista", "dev", "software",
                         "hardware", "redes", "python", "sql", "flask", "mysql", "estágio", "estagio",
                         "aprendiz", "trainee", "jovem aprendiz"]
                if not any(kw in combined for kw in ti_kw):
                    continue
                other = ["rio de janeiro", "curitiba", "porto alegre", "belo horizonte", "salvador",
                         "fortaleza", "recife", "brasília", "manaus", "florianópolis"]
                if any(c in combined for c in other):
                    continue
                key = title.lower().strip()
                if key in seen:
                    continue
                seen.add(key)
                jobs.append({"title": title, "link": link, "description": snippet, "source": "Bing"})
            time.sleep(0.5)
        except Exception:
            pass
    return jobs

def gemini_available():
    now = time.time()
    if now - st.session_state.gemini_last_call > 60:
        st.session_state.gemini_call_count = 0
    if st.session_state.gemini_call_count >= 14:
        wait = 60 - (now - st.session_state.gemini_last_call)
        return False, max(0, int(wait))
    return True, 0

def call_gemini(prompt, context=""):
    if not GEMINI_API_KEY:
        return "Chave do Gemini nao configurada. Adicione GEMINI_API_KEY nos Secrets do Streamlit."
    available, wait = gemini_available()
    if not available:
        return f"Limite de requisicoes atingido. Aguarde {wait} segundos."
    try:
        import urllib.request
        url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={GEMINI_API_KEY}"
        full_prompt = f"""Voce e um assistente de carreira especializado em vagas de TI para Lucas Barbosa Pedro.

PERFIL DO LUCAS:
- Nome: Lucas Barbosa Pedro
- Localizacao: Sao Paulo - SP
- Formacao: ADS (UNIFECAF, 2 semestre)
- Skills: Python, SQL, Flask, MySQL, Git, HTML/CSS, Windows, Redes, Linux
- Experiencia: Backoffice/Atendimento (Sercom/Claro) desde jan/2026
- Projetos: FinanceTracker (Python+Flask+MySQL), BrutalFit Expo (Python+MySQL)
- Diferenciais: Medalhista CUCO/USP (ouro), OBMEP, OMASP; ingles intermediario
- Objetivo: Jovem Aprendiz / Estagio em TI (suporte, dados ou desenvolvimento)

{context}

Responda de forma concisa e util. Use portugues brasileiro.

Pergunta: {prompt}"""
        data = json.dumps({
            "contents": [{"parts": [{"text": full_prompt}]}],
            "generationConfig": {"temperature": 0.7, "maxOutputTokens": 1024},
        }).encode()
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})
        resp = urllib.request.urlopen(req, timeout=30)
        result = json.loads(resp.read())
        text = result["candidates"][0]["content"]["parts"][0]["text"]
        st.session_state.gemini_last_call = time.time()
        st.session_state.gemini_call_count += 1
        return text
    except Exception as e:
        return f"Erro ao chamar Gemini: {str(e)}"

def chatbot_response(msg):
    msg_lower = msg.lower().strip()
    if any(w in msg_lower for w in ["oi", "ola", "hey", "hi", "bom dia", "boa tarde", "boa noite"]):
        return "Ola! Eu sou o bbzinho, seu assistente de vagas! Como posso ajudar? Use /ajuda para ver os comandos."
    if any(w in msg_lower for w in ["ajuda", "help", "comandos"]):
        return ("Comandos disponiveis:\n"
                "- /buscar - Buscar vagas de TI\n"
                "- /area - Ver areas disponiveis\n"
                "- /dicas - Dicas para candidatura\n"
                "- /curriculo - Como preparar curriculo\n"
                "- /entrevista - Dicas de entrevista\n"
                "- /sobre - Sobre o buscador")
    if any(w in msg_lower for w in ["buscar", "vagas", "procurar"]):
        return "Va para a aba 'Buscar Vagas' e clique em 'Buscar Vagas Agora'. Para melhores resultados, analise seu curriculo primeiro em 'Meu Curriculo'."
    if any(w in msg_lower for w in ["area", "areas"]):
        return ("Areas disponiveis:\n"
                "- Todas as vagas de TI\n"
                "- Jovem Aprendiz TI\n"
                "- Estagio Suporte Tecnico\n"
                "- Estagio Desenvolvimento (Backend/Frontend/Full Stack)\n"
                "- Estagio Dados / BI\n"
                "- Estagio Infraestrutura / Redes\n"
                "- Estagio Help Desk\n"
                "- Estagio Analista de Sistemas\n"
                "- Trainee TI\n\n"
                "Selecione a area na aba 'Meu Curriculo'.")
    if any(w in msg_lower for w in ["dicas", "dica", "candidatura"]):
        return ("Dicas para candidatura:\n"
                "1. Mantenha seu curriculo atualizado\n"
                "2. Destaque projetos no GitHub\n"
                "3. Personalize o curriculo para cada vaga\n"
                "4. Candidate-se cedo (primeiras 24h)\n"
                "5. Acompanhe o status das candidaturas\n"
                "6. Faca follow-up apos 7 dias")
    if any(w in msg_lower for w in ["curriculo", "resume", "cv"]):
        return ("Para preparar um bom curriculo:\n"
                "1. Cole seu curriculo na aba 'Meu Curriculo'\n"
                "2. O sistema analisa suas skills automaticamente\n"
                "3. As vagas sao ranqueadas por compatibilidade\n"
                "4. Destaque projetos praticos (GitHub)\n"
                "5. Mencione conquistas e certificacoes")
    if any(w in msg_lower for w in ["entrevista", "interview"]):
        return ("Dicas para entrevista:\n"
                "1. Pesquise sobre a empresa\n"
                "2. Prepare exemplos (tecnica STAR)\n"
                "3. Tenha perguntas para o entrevistador\n"
                "4. Chegue 10 min antes\n"
                "5. Vista-se adequadamente\n"
                "6. Teste camera/microfone se online")
    if any(w in msg_lower for w in ["sobre", "o que e", "funciona"]):
        return ("O Buscador de Vagas TI encontra vagas de Jovem Aprendiz e Estagio em TI em Sao Paulo.\n"
                "Funcionalidades:\n"
                "- Busca em multiplas fontes (Bing, Indeed, Vagas.com, etc.)\n"
                "- Ranqueamento por compatibilidade com seu curriculo\n"
                "- Selecao de area/vaga desejada\n"
                "- Upload e analise de curriculo\n"
                "- Totalmente gratuito!")
    if any(w in msg_lower for w in ["obrigado", "valeu", "thanks"]):
        return "De nada! Boa sorte na busca por vagas! Se precisar de mais ajuda, use /ajuda."
    return "Nao entendi. Use /ajuda para ver os comandos disponiveis. - bbzinho"

# ============================================================
# SIDEBAR
# ============================================================
with st.sidebar:
    st.markdown("""
    <div class="sidebar-logo">
        <h2>VagasTI</h2>
        <p>Buscador inteligente de vagas</p>
    </div>
    """, unsafe_allow_html=True)

    if st.session_state.admin_mode:
        st.markdown('<div style="text-align:center;margin-bottom:1rem;"><span class="admin-badge">MODO ADMIN</span></div>', unsafe_allow_html=True)

    if st.session_state.admin_mode:
        page = st.radio("Menu", [
            "Buscar Vagas",
            "Meu Currículo",
            "Candidaturas",
            "Prep Entrevista",
            "Currículo Personalizado",
            "Currículo IA",
            "Analytics",
            "Agente IA",
            "Acesso Admin",
        ], label_visibility="collapsed")
    else:
        page = st.radio("Menu", [
            "Buscar Vagas",
            "Meu Curriculo",
            "Chat",
            "Acesso Admin",
        ], label_visibility="collapsed")

    st.markdown("---")
    if not st.session_state.admin_mode:
        st.markdown("**Dica:** Cole seu curriculo para buscas personalizadas!")
    else:
        st.markdown("**Perfil:** Lucas Barbosa Pedro")
        st.markdown("**Skills:** Python, SQL, Flask, MySQL")
        st.markdown("**Local:** Sao Paulo - SP")

# ============================================================
# HEADER
# ============================================================
if st.session_state.admin_mode:
    st.markdown("""
    <div class="admin-header">
        <h1>Painel Administrador</h1>
        <p>Todas as ferramentas disponiveis. Busque vagas com seu perfil personalizado.</p>
    </div>
    """, unsafe_allow_html=True)
else:
    st.markdown("""
    <div class="main-header">
        <h1>Buscador de Vagas em TI</h1>
        <p>Encontre vagas de Jovem Aprendiz e Estagio em TI em Sao Paulo</p>
        <p style="font-size:0.9rem;opacity:0.8;margin-top:1rem;">Gratuito | Personalizado | Inteligente</p>
    </div>
    """, unsafe_allow_html=True)

# ============================================================
# PÁGINA: ACESSO ADMIN
# ============================================================
if page == "Acesso Admin":
    st.title("Acesso Administrador")
    if st.session_state.admin_mode:
        st.success("Modo administrador ativado!")
        st.markdown(f"**Bem-vindo!**")
        st.markdown(f"- Localizacao: Sao Paulo - SP")
        st.markdown(f"- Formacao: ADS - UNIFECAF (2 semestre)")
        st.markdown(f"- Skills: Python, SQL, Flask, MySQL, Git, HTML/CSS")
        st.markdown(f"- Projetos: FinanceTracker, BrutalFit Expo")
        if st.button("Sair do modo admin"):
            st.session_state.admin_mode = False
            st.rerun()
    else:
        st.markdown("Insira sua chave de acesso para desbloquear o painel administrador.")
        key_input = st.text_input("Chave de acesso:", type="password", placeholder="Digite a chave...")
        if st.button("Entrar"):
            if key_input == os.environ.get("ADMIN_KEY", "") and key_input:
                st.session_state.admin_mode = True
                # Carrega perfil do admin como skills
                st.session_state.resume_skills = ADMIN_PROFILE["skills"]
                st.session_state.resume_text = f"Perfil: {ADMIN_PROFILE['name']} - {ADMIN_PROFILE['education']} - Skills: {', '.join(ADMIN_PROFILE['skills'])}"
                st.session_state.selected_area = "Todas as vagas de TI"
                st.success("Acesso concedido! Modo administrador ativado.")
                st.rerun()
            else:
                st.error("Chave invalida. Acesso negado.")

# ============================================================
# PÁGINA: MEU CURRÍCULO
# ============================================================
elif page == "Meu Curriculo":
    st.title("Meu Currículo")
    st.markdown("Cole seu currículo abaixo para que o buscador encontre vagas compatíveis com seu perfil.")
    st.info("Privacidade: seu curriculo e processado apenas na sessao e nao e armazenado em disco nem enviado a terceiros. No modo admin, skills e candidaturas podem ser enviadas ao Gemini para respostas contextualizadas.")

    st.subheader("Qual area/vaga voce busca?")
    area_options = [
        "Todas as vagas de TI",
        "Jovem Aprendiz TI",
        "Estagio Suporte Tecnico",
        "Estagio Desenvolvimento (Backend)",
        "Estagio Desenvolvimento (Frontend)",
        "Estagio Desenvolvimento (Full Stack)",
        "Estagio Dados / BI",
        "Estagio Infraestrutura / Redes",
        "Estagio Help Desk",
        "Estagio Analista de Sistemas",
        "Trainee TI",
        "Outro (personalizado)",
    ]
    selected_area = st.selectbox("Selecione a area desejada:", area_options)
    if selected_area == "Outro (personalizado)":
        custom_area = st.text_input("Digite a area/vaga desejada:")
        selected_area = custom_area if custom_area else "Estagio TI"

    st.session_state.selected_area = selected_area

    col1, col2 = st.columns([2, 1])

    with col1:
        resume_input = st.text_area(
            "Cole seu curriculo aqui:",
            value=st.session_state.resume_text,
            height=300,
            placeholder="Cole o texto do seu curriculo...",
        )

        uploaded_file = st.file_uploader("Ou envie um arquivo (.txt)", type=["txt"])
        if uploaded_file:
            resume_input = uploaded_file.read().decode("utf-8")

        if st.button("Analisar Curriculo", type="primary"):
            if resume_input.strip():
                st.session_state.resume_text = resume_input
                skills = extract_skills_from_text(resume_input)
                st.session_state.resume_skills = skills
                exp_years = extract_experience_years(resume_input)
                st.success(f"Curriculo analisado! {len(skills)} skills encontradas.")
                st.subheader("Skills detectadas:")
                for skill in skills:
                    st.markdown(f'<span class="skill-tag">{skill}</span>', unsafe_allow_html=True)
                if exp_years > 0:
                    st.info(f"Experiencia estimada: {exp_years} anos")
            else:
                st.warning("Cole ou envie um curriculo primeiro.")

    with col2:
        if st.session_state.resume_skills:
            st.subheader("Resumo do Perfil")
            st.markdown(f"**Skills ({len(st.session_state.resume_skills)}):**")
            for skill in st.session_state.resume_skills:
                st.markdown(f"- {skill}")
        else:
            st.info("Nenhum curriculo analisado ainda.")

# ============================================================
# PÁGINA: BUSCAR VAGAS
# ============================================================
elif page == "Buscar Vagas":
    if not st.session_state.admin_mode and not st.session_state.searched:
        st.markdown("""
        <div style="display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:1rem;margin-bottom:2rem;">
            <div class="feature-card">
                <h3>Busca Inteligente</h3>
                <p>Busca vagas em multiplas fontes: Bing, Indeed, Vagas.com, Gupy, CIEE e mais.</p>
            </div>
            <div class="feature-card">
                <h3>Personalizado</h3>
                <p>Cole seu curriculo e receba vagas ranqueadas por compatibilidade com seu perfil.</p>
            </div>
            <div class="feature-card">
                <h3>Selecao de Area</h3>
                <p>Escolha a area desejada: Backend, Frontend, Dados, Suporte, Infra e mais.</p>
            </div>
            <div class="feature-card">
                <h3>100% Gratuito</h3>
                <p>Sem cadastro, sem pagamento. Basta colar seu curriculo e buscar.</p>
            </div>
        </div>
        """, unsafe_allow_html=True)

    st.title("Buscar Vagas")

    skills = st.session_state.resume_skills
    area = st.session_state.get("selected_area", "Todas as vagas de TI")

    if not skills and not st.session_state.admin_mode:
        st.warning("Nenhum curriculo analisado. Va para 'Meu Curriculo' para melhores resultados.")
        st.info("Buscando com termos genericos de TI...")

    if st.session_state.admin_mode:
        st.markdown("""
        <div class="info-box">
            <strong>Modo Admin Ativo</strong><br>
            Buscando vagas com seu perfil: Python, SQL, Flask, MySQL, Git, HTML/CSS, Windows, Redes, Linux<br>
            Area: """ + area + """ | Local: Sao Paulo
        </div>
        """, unsafe_allow_html=True)

    # Ler vagas do ultimas_vagas.json (gerado pelo vagas_agent.py)
    latest = load_latest_jobs()
    if latest:
        st.info(f"Vagas do dia: {len(latest)} encontradas (atualizadas pelo GitHub Actions)")

    if st.button("Buscar Vagas Agora", type="primary"):
        with st.spinner("Buscando vagas... (pode levar ate 30s)"):
            try:
                jobs = search_jobs(skills, area)
                st.session_state.jobs = jobs
                st.session_state.searched = True

                if len(jobs) == 0:
                    st.warning("Nenhuma vaga encontrada. Tente novamente.")
                else:
                    st.success(f"{len(jobs)} vagas encontradas!")
            except Exception as e:
                st.error(f"Erro na busca: {str(e)}")
                st.session_state.jobs = []
                st.session_state.searched = True

    # Exibir vagas do ultimas_vagas.json se disponivel
    if latest and not st.session_state.searched:
        st.subheader(f"Vagas do dia ({len(latest)})")
        for v in latest[:20]:
            s = v.get("score", 0)
            color_class = "score-high" if s >= 60 else ("score-med" if s >= 40 else "score-low")
            with st.expander(f"[{s}] {v.get('titulo', '')[:70]}"):
                st.markdown(f'<span class="score-badge {color_class}">{s}/100</span>', unsafe_allow_html=True)
                st.markdown(f"**Empresa:** {v.get('empresa', '?')}")
                st.markdown(f"**Cidade:** {v.get('cidade', '?')}")
                st.markdown(f"**Fonte:** {v.get('fonte', '?')}")
                st.markdown(f"**Link:** [{v.get('url', '')}]({v.get('url', '')})")
                mot = v.get("motivos", [])
                if mot:
                    with st.expander("Por que este score?"):
                        for m in mot:
                            st.markdown(f"- {m}")

    if st.session_state.searched and st.session_state.jobs:
        jobs = st.session_state.jobs
        scored = sorted(jobs, key=lambda j: score_job_generic(j, skills), reverse=True)

        st.subheader(f"Resultados ({len(scored)} vagas)")

        # Filtros
        with st.expander("Filtros", expanded=False):
            colf1, colf2, colf3 = st.columns(3)
            with colf1:
                min_score = st.slider("Score mínimo", 0, 100, 0)
            with colf2:
                modalidade = st.selectbox("Modalidade", ["Todas", "Remoto", "Presencial"])
            with colf3:
                termo_filtro = st.text_input("Filtrar por texto", "")
            filtered = [j for j in scored if score_job_generic(j, skills) >= min_score]
            if termo_filtro:
                filtered = [j for j in filtered if termo_filtro.lower() in (j.get("title","")+j.get("description","")).lower()]
            if modalidade != "Todas":
                filtered = [j for j in filtered if modalidade.lower() in (j.get("title","")+j.get("description","")).lower() or (modalidade == "Remoto" and "remoto" in (j.get("title","")+j.get("description","")).lower())]

        st.subheader(f"Resultados filtrados ({len(filtered)} vagas)")

        for job in filtered[:30]:
            s = score_job_generic(job, skills)
            color_class = "score-high" if s >= 70 else ("score-med" if s >= 40 else "score-low")
            with st.expander(f"[{s}] {job['title'][:70]}"):
                st.markdown(f'<span class="score-badge {color_class}">{s}/100</span>', unsafe_allow_html=True)
                st.markdown(f"**Fonte:** {job.get('source', '?')}")
                st.markdown(f"**Descricao:** {job['description'][:200]}")
                st.markdown(f"**Link:** [{job['link']}]({job['link']})")
                job_text = (job.get("title", "") + " " + job.get("description", "")).lower()
                matched = [sk for sk in skills if sk in job_text]
                if matched:
                    st.markdown("**Skills que combinam:** " + ", ".join(matched))

        # Exportar CSV
        if filtered:
            import csv, io
            buf = io.StringIO()
            w = csv.writer(buf)
            w.writerow(["titulo", "score", "fonte", "link", "descricao"])
            for job in filtered:
                w.writerow([job.get("title",""), score_job_generic(job, skills), job.get("source",""), job.get("link",""), job.get("description","")[:200]])
            st.download_button("Exportar CSV", buf.getvalue(), file_name="vagas_filtradas.csv", mime="text/csv")

# ============================================================
# PÁGINAS ADMIN
# ============================================================
elif page == "Candidaturas":
    if not st.session_state.admin_mode:
        st.error("Acesso restrito. Va para 'Acesso Admin' e insira sua chave.")
    else:
        st.title("Minhas Candidaturas")
        try:
            from vagas_agent import load_applications, get_application_stats, APPLICATION_STATUSES, track_application, get_followup_reminders
            apps = load_applications()
            if not apps:
                st.info("Nenhuma candidatura registrada ainda.")
            else:
                import pandas as pd
                df = pd.DataFrame([{
                    "Vaga": a["vaga"][:40],
                    "Empresa": a.get("empresa", "N/A"),
                    "Status": APPLICATION_STATUSES.get(a["status"], {}).get("label", a["status"]),
                    "Data": a.get("data_candidatura", "N/A"),
                    "Score": a.get("score", 0),
                } for a in apps])
                st.dataframe(df, use_container_width=True)

            stats = get_application_stats()
            st.subheader("Estatisticas")
            col1, col2, col3 = st.columns(3)
            col1.metric("Total", stats["total"])
            col2.metric("Taxa de Resposta", f"{stats['taxa_resposta']}%")
            col3.metric("Taxa de Entrevista", f"{stats['taxa_entrevista']}%")

            reminders = get_followup_reminders()
            if reminders:
                st.subheader("Follow-ups Pendentes")
                for app, days in reminders:
                    st.warning(f"{app['vaga']} - {days} dias sem resposta")
        except Exception as e:
            st.error(f"Erro ao carregar candidaturas: {e}")

elif page == "Prep Entrevista":
    if not st.session_state.admin_mode:
        st.error("Acesso restrito. Va para 'Acesso Admin' e insira sua chave.")
    else:
        st.title("Preparacao para Entrevista")
        try:
            from vagas_agent import load_applications, generate_interview_prep
            apps = load_applications()
            if not apps:
                st.info("Registre candidaturas primeiro.")
            else:
                vaga_sel = st.selectbox("Selecione a vaga", [a["vaga"] for a in apps])
                if st.button("Gerar Prep de Entrevista"):
                    with st.spinner("Gerando..."):
                        content = generate_interview_prep(vaga_sel)
                    st.markdown(content)
        except Exception as e:
            st.error(f"Erro: {e}")

elif page == "Curriculo Personalizado":
    if not st.session_state.admin_mode:
        st.error("Acesso restrito. Va para 'Acesso Admin' e insira sua chave.")
    else:
        st.title("Curriculo Personalizado")
        try:
            from vagas_agent import load_applications, generate_tailored_resume
            apps = load_applications()
            if not apps:
                st.info("Registre candidaturas primeiro.")
            else:
                vaga_sel = st.selectbox("Selecione a vaga", [a["vaga"] for a in apps])
                if st.button("Gerar Curriculo Personalizado"):
                    with st.spinner("Gerando..."):
                        content = generate_tailored_resume(vaga_sel)
                    st.markdown(content)
        except Exception as e:
            st.error(f"Erro: {e}")

elif page == "Currículo IA":
    if not st.session_state.admin_mode:
        st.error("Acesso restrito. Va para 'Acesso Admin' e insira sua chave.")
    else:
        st.title("Curriculo IA")
        st.warning("Com IA, o texto do curriculo e enviado ao Google (Gemini).")
        uploaded = st.file_uploader("Upload do curriculo (.md, .txt, .pdf, .docx)", type=["md", "txt", "pdf", "docx"])
        if uploaded:
            import tempfile, os
            tmp = tempfile.NamedTemporaryFile(delete=False, suffix=os.path.splitext(uploaded.name)[1])
            tmp.write(uploaded.read()); tmp.close()
            try:
                from curriculo.leitor import ler_curriculo, salvar_base
                from curriculo.analisador import analisar
                dados = ler_curriculo(tmp.name)
                salvar_base(dados)
                res = analisar(dados)
                st.metric("Nota", f"{res['nota']}/100")
                for c in res["criterios"]:
                    st.markdown(f"- **{c['nome']}**: {c['nota']} pts — {c['motivo']}")
                from curriculo.sugestoes import sugestoes
                st.subheader("Sugestoes")
                for s in sugestoes(dados):
                    st.markdown(f"- [{s['prioridade']}] {s['sugestao']}")
                instr = st.text_input("Pedido de edicao:")
                if st.button("Gerar proposta") and instr:
                    from curriculo.editor import editar, mostrar_diff
                    prop = editar(dados, instr)
                    st.code(prop["diff"])
                    st.session_state["proposta_curriculo"] = prop
                if "proposta_curriculo" in st.session_state and st.button("Aprovar e salvar"):
                    from curriculo.editor import confirmar
                    if confirmar(st.session_state["proposta_curriculo"]):
                        st.success("Salvo!")
                from curriculo.exportador import exportar_docx, exportar_pdf
                if st.button("Baixar DOCX"):
                    p = exportar_docx(dados)
                    st.download_button("Download DOCX", p.read_bytes(), file_name=p.name)
                if st.button("Baixar PDF"):
                    p = exportar_pdf(dados)
                    st.download_button("Download PDF", p.read_bytes(), file_name=p.name)
            except Exception as e:
                st.error(f"Erro: {e}")
    if not st.session_state.admin_mode:
        st.error("Acesso restrito. Va para 'Acesso Admin' e insira sua chave.")
    else:
        st.title("Analytics")
        try:
            from vagas_agent import load_applications, get_application_stats, APPLICATION_STATUSES, load_history
            apps = load_applications()
            history = load_history()

            col1, col2, col3, col4 = st.columns(4)
            col1.metric("Vagas vistas", len(history.get("seen", [])))
            col2.metric("Candidaturas", len(apps))
            stats = get_application_stats()
            col3.metric("Taxa de resposta", f"{stats['taxa_resposta']}%")
            col4.metric("Taxa de entrevista", f"{stats['taxa_entrevista']}%")

            if apps:
                import pandas as pd
                df = pd.DataFrame([{
                    "Data": a.get("data_candidatura", "N/A"),
                    "Vaga": a["vaga"][:30],
                    "Status": APPLICATION_STATUSES.get(a["status"], {}).get("label", a["status"]),
                    "Score": a.get("score", 0),
                } for a in apps])
                st.subheader("Timeline de Candidaturas")
                st.dataframe(df, use_container_width=True)

                st.subheader("Distribuicao de Status")
                status_counts = {}
                for a in apps:
                    st_label = APPLICATION_STATUSES.get(a["status"], {}).get("label", a["status"])
                    status_counts[st_label] = status_counts.get(st_label, 0) + 1
                st.bar_chart(status_counts)

            if st.session_state.jobs:
                jobs = st.session_state.jobs
                skills = st.session_state.resume_skills
                scored = sorted(jobs, key=lambda j: score_job_generic(j, skills), reverse=True)
                st.subheader(f"Distribuicao de Scores ({len(scored)} vagas)")
                score_dist = {}
                for job in scored:
                    s = score_job_generic(job, skills)
                    bucket = "70-100" if s >= 70 else ("40-69" if s >= 40 else "0-39")
                    score_dist[bucket] = score_dist.get(bucket, 0) + 1
                st.bar_chart(score_dist)
        except Exception as e:
            st.error(f"Erro: {e}")

elif page == "Agente IA":
    if not st.session_state.admin_mode:
        st.error("Acesso restrito. Va para 'Acesso Admin' e insira sua chave.")
    else:
        st.title("Agente IA - Assistente de Carreira")
        st.markdown("Converse com o agente de IA para obter ajuda com vagas, candidaturas, entrevistas e carreira.")

        context_parts = []
        try:
            from vagas_agent import load_applications, load_history, get_application_stats, get_followup_reminders
            apps = load_applications()
            history = load_history()
            reminders = get_followup_reminders()
            stats = get_application_stats()

            context_parts.append(f"CANDIDATURAS: {len(apps)} total, {stats['taxa_resposta']}% taxa de resposta")
            if apps:
                for app in apps[:5]:
                    context_parts.append(f"  - {app['vaga']} ({app.get('empresa','N/A')}) - Status: {app['status']}")
            if reminders:
                context_parts.append(f"FOLLOW-UPS PENDENTES: {len(reminders)}")
                for app, days in reminders:
                    context_parts.append(f"  - {app['vaga']} ({days} dias sem resposta)")
            context_parts.append(f"VAGAS VISTAS: {len(history.get('seen', []))}")
        except Exception:
            pass

        if st.session_state.jobs:
            jobs = st.session_state.jobs
            context_parts.append(f"VAGAS ENCONTRADAS NA ULTIMA BUSCA: {len(jobs)}")
            top = sorted(jobs, key=lambda j: score_job_generic(j, st.session_state.resume_skills), reverse=True)[:5]
            for job in top:
                context_parts.append(f"  - {job['title'][:50]} (score: {score_job_generic(job, st.session_state.resume_skills)})")

        if st.session_state.resume_skills:
            context_parts.append(f"SKILLS DO CURRICULO: {', '.join(st.session_state.resume_skills)}")

        context = "\n".join(context_parts)

        st.subheader("Acoes rapidas")
        col1, col2, col3, col4 = st.columns(4)
        with col1:
            if st.button("Buscar vagas"):
                st.session_state.chat_history.append({"role": "user", "content": "Busque vagas de TI em Sao Paulo para mim"})
                st.rerun()
        with col2:
            if st.button("Ver candidaturas"):
                st.session_state.chat_history.append({"role": "user", "content": "Liste minhas candidaturas e estatisticas"})
                st.rerun()
        with col3:
            if st.button("Follow-ups"):
                st.session_state.chat_history.append({"role": "user", "content": "Quais candidaturas precisam de follow-up?"})
                st.rerun()
        with col4:
            if st.button("Limpar chat"):
                st.session_state.chat_history = []
                st.rerun()

        st.subheader("Chat")
        chat_container = st.container()
        with chat_container:
            for msg in st.session_state.chat_history:
                if msg["role"] == "user":
                    st.markdown(f"**Voce:** {msg['content']}")
                else:
                    st.markdown(f"**Agente:** {msg['content']}")
                st.markdown("---")

        user_input = st.text_input("Digite sua pergunta:", key="chat_input", placeholder="Ex: Quais vagas sao mais compativeis com meu perfil?")
        if st.button("Enviar") and user_input.strip():
            st.session_state.chat_history.append({"role": "user", "content": user_input})
            with st.spinner("Pensando..."):
                response = call_gemini(user_input, context)
            st.session_state.chat_history.append({"role": "assistant", "content": response})
            st.rerun()

        available, wait = gemini_available()
        if not available:
            st.warning(f"Limite de requisicoes atingido. Aguarde {wait}s.")
        else:
            st.caption(f"Gemini gratuito - {14 - st.session_state.gemini_call_count} requisicoes restantes neste minuto")

# ============================================================
# PÁGINA: CHAT (para todos)
# ============================================================
elif page == "Chat":
    st.title("Chat - bbzinho")
    st.markdown("Ola! Eu sou o bbzinho, seu assistente de vagas. Tire suas duvidas!")

    if "public_chat" not in st.session_state:
        st.session_state.public_chat = []

    def chatbot_response(msg):
        msg_lower = msg.lower().strip()
        # Segredo do bbzinho
        # Se a pessoa respondeu com um nome (nao e comando conhecido)
        known_commands = ["ajuda", "help", "comandos", "buscar", "vagas", "procurar", "area", "areas",
                          "dicas", "dica", "candidatura", "curriculo", "resume", "cv",
                          "entrevista", "interview", "sobre", "o que e", "funciona",
                          "obrigado", "valeu", "thanks"]
        is_command = any(w in msg_lower for w in known_commands) or msg_lower.startswith("/")
        if not is_command and len(msg_lower) > 0 and len(msg_lower) < 50:
            name = msg.strip().title()
            return (f"Oi {name}! 👋\n\n"
                    f"Sou o bbzinho, seu assistente de vagas! 😊\n"
                    f"Posso te ajudar com:\n"
                    f"- Buscar vagas de TI em Sao Paulo\n"
                    f"- Dicas de candidatura e entrevista\n"
                    f"- Preparar curriculo\n\n"
                    f"Use /ajuda para ver todos os comandos!")
        if any(w in msg_lower for w in ["oi", "ola", "hey", "hi", "bom dia", "boa tarde", "boa noite"]):
            return "Ola! Eu sou o bbzinho, seu assistente de vagas! Como posso ajudar? Use /ajuda para ver os comandos."
        if any(w in msg_lower for w in ["ajuda", "help", "comandos"]):
            return ("Comandos disponiveis:\n"
                    "- /buscar - Buscar vagas de TI\n"
                    "- /area - Ver areas disponiveis\n"
                    "- /dicas - Dicas para candidatura\n"
                    "- /curriculo - Como preparar curriculo\n"
                    "- /entrevista - Dicas de entrevista\n"
                    "- /sobre - Sobre o buscador")
        if any(w in msg_lower for w in ["buscar", "vagas", "procurar"]):
            return "Va para a aba 'Buscar Vagas' e clique em 'Buscar Vagas Agora'. Para melhores resultados, analise seu curriculo primeiro em 'Meu Curriculo'."
        if any(w in msg_lower for w in ["area", "areas"]):
            return ("Areas disponiveis:\n"
                    "- Todas as vagas de TI\n"
                    "- Jovem Aprendiz TI\n"
                    "- Estagio Suporte Tecnico\n"
                    "- Estagio Desenvolvimento (Backend/Frontend/Full Stack)\n"
                    "- Estagio Dados / BI\n"
                    "- Estagio Infraestrutura / Redes\n"
                    "- Estagio Help Desk\n"
                    "- Estagio Analista de Sistemas\n"
                    "- Trainee TI\n\n"
                    "Selecione a area na aba 'Meu Curriculo'.")
        if any(w in msg_lower for w in ["dicas", "dica", "candidatura"]):
            return ("Dicas para candidatura:\n"
                    "1. Mantenha seu curriculo atualizado\n"
                    "2. Destaque projetos no GitHub\n"
                    "3. Personalize o curriculo para cada vaga\n"
                    "4. Candidate-se cedo (primeiras 24h)\n"
                    "5. Acompanhe o status das candidaturas\n"
                    "6. Faca follow-up apos 7 dias")
        if any(w in msg_lower for w in ["curriculo", "resume", "cv"]):
            return ("Para preparar um bom curriculo:\n"
                    "1. Cole seu curriculo na aba 'Meu Curriculo'\n"
                    "2. O sistema analisa suas skills automaticamente\n"
                    "3. As vagas sao ranqueadas por compatibilidade\n"
                    "4. Destaque projetos praticos (GitHub)\n"
                    "5. Mencione conquistas e certificacoes")
        if any(w in msg_lower for w in ["entrevista", "interview"]):
            return ("Dicas para entrevista:\n"
                    "1. Pesquise sobre a empresa\n"
                    "2. Prepare exemplos (tecnica STAR)\n"
                    "3. Tenha perguntas para o entrevistador\n"
                    "4. Chegue 10 min antes\n"
                    "5. Vista-se adequadamente\n"
                    "6. Teste camera/microfone se online")
        if any(w in msg_lower for w in ["sobre", "o que e", "funciona"]):
            return ("O Buscador de Vagas TI encontra vagas de Jovem Aprendiz e Estagio em TI em Sao Paulo.\n"
                    "Funcionalidades:\n"
                    "- Busca em multiplas fontes (Bing, Indeed, Vagas.com, etc.)\n"
                    "- Ranqueamento por compatibilidade com seu curriculo\n"
                    "- Selecao de area/vaga desejada\n"
                    "- Upload e analise de curriculo\n"
                    "- Totalmente gratuito!")
        if any(w in msg_lower for w in ["obrigado", "valeu", "thanks"]):
            return "De nada! Boa sorte na busca por vagas! Se precisar de mais ajuda, use /ajuda."
        return "Nao entendi. Use /ajuda para ver os comandos disponiveis. - bbzinho"

    chat_container = st.container()
    with chat_container:
        for msg in st.session_state.public_chat:
            if msg["role"] == "user":
                st.markdown(f"**Voce:** {msg['content']}")
            else:
                st.markdown(f"**bbzinho:** {msg['content']}")
            st.markdown("---")

    col1, col2 = st.columns([4, 1])
    with col1:
        user_input = st.text_input("Digite sua mensagem:", key="public_chat_input", placeholder="Ex: /ajuda")
    with col2:
        send = st.button("Enviar")

    if send and user_input.strip():
        if len(st.session_state.public_chat) >= 40:  # 20 user + 20 bot
            st.warning("Limite de 20 mensagens por sessao atingido. Recarregue a pagina para continuar.")
        else:
            st.session_state.public_chat.append({"role": "user", "content": user_input})
            if GEMINI_API_KEY:
                context = "Candidato: Lucas Barbosa Pedro, ADS UNIFECAF, Python/SQL/Flask/MySQL, busca estagio/JA em TI em SP."
                response = call_gemini(user_input, context)
                if response.startswith("Erro") or response.startswith("Chave") or response.startswith("Limite"):
                    response = chatbot_response(user_input)
            else:
                response = chatbot_response(user_input)
            st.session_state.public_chat.append({"role": "assistant", "content": response})
            st.rerun()

    if st.button("Limpar chat"):
        st.session_state.public_chat = []
        st.rerun()

# ============================================================
# RODAPÉ
# ============================================================
st.markdown("---")
st.markdown(
    "<div style='text-align: center; color: #999; font-size: 0.8rem;'>"
    "Buscador de Vagas em TI - Sao Paulo"
    "</div>",
    unsafe_allow_html=True,
)
