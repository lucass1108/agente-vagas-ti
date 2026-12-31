# 🤖 Agente de Vagas TI — Lucas Barbosa Pedro

![Python](https://img.shields.io/badge/Python-3.10+-blue?logo=python) ![Streamlit](https://img.shields.io/badge/Streamlit-App-FF4B4B?logo=streamlit) ![GitHub Actions](https://img.shields.io/badge/GitHub_Actions-Automated-2088FF?logo=githubactions) ![Tests](https://img.shields.io/badge/Tests-pytest-green?logo=pytest)

Agente automatizado que busca vagas de **Jovem Aprendiz** e **Estágio em TI** compatíveis com o currículo de Lucas, ranqueia por compatibilidade e proximidade de Taboão da Serra, e gera relatório no Obsidian + e-mail, com **Radar de Candidaturas** integrado.

**Demo:** [App no Streamlit](https://agente-vagas-ti-cylvmizosdkjxcsp8pskwh.streamlit.app)

![Site](docs/site.png)
![E-mail](docs/email.png)

---

## Problema → Solução → Resultado

**Problema:** Buscar vagas de estágio/Jovem Aprendiz em TI manualmente consome horas por dia, a maioria das vagas não combina com o perfil do candidato e acompanhar retornos/prazos de dezenas de candidaturas soltas é fácil de perder.

**Solução:** Um agente em Python que coleta vagas de múltiplas fontes (Gupy, Adzuna, Bing), valida e ranqueia cada uma por compatibilidade com o currículo e localização (stack, nível, distância de Taboão da Serra, recência), gera relatório em Markdown (Obsidian) e e-mail HTML, e mantém um funil único de candidaturas com alertas de prazo/teste/entrevista.

**Resultado:** Vagas aprovadas com **score ≥ 35** (Estágio/Jovem Aprendiz em SP priorizados), e-mail com **até 12 vagas novas desde o último envio confirmado + até 6 recorrentes ainda abertas** — automatizado via GitHub Actions (**seg–sex, 8h BRT**, cron `0 11 * * 1-5`). Nas execuções **locais** o e-mail também inclui o resumo do Radar de candidaturas; no **GitHub Actions** o bloco do funil pessoal é omitido (o runner público não tem acesso ao banco privado do funil).

---

## Funcionalidades

- 🔍 **Múltiplas fontes:** Gupy API, Adzuna API, Bing (scraping com decodificação de redirect)
- 📊 **Score 0–100** por compatibilidade (nível, área TI, stack, distância de Taboão da Serra, modalidade, recência)
- 📧 **E-mail HTML seg–sex** (até 12 novas + até 6 recorrentes ainda abertas, scores, links diretos, stats; resumo do Radar embutido apenas em execuções locais — nunca no e-mail do GitHub Actions)
- 📡 **Radar de Candidaturas** (`radar_candidaturas.py`): funil com 8 status, etapa/prazo/entrevista/retorno/histórico, importação JSON idempotente, leitura IMAP opcional **somente leitura** (`readonly=True` + `BODY.PEEK`, cache de UIDs), alertas por faixa de urgência sem duplicidade e nota `Radar - Candidaturas.md`
- 📱 **Bot Telegram** com comandos: `/buscar`, `/candidaturas`, `/stats`, `/entrevista`, `/curriculo`, `/status`, `/followup`, `/salario`
- 🌐 **Site Streamlit** (modo público: busca com currículo próprio, upload/análise, chat "bbzinho"; modo admin: Candidaturas com o Radar completo, Extrator de Vagas, prep de entrevista, currículo personalizado, analytics, Agente IA com Gemini)
- 🤖 **GitHub Actions** — execução agendada **seg–sex às 8h (BRT)** (`0 11 * * 1-5`), sem precisar do PC ligado
- 📋 **Gestão de candidaturas** (8 status: não candidatado, candidatado, em análise, teste/avaliação, entrevista, proposta/oferta, não selecionado, aprovado; identificação por **ID ou URL canônica**, follow-up 7+ dias, stats de taxa de resposta/entrevista)
- 📝 **Relatório Markdown (Obsidian)** com frontmatter YAML e dashboard (Obsidian Base)
- 🎯 **Prep de entrevista**, **currículo personalizado** por vaga e **Extrator de Vagas** de texto colado (com Gate de confirmação)

---

## Arquitetura

```mermaid
flowchart LR
    A[GitHub Actions<br/>seg-sex 8h BRT] --> B[vagas_agent.py]
    B --> C[Fontes: Gupy / Adzuna / Bing]
    C --> D[Validação<br/>título, URL, score, TI, prazo]
    D --> E[Score 0-100<br/>nível, área, stack, localizacao_taboao, recência]
    E --> F[E-mail HTML<br/>só vagas no Actions; +Radar local]
    E --> G[Telegram]
    E --> H[Nota Obsidian local + Dashboard]
    E --> I[ultimas_vagas.json<br/>versionado no repo público]
    I --> J[Streamlit App]
    R[radar_candidaturas.py<br/>funil, JSON import, IMAP read-only, alertas] --> S[funil_store.py<br/>adaptador único SQLite]
    S --> DB[(dados/funil_candidaturas.db<br/>privado, gitignored)]
    R -.->|apenas execução local| F
    R --> K[Radar - Candidaturas.md<br/>nota local privada]
    R --> L[ui_radar.py<br/>página admin Candidaturas]
    L --> S
    L --> J
```

### Separação entre código público e dados privados

- **Público (este repositório):** código-fonte, testes automatizados, documentação de arquitetura e exemplos com **dados fictícios** (ex.: `ACME`, `Empresa Exemplo`). Também é **público e versionado** o arquivo **`ultimas_vagas.json`**: o workflow `.github/workflows/vagas.yml` o atualiza e commita a cada execução (seg–sex) para alimentar o dashboard Streamlit. Ele contém **somente anúncios públicos de vagas coletadas** (título, empresa, link, cidade, score, modalidade etc.) — **nunca** candidaturas, status pessoal ou dados do funil.
- **Privado (nunca commitado aqui — protegido por `.gitignore`):** banco do funil `dados/funil_candidaturas.db` (SQLite real de candidaturas), `candidaturas.json` (JSON legado — importado uma única vez para o SQLite e movido para backup, ou gerado só por exportação manual explícita), `vagas.db` (dedup de vagas coletadas localmente), `.env`, `historico_vagas.json`, `dados/` (inclui `dados/backups/` e `dados/radar_estado.json`), notas pessoais do Obsidian (`AGENTE_STATUS.md`, `Radar - Candidaturas.md`, `MUSE_PARA_AGENTE_LOCAL.md` etc.), logs e arquivos da ponte privada de sincronização.
- **Funil sem dados divididos:** o funil local é gravado e lido **exclusivamente no SQLite privado** `dados/funil_candidaturas.db` através do adaptador único `funil_store.py`. Não há dual-write em `candidaturas.json`. A nota `Radar - Candidaturas.md` é gerada localmente e pode ser replicada apenas para uma ponte privada.
- **O e-mail do GitHub Actions não enxerga o funil real:** o checkout do Actions contém apenas arquivos versionados do repo público, e o cache `vagas.yml` guarda somente `vagas.db` (tabela `vagas` de anúncios coletados, em `db.py`), que não tem relação com o banco do funil. Além disso, quando `GITHUB_ACTIONS` está ativo (`EM_ACTIONS=True`), `vagas_agent.executar` **nem chama** o ciclo do radar nem embute bloco de funil no e-mail — envia apenas vagas públicas coletadas. O funil pessoal roda no PC local (tarefa agendada local) e na UI admin local/configurada.

---

## Como o score funciona (v6.3 — Estado de SP + Estágio + Proximidade de Taboão)

Filtros obrigatórios (antes de aprovar):
- **Estado de São Paulo:** capital, região metropolitana e interior de SP (UF `SP` ou `São Paulo` após separador, ou município de SP). Vagas de outros estados são descartadas ou recebem `-25` `"fora da região"` (`PERMITIR_REMOTO_FORA_SP = False` por padrão).
- **TI real:** exige sinal forte de TI no título (TI, software, sistemas, Python, SQL, dados, suporte, etc.) e bloqueia falsos positivos (engenharia civil/mecânica, obras, marketing/redes sociais, aeronaves, alimentos, química, "desenvolvimento de produto", etc.).

Cada vaga recebe pontuação de 0 a 100:

| Critério | Peso | Descrição |
|---|---|---|
| Estágio | +30 | prioridade máxima |
| Jovem Aprendiz | +28 | segunda prioridade |
| Trainee / Júnior / Auxiliar | +18 | complemento |
| Área TI | +22 | validada por `eh_ti()` |
| Stack do Lucas | +até 25 | Python, SQL, MySQL, Flask, HTML, CSS, Git, Linux, Windows, Excel, dados |
| Proximidade de Taboão / modalidade (`localizacao_taboao.py`) | ver abaixo | combina município/zona e frequência presencial |
| Recente | +10 | publicada há ≤ 7 dias |
| Nível acima | −50 | sênior, pleno, especialista, líder, gerente etc. |
| Fora da região (SP) | −25 | motivo `"fora da região"` quando `sp_ok` é falso |

### Ajuste de localização (`localizacao_taboao.py`)

O módulo `localizacao_taboao.avaliar_local(vaga)` (stdlib puro, sem I/O e sem importar `vagas_agent`) calcula `ajuste`, `motivo`, `zona`, `faixa_distancia` (`perto`, `media`, `longe`, `remoto`, `indefinida`) e `presencial_dias_semana`:

| Local / modalidade | Ajuste típico |
|---|---|
| Taboão da Serra | **+20** presencial/híbrido · **+16** modalidade não informada |
| Vizinhos imediatos (Embu das Artes, Itapecerica da Serra, Cotia, Campo Limpo, Capão Redondo, Morumbi, etc.) | **+11 a +14** |
| Remoto (quando elegível em SP) | **+13** |
| São Paulo capital | **+12** híbrido · **+4 a +7** presencial · **+9** não informado |
| Grande SP distância média (Osasco, Barueri, Guarulhos, Santo André, etc.) | híbrido/remoto **+6 a +12** · presencial diário **−4 a −10** · modalidade não informada neutra/leve (0 a +6) |
| Interior/litoral longe de SP (Campinas, Sorocaba, Santos, Ribeirão Preto, etc.) | **presencial diário −15 a −22** (penaliza deslocamento pesado) · híbrido **+1 a +5** · modalidade não informada **+2 a +5** (nunca penaliza pesado sem saber a modalidade) |

A ordenação coloca **Estágio → Jovem Aprendiz → Júnior/Trainee** e, dentro de cada grupo, maior score. Vagas com **score < 35**, fora de SP ou não-TI são descartadas na coleta.

## IA de vagas (`ia_vagas.py`)

- `analisar_com_ia(vagas, usar_gemini=True)` seleciona até 10 vagas reais e explica **por que combinam** com o Lucas e **o que confirmar**.
- **Com `GEMINI_API_KEY`:** envia ao Gemini só uma lista JSON compacta das candidatas (aviso: com IA, o texto é enviado ao Google). Valida os `id` retornados — qualquer vaga inventada/alucinada é descartada. Timeout de 20s, 2 tentativas e log em `agente.log`.
- **Sem chave ou em caso de erro/timeout:** faz *fallback* automático para análise por regras (`fonte = "regras"`), rotulada de forma transparente (nunca finge ser Gemini). Sem chave, **nada** é enviado à rede externa.
- CLI: `python vagas_agent.py --email --ia` ou `--dry-run --ia`.
- No Streamlit (`Buscar Vagas`), os resultados já vêm filtrados para **SP + TI + perfil**, e há a seção **"Seleção para o seu perfil (Estágio/JA em SP)"** e o botão **"Analisar top vagas com IA (Gemini)"**.
- O GitHub Actions (`.github/workflows/vagas.yml`, cron `'0 11 * * 1-5'` = **seg–sex às 8h BRT**) roda com `EMAIL_PASSWORD`, `ADZUNA_*` e (se cadastrado) `GEMINI_API_KEY` vindos dos Secrets, envia o e-mail **somente com vagas coletadas (sem funil pessoal)** e atualiza o `ultimas_vagas.json` versionado para o Streamlit.

---

## Radar de Candidaturas e funil

### Identidade da candidatura (sem fundir títulos iguais)

`vagas_agent.track_application(...)` identifica uma candidatura por:
1. **`app_id` (`id`)** exato, quando informado;
2. **URL canônica** (`db.url_canonica`, ignorando `utm_*`, fragmento e barra final), quando `link` é informado;
3. **Somente quando não há `link` nem `app_id`** (entrada manual antiga/Telegram): título + empresa normalizados exatos, com fallback legado de substring apenas entre registros **sem** link.

Ou seja: **duas vagas com o mesmo título e links diferentes são duas candidaturas distintas**, e reenviar a mesma URL com UTM diferente atualiza o mesmo registro.

### Campos registrados por vaga (para métricas semanais)

- `id`, `vaga`, `empresa`, `link` (canônico), `plataforma` (`Gupy`, `Claro`, `Eureca`, `Outro`), `origem`
- `data_candidatura`, `data_atualizacao`
- `status` (8 valores: `nao_candidatado`, `candidatado`, `em_analise`, `teste`, `entrevista`, `proposta`, `rejeitado`, `aprovado`) e `etapa` (`inscricao`, `triagem`, `teste`, `entrevista`, `dinamica`, `proposta`, `admissional`, `contratado`, `reprovado`, `desistencia`)
- `prazo`, `data_entrevista`, `ultimo_retorno`, `proximo_passo`
- `score`, `local`, `distancia` (`perto` / `media` / `longe` / `remoto` / `indefinida`)
- `notas` e `historico` (até 20 eventos mais recentes com data, tipo e resumo — atualizações de e-mail/JSON nunca regridem status mais avançado ou terminal por acidente). O histórico **completo** fica gravado sem limite na tabela `candidatura_eventos`.

### Persistência única em SQLite (`funil_store.py`)

- **Adaptador único:** `vagas_agent` (`load_applications`, `save_applications`, `track_application`), `radar_candidaturas` (`carregar_apps`, `salvar_apps`, `executar_ciclo`, `atualizar_candidatura_manual`), Extrator e UI admin passam todos pelo módulo `funil_store.py`. Nenhum consumidor grava ou lê `candidaturas.json` diretamente.
- **Banco privado separado:** `dados/funil_candidaturas.db` (override por `FUNIL_DB_PATH` ou parâmetro `db_path`). Fica propositalmente **separado** do `vagas.db` de anúncios coletados (`db.py`), pois `vagas.db` é cacheado no GitHub Actions — assim dados pessoais do funil jamais entram no cache do Actions. O caminho `dados/` está no `.gitignore`.
- **Tabelas:**
  - `candidaturas`: colunas indexadas para consulta (`id` PK, `chave`, `ordem`, `empresa`, `vaga`, `link`, `status`, `etapa`, `prazo`, `data_entrevista`, `data_candidatura`, `data_atualizacao`, `score`, `local`, `distancia`) + `payload_json` com todos os demais campos (inclusive extras como `modalidade`, `bolsa`, `inscricao_confirmada`, sem perda).
  - `candidatura_eventos`: log **append-only** de eventos (`candidatura_id` FK `ON DELETE CASCADE`, `data`, `tipo`, `texto`, `evento_json`), sincronizado por sobreposição ordenada — idempotente ao regravar e sem fundir eventos repetidos gerados no mesmo segundo.
  - `funil_meta`: controle interno (marcação de migração única do JSON e chaves extras de topo do JSON legado).
- **Importação única do `candidaturas.json` legado:** na primeira abertura (ou via `--migrar`), se o JSON existir e ainda não constar como migrado no banco, o adaptador copia backup para `dados/backups/`, importa itens + histórico + meta de topo em uma transação (sem sobrescrever linhas que já existam no SQLite) e move o JSON original para `dados/backups/candidaturas_legado_*.json`. Nunca apaga fontes externas (`radar_candidaturas_muse.json` ou `dados/radar_import.json` continuam intactas e são mescladas idempotentemente por `mesclar_candidatura`).
- **Zero escrita ociosa:** `salvar_todos` compara com o conteúdo atual do banco e só executa `INSERT`/`UPDATE`/`DELETE` do que mudou; ciclo idêntico não altera o `mtime` do `.db`.
- **Exportação manual explícita:** `python funil_store.py --exportar-json caminho/saida.json` (atômica, `.tmp` + `os.replace`).

### Módulos

| Módulo | Responsabilidade |
|---|---|
| `localizacao_taboao.py` | Regras puras de distância de Taboão e custo de presencial diário (stdlib, sem I/O) |
| `funil_store.py` | Adaptador único de persistência do funil em SQLite privado (`candidaturas`, `candidatura_eventos`, `funil_meta`), importação única do JSON legado com backup, exportação manual e CLI |
| `radar_candidaturas.py` | Núcleo do funil e do radar: merge idempotente, seed inicial opcional do Programa de Estágio Claro 2027 (só quando ausente, sem assumir inscrição feita e sem sobrescrever status real já registrado), importação JSON, IMAP read-only opcional, parser de retornos (prioriza rejeição > proposta > entrevista > teste > em análise > confirmação; ignora newsletters), alertas por faixa (inclui teste liberado sem prazo, com chave estável deduplicada), HTML/Markdown/CSV/JSON e CLI própria |
| `ui_radar.py` | Interface Streamlit da página admin **Candidaturas** (funil, filtros, edição manual, adicionar candidatura, marcar Claro 2027 inscrito, atualizar radar sem envio, downloads JSON/CSV) — importada de forma lazy em `streamlit_app.py` |

### Fontes de entrada do radar (sem apagar a origem)

1. **JSON da ponte privada:** `radar_candidaturas_muse.json` (pasta configurável por `RADAR_PONTE_DIR`, padrão local da ponte privada) ou **`dados/radar_import.json`** (`IMPORT_JSON_LOCAL`).
   - O radar **lê e nunca apaga** esses arquivos. Cada item é mesclado por URL/ID/chave estável, sem duplicar em ciclos repetidos.
   - Formato aceito (exemplo **fictício**):

```json
{
  "meta_gupy": 17,
  "candidaturas": [
    {
      "empresa": "Empresa Exemplo",
      "vaga": "Estágio em Dados",
      "link": "https://exemplo.gupy.io/jobs/123",
      "status": "candidatado",
      "etapa": "inscricao",
      "prazo": "2027-01-20",
      "data_entrevista": "",
      "ultimo_retorno": "",
      "proximo_passo": "Aguardar triagem",
      "data_candidatura": "2026-12-28",
      "plataforma": "Gupy",
      "score": 78,
      "local": "Taboão da Serra"
    }
  ]
}
```

   - `prazo` aceita `YYYY-MM-DD` ou `DD/MM/AAAA`; `status` entre as 8 chaves de `APPLICATION_STATUSES`.

2. **Gmail via IMAP (opcional, somente leitura):** só executa se `EMAIL_PASSWORD` estiver configurada e IMAP for solicitado (`--radar-imap` ou `usar_imap=True`). Usa `select("INBOX", readonly=True)`, `BODY.PEEK` (não marca mensagens como lidas), cache de UIDs processados em `dados/radar_estado.json`, timeout explícito e nunca derruba o ciclo em caso de erro de conexão. Sem senha configurada, o IMAP é simplesmente pulado com motivo registrado.

3. **Interface Streamlit (modo admin):** edição manual por ID/chave permite avançar ou corrigir etapa/status/prazo/retorno.

### Alertas e e-mails (sem duplicidade)

- **Alertas por faixa:** prazo hoje / 1 dia / 3 dias / 7 dias, teste liberado sem prazo informado (`faixa="liberado"`), entrevista agendada, candidatura ainda não efetivada e prazo vencido recente. Cada faixa gera uma chave própria: uma vez emitida para aquela faixa, não é reenviada em loops de 30 min — só volta a alertar se mudar de faixa.
- **No e-mail local de vagas (seg–sex):** em execução local (`EM_ACTIONS=False`), o resumo e os alertas do radar são embutidos como uma seção do HTML já enviado por `vagas_agent.py` — **zero e-mail extra**. **No GitHub Actions** essa seção é omitida para o funil real nunca sair do ambiente privado.
- **Alertas avulsos (`--enviar-alertas`):** desativados por padrão. Quando explicitamente pedidos, usam SMTP confirmado (reuso de `envia_email`, que lança exceção em falha) e só marcam `alertas_emitidos` **depois** do envio confirmado. Telegram é opcional e best-effort, apenas se token/chat já estiverem configurados.

### CLI do radar e do funil

```powershell
# Ciclo do radar sem buscar vagas (sem IMAP e sem envio externo por padrão)
python vagas_agent.py --radar

# Ciclo permitindo leitura IMAP somente leitura (pula se EMAIL_PASSWORD estiver vazia)
python vagas_agent.py --radar --radar-imap

# Envio explícito do consolidado de alertas novos (só marca emitidos após SMTP confirmado)
python vagas_agent.py --radar --enviar-alertas

# Ciclo leve para agendador local (30 min): JSONs + IMAP se houver senha, sem e-mail externo
python radar_candidaturas.py --ciclo-automatico

# Registrar candidatura identificada por URL (ou --id-candidatura), com dados do funil
python vagas_agent.py --candidatura "Estágio em Dados" --empresa "Empresa Exemplo" --link "https://exemplo.gupy.io/jobs/123" --prazo 2027-01-20 --local "Taboão da Serra" --score 80

# Atualizar manualmente por ID (ou chave): muda status/etapa/prazo/retorno e regenera a nota
python vagas_agent.py --atualizar-candidatura app-0123456789 --status teste --prazo 2027-01-10 --retorno "Convite para avaliação online"

# Mini-agente de candidaturas (mesmas flags principais)
python agente_candidaturas.py --registrar "Estágio Python" --empresa "ACME" --link "https://acme.gupy.io/jobs/9" --status candidatado --prazo 2027-01-15

# Status do banco SQLite privado do funil / migração explícita do JSON legado / exportação manual
python funil_store.py --status
python funil_store.py --migrar
python funil_store.py --exportar-json caminho/saida.json
```

---

## Stack e tecnologias

- **Python 3.10+**
- **requests** — requisições HTTP (Gupy, Adzuna, Bing)
- **BeautifulSoup4** — parsing HTML
- **Streamlit** — app web (Streamlit Cloud)
- **smtplib / imaplib** — envio de e-mail (Gmail SMTP SSL) e leitura IMAP opcional somente leitura
- **sqlite3** — histórico e deduplicação de vagas coletadas (`db.py` → `vagas.db`) e funil de candidaturas (`funil_store.py` → `dados/funil_candidaturas.db`, privado e separado)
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
python vagas_agent.py --dry-run          # busca + preview.html (não envia nem marca enviado)
python vagas_agent.py --email            # busca + e-mail (marca enviado só após SMTP confirmado)
python vagas_agent.py --telegram         # busca + Telegram
python vagas_agent.py --schedule         # modo agendado
python vagas_agent.py --listar           # listar candidaturas
python vagas_agent.py --stats            # estatísticas
python vagas_agent.py --radar            # ciclo do radar + nota Radar - Candidaturas.md
python vagas_agent.py --entrevista "Vaga"  # prep de entrevista
python vagas_agent.py --curriculo "Vaga"   # currículo personalizado
python vagas_agent.py --dashboard        # dashboard Obsidian
python vagas_agent.py --analytics        # analytics

# 5. Rodar testes (todos isolados em tmp_path, sem rede, sem e-mail real e sem tocar dados privados)
python -m pytest -q
```

---

## Variáveis de ambiente / GitHub Secrets

| Variável | Descrição |
|---|---|
| `EMAIL_PASSWORD` | Senha de app do Gmail (SMTP; opcionalmente leitura IMAP somente leitura — se vazia, IMAP é pulado) |
| `ADZUNA_APP_ID` | ID do Adzuna |
| `ADZUNA_APP_KEY` | Key do Adzuna |
| `TELEGRAM_BOT_TOKEN` | Token do bot Telegram |
| `TELEGRAM_CHAT_ID` | ID do chat Telegram |
| `VAULT_PATH` | Caminho do vault local (padrão: pasta do projeto; define onde ficam `dados/funil_candidaturas.db`, `dados/radar_estado.json` e a nota `Radar - Candidaturas.md`) |
| `FUNIL_DB_PATH` | Override opcional do caminho do banco SQLite do funil (uso em testes/ops; banco privado, nunca commitado) |
| `RADAR_PONTE_DIR` | Pasta da ponte privada onde pode existir `radar_candidaturas_muse.json` (uso local apenas) |
| `ADMIN_KEY` | Chave de acesso admin (Streamlit) |
| `GEMINI_API_KEY` | Chave do Gemini (Streamlit / `--ia`) |

---

## Estrutura de pastas

```
agente-vagas-ti/
├── vagas_agent.py          # Orquestrador principal (v6.3) + track_application (por ID/URL)
├── localizacao_taboao.py   # Scoring de proximidade de Taboão da Serra (puro)
├── radar_candidaturas.py   # Núcleo do funil/radar: merge, JSON, IMAP read-only, alertas, HTML/MD/CSV
├── funil_store.py          # Adaptador único SQLite privado do funil (candidaturas + eventos, importação 1x do JSON)
├── ui_radar.py             # UI Streamlit do Radar (página admin Candidaturas)
├── extrator_vagas.py       # Extração local de vaga colada em texto (regras)
├── extrator_store.py       # Persistência do Extrator com dedup e Gate de confirmação
├── ui_extrator.py          # UI Streamlit do Extrator (página admin Extrator)
├── streamlit_app.py        # App web (Streamlit Cloud)
├── telegram_bot.py         # Bot Telegram
├── score.py                # Cálculo de score (modularizado)
├── validacao.py            # Validação de vagas (modularizado)
├── ia_vagas.py             # Seleção/justificativa por IA com fallback por regras
├── db.py                   # SQLite: histórico, URL canônica e deduplicação de envios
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
│       ├── vagas.yml       # GitHub Actions (automação seg–sex 8h BRT)
│       └── tests.yml       # CI (pytest)
├── docs/                   # Prints/GIFs para o README
├── tests/                  # Testes pytest (isolados em tmp_path)
└── .env.example            # Variáveis de ambiente (template)
```

> Arquivos locais privados (`dados/` — incluindo `dados/funil_candidaturas.db` e `dados/backups/` —, `candidaturas.json` legado/exportado, `vagas.db`, `.env`, `historico_vagas.json`, notas do vault e logs) **não fazem parte do repositório** e estão no `.gitignore`. Já `ultimas_vagas.json` **é versionado propositalmente** no repo público (vagas abertas para o Streamlit, sem funil pessoal).

---

## Roadmap

- [x] Testes automatizados (pytest) para score, validação, dedup, Extrator e Radar, rodando no GitHub Actions
- [x] Logging com arquivo (agente.log), retry 3x por fonte, tolerância a falhas
- [x] Score explicável (motivos no e-mail, Telegram e Streamlit)
- [x] Streamlit: vagas de exemplo, filtros, exportar CSV, aviso de privacidade
- [x] Histórico em SQLite (deduplicação persistente entre dias e canais — `db.py`)
- [x] Modularizar lógica de localização e de candidaturas/radar (`localizacao_taboao.py`, `radar_candidaturas.py`, `ui_radar.py`)
- [x] Radar de candidaturas com funil, prazos, retornos, alertas por faixa e IMAP read-only opcional
- [x] Migrar armazenamento do funil de JSON único para SQLite privado com tabela de histórico de etapas (`funil_store.py`: `candidaturas` + `candidatura_eventos`, adaptador único, fonte única sem dados divididos e e-mail do Actions isolado do funil real)
- [ ] Aprendizado contínuo do scoring com base em cliques e retornos confirmados (melhoria #3 — etapa seguinte)
- [ ] Segredos só em GitHub Secrets/variáveis de ambiente + `.env.example`

---

## Extras

- **Obsidian:** relatório Markdown com frontmatter YAML (`Vagas TI - Lucas.md`), nota do radar (`Radar - Candidaturas.md`) e dashboard (Obsidian Base) gerado via `--dashboard`.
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

## Licença

MIT License — veja [LICENSE](LICENSE) para detalhes.

## Mini-agente de Curriculo (agente_curriculo_ia.py)

Comandos: `--analisar`, `--editar`, `--sugestoes`, `--adaptar`, `--exportar`, `--versoes`, `--desfazer`, `--chat`, `--perguntas`, `--arquivo <path>`
Modulo `curriculo/`: leitor, analisador, editor, sugestoes, adaptador, versoes, exportador (PDF 1 página com texto selecionável e DOCX, PT e EN).
