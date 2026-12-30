"""Página Streamlit do Extrator de Vagas com Gate de Confirmação (melhoria #1).

Fluxo obrigatório da spec: texto colado -> extração local por regras ->
prévia editável -> confirmação explícita do usuário -> gravação.

NUNCA salva candidatura automaticamente após extrair, e NUNCA envia o texto
colado para Google/Gemini ou qualquer serviço externo.
"""
from __future__ import annotations

import re

import streamlit as st
import extrator_vagas

_CHAVES = (
    "empresa", "cargo", "stack", "senioridade", "modalidade",
    "salario", "local", "requisitos", "ats_keywords", "url",
)
_LISTAS = ("stack", "requisitos", "ats_keywords")

_STATUS_OPTIONS = (
    "candidatado", "em_analise", "entrevista", "aprovado", "rejeitado", "nao_candidatado",
)
_STATUS_LABELS = {
    "candidatado": "Candidatado (já me candidatei)",
    "em_analise": "Em análise",
    "entrevista": "Entrevista",
    "aprovado": "Aprovado",
    "rejeitado": "Rejeitado",
    "nao_candidatado": "Ainda não me candidatei",
}


def _get_store():
    """Import lazy do store (pode ser criado em paralelo por outro agente)."""
    import extrator_store
    return extrator_store


def _normalizar_lista(valor) -> list[str]:
    if isinstance(valor, (list, tuple, set)):
        return [s for item in valor if (s := str(item or "").strip())]
    texto = str(valor or "").strip()
    return [texto] if texto else []


def _normalizar_dados(dados) -> dict:
    """Garante dict com as 10 chaves da spec e os tipos corretos."""
    d = dados if isinstance(dados, dict) else {}
    saida = {}
    for chave in _CHAVES:
        if chave in _LISTAS:
            saida[chave] = _normalizar_lista(d.get(chave))
        else:
            saida[chave] = str(d.get(chave) or "").strip()
    return saida


def dados_para_campos(dados: dict) -> dict:
    """Converte o dict de 10 chaves da spec para valores de formulário (str)."""
    d = _normalizar_dados(dados)
    return {
        "empresa": d["empresa"],
        "cargo": d["cargo"],
        "senioridade": d["senioridade"],
        "modalidade": d["modalidade"],
        "salario": d["salario"],
        "local": d["local"],
        "url": d["url"],
        "stack": ", ".join(d["stack"]),
        "requisitos": "\n".join(d["requisitos"]),
        "ats_keywords": ", ".join(d["ats_keywords"]),
    }


def _lista_de_texto(texto, separador: str = r"[,\n;]+") -> list[str]:
    """Divide por vírgula/ponto e vírgula/quebra de linha, sem duplicatas exatas."""
    vistos: set[str] = set()
    itens: list[str] = []
    for parte in re.split(separador, str(texto or "")):
        item = str(parte or "").strip()
        if item and item not in vistos:
            vistos.add(item)
            itens.append(item)
    return itens


def _lista_de_requisitos(texto) -> list[str]:
    """1 requisito por linha; remove marcadores simples de bullet no início."""
    itens: list[str] = []
    for linha in str(texto or "").splitlines():
        item = linha.strip()
        if item.startswith(("- ", "• ")):
            item = item[2:].strip()
        elif item in ("-", "•"):
            continue
        if item:
            itens.append(item)
    return itens


def campos_para_dados(campos: dict) -> dict:
    """Converte valores dos widgets para o dict de exatamente 10 chaves da spec."""
    c = campos if isinstance(campos, dict) else {}
    saida = {chave: str(c.get(chave) or "").strip() for chave in _CHAVES if chave not in _LISTAS}
    saida["stack"] = _lista_de_texto(c.get("stack"))
    saida["requisitos"] = _lista_de_requisitos(c.get("requisitos"))
    saida["ats_keywords"] = _lista_de_texto(c.get("ats_keywords"))
    return {chave: saida[chave] for chave in _CHAVES}


def _exportar_json_seguro():
    try:
        return _get_store().exportar_json()
    except Exception:
        return "[]"


def _exportar_csv_seguro():
    try:
        return _get_store().exportar_csv()
    except Exception:
        return ""


def renderizar_extrator() -> None:
    """Página completa do extrator, com gate de revisão antes de gravar."""
    st.title("Extrator de Vagas")
    st.info(
        "Cole o texto da vaga copiado do LinkedIn, Gupy, Indeed ou site.\n\n"
        "**Privacidade:** A extração é local por regras — o texto colado NÃO é enviado ao Google/Gemini.\n\n"
        "**Gate:** Nada é salvo automaticamente: você revisa os campos extraídos e só grava "
        "ao clicar em 'Confirmar e salvar candidatura'."
    )

    st.session_state.setdefault("extrator_texto_input", "")
    st.session_state.setdefault("extrator_url_input", "")
    st.text_area("Cole o texto da vaga aqui", height=240, key="extrator_texto_input")
    st.text_input("URL da vaga (opcional)", key="extrator_url_input")

    if st.button("🔍 Extrair dados"):
        texto = str(st.session_state.get("extrator_texto_input") or "").strip()
        url_input = str(st.session_state.get("extrator_url_input") or "").strip()
        if not texto:
            st.warning("Cole o texto da vaga antes de extrair.")
        else:
            try:
                bruto = extrator_vagas.extrair_vaga(texto, url=url_input)
                dados = _normalizar_dados(bruto)
            except Exception as exc:
                st.error(f"Não foi possível extrair os dados: {exc}")
                dados = None
            if dados is not None:
                # Apenas guarda o rascunho: NENHUM acesso ao store neste ponto.
                st.session_state["extrator_rascunho"] = dados
                st.session_state["extrator_form_ver"] = st.session_state.get("extrator_form_ver", 0) + 1
                st.info("Dados extraídos para revisão — confirme antes de salvar.")

    rascunho = st.session_state.get("extrator_rascunho")
    if isinstance(rascunho, dict):
        st.subheader("Gate de confirmação — revise antes de salvar")
        st.caption(
            "Confira e edite os campos extraídos abaixo. Somente o botão "
            "'Confirmar e salvar candidatura' grava no sistema."
        )

        ver = st.session_state.get("extrator_form_ver", 1)
        base = dados_para_campos(_normalizar_dados(rascunho))

        def _k(nome: str) -> str:
            return f"ext_{nome}_{ver}"

        def _campo_texto(nome: str, label: str, inicial: str, area: bool = False):
            chave = _k(nome)
            st.session_state.setdefault(chave, inicial)
            if area:
                return st.text_area(label, height=160, key=chave)
            return st.text_input(label, key=chave)

        def _campo_opcoes(nome: str, label: str, opcoes: list[str], inicial: str, fmt):
            chave = _k(nome)
            opcoes = list(opcoes)
            if inicial not in opcoes:
                inicial = opcoes[0]
            st.session_state.setdefault(chave, inicial)
            return st.selectbox(
                label,
                options=opcoes,
                index=opcoes.index(inicial),
                format_func=fmt,
                key=chave,
            )

        fmt_vazio = lambda s: s if s else "(não identificada)"

        empresa = _campo_texto("empresa", "Empresa", base["empresa"])
        cargo = _campo_texto("cargo", "Cargo", base["cargo"])
        senioridade = _campo_opcoes(
            "senioridade", "Senioridade", [""] + list(extrator_vagas.SENIORIDADES),
            base["senioridade"], fmt_vazio,
        )
        modalidade = _campo_opcoes(
            "modalidade", "Modalidade", [""] + list(extrator_vagas.MODALIDADES),
            base["modalidade"], fmt_vazio,
        )
        salario = _campo_texto("salario", "Salário", base["salario"])
        local = _campo_texto("local", "Local", base["local"])
        url = _campo_texto("url", "URL", base["url"])
        stack = _campo_texto("stack", "Stack (separada por vírgulas)", base["stack"])
        requisitos = _campo_texto(
            "requisitos", "Requisitos (1 por linha)", base["requisitos"], area=True,
        )
        ats_keywords = _campo_texto(
            "ats_keywords", "Palavras-chave ATS (separadas por vírgulas)", base["ats_keywords"],
        )

        campos = {
            "empresa": empresa,
            "cargo": cargo,
            "senioridade": senioridade,
            "modalidade": modalidade,
            "salario": salario,
            "local": local,
            "url": url,
            "stack": stack,
            "requisitos": requisitos,
            "ats_keywords": ats_keywords,
        }
        dados_revisados = campos_para_dados(campos)

        try:
            avisos = extrator_vagas.validar_extracao(dados_revisados) or []
        except Exception:
            avisos = []
        if avisos:
            st.warning("\n".join("- " + str(a) for a in avisos))

        status_sel = _campo_opcoes(
            "status", "Status da candidatura", list(_STATUS_OPTIONS), "candidatado",
            lambda s: _STATUS_LABELS.get(s, s),
        )
        notas_txt = _campo_texto("notas", "Notas para a candidatura (opcional)", "")

        if st.button("✅ Confirmar e salvar candidatura", type="primary"):
            try:
                res = _get_store().salvar_candidatura_confirmada(
                    dados_revisados, status=status_sel, notas=notas_txt,
                )
            except Exception as exc:
                st.error(f"Não foi possível salvar: {exc}")
                res = {}
            res = res if isinstance(res, dict) else {}
            if res.get("salvo"):
                st.success(
                    f"Candidatura salva: {dados_revisados.get('cargo')} "
                    f"({dados_revisados.get('empresa')})."
                )
                st.session_state["extrator_ultimo_resultado"] = res
                # Limpa após gravação para impedir duplo salvamento no rerun seguinte.
                st.session_state.pop("extrator_rascunho", None)
            elif res.get("duplicada"):
                st.warning(
                    "Candidatura duplicada — nada foi salvo de novo: "
                    f"{res.get('motivo', 'já registrada')}"
                )
            else:
                st.error(
                    f"Não foi possível salvar: {res.get('erro') or 'verifique os campos obrigatórios'}"
                )

        if st.button("🗑️ Cancelar / limpar rascunho"):
            st.session_state.pop("extrator_rascunho", None)
            st.info("Rascunho descartado. Nenhuma candidatura foi salva.")
    else:
        st.caption(
            "Cole o texto da vaga acima e clique em '🔍 Extrair dados' "
            "para ver a prévia antes de salvar."
        )

    # Backup sempre visível, com ou sem rascunho.
    st.subheader("Exportar histórico do extrator (backup)")
    st.caption(
        "No Streamlit Cloud, arquivos salvos no disco do servidor são temporários "
        "(podem ser apagados quando o app reinicia ou é atualizado). "
        "Baixe o JSON ou CSV abaixo para guardar no seu computador."
    )
    st.download_button(
        "⬇️ Baixar histórico JSON",
        data=_exportar_json_seguro(),
        file_name="extrator_vagas_historico.json",
        mime="application/json",
    )
    st.download_button(
        "⬇️ Baixar histórico CSV",
        data=_exportar_csv_seguro(),
        file_name="extrator_vagas_historico.csv",
        mime="text/csv",
    )
