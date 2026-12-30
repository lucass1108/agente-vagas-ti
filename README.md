# 🤖 Agente de Vagas TI — Lucas Barbosa Pedro

![Python](https://img.shields.io/badge/Python-3.10+-blue?logo=python) ![Streamlit](https://img.shields.io/badge/Streamlit-App-FF4B4B?logo=streamlit) ![GitHub Actions](https://img.shields.io/badge/GitHub_Actions-Automated-2088FF?logo=githubactions) ![Tests](https://img.shields.io/badge/Tests-pytest-green?logo=pytest)

Agente automatizado que busca vagas de **Jovem Aprendiz** e **Estágio em TI** compatíveis com o currículo de Lucas, ranqueia por compatibilidade e gera relatório no Obsidian + e-mail.

**Demo:** [App no Streamlit](https://agente-vagas-ti-cylvmizosdkjxcsp8pskwh.streamlit.app)

![Site](docs/site.png)
![E-mail](docs/email.png)

---

## Problema → Solução → Resultado

**Problema:** Buscar vagas de estágio/Jovem Aprendiz em TI manualmente consome horas por dia, e a maioria das vagas não combina com o perfil do candidato.

**Solução:** Um agente em Python que coleta vagas de múltiplas fontes (Gupy, Adzuna, Bing), valida e ranqueia cada uma por compatibilidade com o currículo (stack, nível, localização, recência), gerando um relatório em Markdown (Obsidian) e e-mail HTML.

**Resultado:** ~138 vagas encontradas por execução, ~71 aprovadas (score ≥ 30), com as 10 melhores enviadas por e-mail e dashboard no Obsidian — tudo automatizado via GitHub Actions (seg–sex, 8h BRT).

---

## Funcionalidades

- 🔍 **Múltiplas fontes:** Gupy API, Adzuna API, Bing (scraping com decodificação de redirect)
- 📊 **Score 0–100** por compatibilidade (nível, área TI, stack, localização, recência)
- 📧 **E-mail HTML diário** (Top 10 vagas, scores, links diretos, stats, fontes)
- 📱 **Bot Telegram** com comandos: `/buscar`, `/candidaturas`, `/stats`, `/entrevista`, `/curriculo`, `/status`, `/followup`, `/salario`
- 🌐 **Site Streamlit** (modo público: busca com currículo próprio, upload/análise, chat "bbzinho"; modo admin: candidaturas, prep de entrevista, currículo personalizado, analytics, Agente IA com Gemini)
- 🤖 **GitHub Actions** — execução agendada seg–sex às 8h (BRT), sem precisar do PC ligado
- 📋 **Gestão de candidaturas** (6 status, follow-up 7+ dias, stats de taxa de resposta/entrevista)
- 📝 **Relatório Markdown (Obsidian)** com frontmatter YAML e dashboard (Obsidian Base)
- 🎯 **Prep de entrevista** e **currículo personalizado** por vaga

---

## Arquitetura

```mermaid
flowchart LR
    A[GitHub Actions<br/>seg-sex 8h BRT] --> B[vagas_agent.py]
    B --> C[Fontes: Gupy / Adzuna / Bing]
    C --> D[Validação<br/>título, URL, score, TI, prazo]
    D --> E[Score 0-100<br/>nível, área, stack, local, recência]
    E --> F[E-mail HTML]
    E --> G[Telegram]
    E --> H[Nota Obsidian + Dashboard]
    E --> I[ultimas_vagas.json]
    I --> J[Streamlit App]
```

---

## Como o score funciona (v6.3 — Estado de SP + Estágio)

Filtros obrigatórios (antes de aprovar):
- **Estado de São Paulo:** capital, região metropolitana e interior de SP (UF `SP` ou `São Paulo` após separador, ou município de SP). Vagas de outros estados são descartadas (`PERMITIR_REMOTO_FORA_SP = False` por padrão).
- **TI real:** exige sinal forte de TI no título (TI, software, sistemas, Python, SQL, dados, suporte, etc.) e bloqueia falsos positivos (engenharia civil/mecânica, obras, marketing/redes sociais, aeronaves, alimentos, química, "desenvolvimento de produto", etc.).

Cada vaga recebe pontuação de 0 a 100:

| Critério | Peso | Descrição |
|---|---|---|
| Estágio | +30 | prioridade máxima |
| Jovem Aprendiz | +28 | segunda prioridade |
| Trainee / Júnior / Auxiliar | +18 | complemento |
| Área TI | +22 | validada por `eh_ti()` |
| Stack do Lucas | +até 25 | Python, SQL, MySQL, Flask, HTML, CSS, Git, Linux, Windows, Excel, dados |
| Localização em SP | +15 (ou +12 se remoto em SP) | informa cidade e modalidade (híbrido/presencial) |
| Recente | +10 | publicada há ≤ 7 dias |
| Nível acima | −50 | sênior, pleno, especialista, líder, gerente etc. |

A ordenação coloca **Estágio → Jovem Aprendiz → Júnior/Trainee** e, dentro de cada grupo, maior score. Vagas com score < 35, fora de SP ou não-TI são descartadas.

## IA de vagas (`ia_vagas.py`)

- `analisar_com_ia(vagas, usar_gemini=True)` seleciona até 10 vagas reais e explica **por que combinam** com o Lucas e **o que confirmar**.
- **Com `GEMINI_API_KEY`:** envia ao Gemini só uma lista JSON compacta das candidatas (aviso: com IA, o texto é enviado ao Google). Valida os `id` retornados — qualquer vaga inventada/alucinada é descartada. Timeout de 20s, 2 tentativas e log em `agente.log`.
- **Sem chave ou em caso de erro/timeout:** faz *fallback* automático para análise por regras (`fonte = "regras"`), rotulada de forma transparente (nunca finge ser Gemini). Sem chave, **nada** é enviado à rede externa.
- CLI: `python vagas_agent.py --email --ia` ou `--dry-run --ia`.
- No Streamlit (`Buscar Vagas`), os resultados já vêm filtrados para **SP + TI + perfil**, e há a seção **"Seleção para o seu perfil (Estágio/JA em SP)"** e o botão **"Analisar top vagas com IA (Gemini)"**.
- O GitHub Actions (`vagas.yml`) roda seg–sex às 8h (BRT) com `EMAIL_PASSWORD`, `ADZUNA_*` e (se cadastrado) `GEMINI_API_KEY` vindos dos Secrets, envia o e-mail para `lucasbarbosapedro1108@gmail.com` e atualiza `ultimas_vagas.json` para o Streamlit.

---

## Stack e tecnologias

- **Python 3.10+**
- **requests** — requisições HTTP (Gupy, Adzuna, Bing)
- **BeautifulSoup4** — parsing HTML
- **Streamlit** — app web (Streamlit Cloud)
- **smtplib** — envio de e-mail (Gmail SMTP SSL)
- **Telegram Bot API** — notificações push
- **GitHub Actions** — automação (cron seg–sex 8h BRT)
- **Obsidian** — notas Markdown + Base (dashboard)

---

## Como rodar localmente

```powershell
# 1. Clonar o repositório
git clone https://github.com/lucass1108/agente-vagas-ti.git
cd agente-vagas-ti

# 2. Instalar dependências
pip install -r requirements.txt

# 3. Configurar (edite a seção CONFIG no vagas_agent.py ou use variáveis de ambiente)
#    EMAIL_PASSWORD, ADZUNA_APP_ID, ADZUNA_APP_KEY, etc.

# 4. Rodar
python vagas_agent.py --dry-run          # busca + preview.html
python vagas_agent.py --email            # busca + e-mail
python vagas_agent.py --telegram         # busca + Telegram
python vagas_agent.py --schedule         # modo agendado
python vagas_agent.py --listar           # listar candidaturas
python vagas_agent.py --stats            # estatísticas
python vagas_agent.py --entrevista "Vaga"  # prep de entrevista
python vagas_agent.py --curriculo "Vaga"   # currículo personalizado
python vagas_agent.py --dashboard        # dashboard Obsidian
python vagas_agent.py --analytics        # analytics
```

---

## Variáveis de ambiente / GitHub Secrets

| Variável | Descrição |
|---|---|
| `EMAIL_PASSWORD` | Senha de app do Gmail |
| `ADZUNA_APP_ID` | ID do Adzuna |
| `ADZUNA_APP_KEY` | Key do Adzuna |
| `TELEGRAM_BOT_TOKEN` | Token do bot Telegram |
| `TELEGRAM_CHAT_ID` | ID do chat Telegram |
| `VAULT_PATH` | Caminho do vault Obsidian (auto-detectado) |
| `ADMIN_KEY` | Chave de acesso admin (Streamlit) |
| `GEMINI_API_KEY` | Chave do Gemini (Streamlit) |

---

## Estrutura de pastas

```
agente-vagas-ti/
├── vagas_agent.py          # Orquestrador principal (v6.2)
├── streamlit_app.py        # App web (Streamlit Cloud)
├── telegram_bot.py         # Bot Telegram
├── score.py                # Cálculo de score (modularizado)
├── validacao.py            # Validação de vagas (modularizado)
├── db.py                   # SQLite: histórico e deduplicação
├── fontes/
│   ├── gupy.py             # Fonte Gupy
│   ├── adzuna.py           # Fonte Adzuna
│   └── bing.py             # Fonte Bing
├── notificacoes/
│   ├── email.py            # E-mail HTML
│   └── telegram.py         # Notificações Telegram
├── requirements.txt        # Dependências
├── README.md               # Este arquivo
├── .github/
│   └── workflows/
│       ├── vagas.yml       # GitHub Actions (automação)
│       └── tests.yml       # CI (pytest)
├── docs/                   # Prints/GIFs para o README
├── tests/                  # Testes pytest
└── .env.example            # Variáveis de ambiente (template)
```

---

## Roadmap

- [x] Testes básicos (pytest) para score e validação de vagas, rodando no GitHub Actions
- [x] Logging com arquivo (agente.log), retry 3x por fonte, tolerância a falhas
- [x] Score explicável (motivos no e-mail, Telegram e Streamlit)
- [x] Streamlit: vagas de exemplo, filtros, exportar CSV, aviso de privacidade
- [ ] Histórico em SQLite (deduplicação persistente)
- [ ] Modularizar vagas_agent.py (fontes/, score.py, notificacoes/, db.py)
- [ ] Filtros no site Streamlit (área, modalidade, data) e exportar resultados
- [ ] Explicar por que cada vaga recebeu aquele score
- [ ] Mostrar vagas de exemplo sem exigir currículo
- [ ] Segredos só em GitHub Secrets/variáveis de ambiente + `.env.example`

---

## Extras

- **Obsidian:** relatório Markdown com frontmatter YAML (`Vagas TI - Lucas.md`) e dashboard (Obsidian Base) gerado via `--dashboard`.
- **Toast Windows:** não identificado no código atual (menção apenas em documentação antiga).

---

## Autor

**Lucas Barbosa Pedro**
- GitHub: [@lucass1108](https://github.com/lucass1108)
- LinkedIn: [lucasbarbosapedro](https://linkedin.com/in/lucasbarbosapedro)
- Email: lucasbarbosapedro1108@gmail.com

---

> Projeto desenvolvido como parte dos estudos em Análise e Desenvolvimento de Sistemas (ADS) — UNIFECAF.

---

### O que não consegui confirmar no código

- `telegram_bot.py` e `.github/workflows/vagas.yml` não estão no vault local; as informações sobre comandos do bot e o workflow foram retiradas do `README.md` existente e da nota de projeto.
- O conteúdo exato do `streamlit_app.py` foi lido (completo); as funcionalidades do modo público/admin foram confirmadas.
- `requirements.txt` contém `requests`, `beautifulsoup4`, `streamlit`, `pandas` — suficiente para o código importado (resto é stdlib).
- Não existem testes no repositório; `.env.example` foi criado.

---

## Licença

MIT License — veja [LICENSE](LICENSE) para detalhes.

## Mini-agente de Curriculo (agente_curriculo_ia.py)

Comandos: `--analisar`, `--editar`, `--sugestoes`, `--adaptar`, `--exportar`, `--versoes`, `--desfazer`, `--chat`, `--perguntas`, `--arquivo <path>`
Modulo `curriculo/`: leitor, analisador, editor, sugestoes, adaptador, versoes, exportador (PDF 1 página com texto selecionável e DOCX, PT e EN).
