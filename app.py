"""Interface local do VillaZ Knowledge."""

import os
import sqlite3
from contextlib import closing
from pathlib import Path

import streamlit as st

from villaz_knowledge.queries import InvalidSearch, conversation_paths, open_readonly, search_messages
from villaz_knowledge.presentation import environment_label, safe_markdown
from villaz_knowledge.web_knowledge import (conversation_projects_panel, documents_page,
                                             open_domain_database, projects_page)
from villaz_knowledge.web_core import core_page


PAGE_SIZE = 20


def reset_page():
    st.session_state["page"] = 0


def reset_selection():
    for key in ("conversation_id", "node_id", "branch", "page"):
        st.session_state.pop(key, None)


def compact(text, limit):
    value = " ".join((text or "").split())
    return value if len(value) <= limit else value[:limit - 1] + "…"


st.set_page_config(page_title="VillaZ Knowledge", page_icon="📚", layout="wide")
st.html(f"<style>{Path(__file__).with_name('styles.css').read_text(encoding='utf-8')}</style>")
with st.sidebar:
    st.subheader("VillaZ Knowledge")
    st.caption("Seu espaço de conhecimento")
    st.divider()
    module = st.radio("Navegação", ["Pesquisa", "Projetos", "Documentos", "Páginas"], label_visibility="collapsed", key="navigation")
    st.caption("NAVEGAÇÃO · EM BREVE")
    st.text("Conversas")
    st.text("Decisões")
    st.divider()
    label, color = environment_label(os.environ.get("VILLAZ_ENV"))
    st.badge(label, color=color)

database = os.environ.get("VILLAZ_DATABASE")
if not database:
    st.info("Defina a variável VILLAZ_DATABASE com o caminho do banco de dados.")
    st.stop()

if module != "Pesquisa":
    try:
        with closing(open_domain_database(database)) as domain_db:
            {"Projetos": projects_page, "Documentos": documents_page, "Páginas": core_page}[module](domain_db)
    except (OSError, ValueError, LookupError, sqlite3.Error):
        st.error("Não foi possível abrir o banco existente para gerenciamento.")
    st.stop()

st.subheader("Pesquisa")
st.caption("Encontre ideias e retome suas conversas.")
try:
    with closing(open_readonly(database)) as connection:
        query = st.text_input("Pesquisar mensagens", placeholder="Digite palavras ou uma expressão FTS5",
                              key="search_query", on_change=reset_selection)
        left, right = st.columns([35, 65], gap="medium")
        with left:
            st.subheader("Resultados")
            with st.container(height=650, border=True, key="resultados"):
                if query.strip():
                    try:
                        results = search_messages(connection, query)
                    except InvalidSearch:
                        st.warning("Consulta inválida. Confira a expressão e tente novamente.")
                        results = None
                    if results == []:
                        st.info("Nenhum resultado para exibir.")
                    for index, result in enumerate(results or []):
                        is_selected = (st.session_state.get("conversation_id") == result["conversation_id"]
                                       and st.session_state.get("node_id") == result["node_id"])
                        st.text(("● " if is_selected else "") + compact(result["title"] or "Conversa sem título", 100))
                        st.text(compact(result["excerpt"], 160))
                        if st.button("Selecionado" if is_selected else "Abrir conversa", key=f"result_{index}",
                                     type="primary" if is_selected else "secondary"):
                            st.session_state["conversation_id"] = result["conversation_id"]
                            st.session_state["node_id"] = result["node_id"]
                            st.session_state.pop("branch", None)
                            st.session_state.pop("page", None)
                            st.rerun()
                    if results is not None and len(results) == 50:
                        st.caption("Exibindo até 50 resultados. Refine a pesquisa para ver outros.")
                else:
                    st.info("Digite uma pesquisa para começar.")

        with right:
            st.subheader("Conversa")
            with st.container(height=650, border=True, key="leitor"):
                selected = st.session_state.get("conversation_id")
                if not selected:
                    st.caption("Selecione um resultado para visualizar a conversa.")
                else:
                    title, paths, current_index = conversation_paths(connection, selected)
                    st.text(title or "Conversa sem título")
                    if not paths:
                        st.info("Esta conversa não contém nós.")
                    else:
                        target = st.session_state.get("node_id")
                        if target and not any(n["node_id"] == target for n in paths[current_index]):
                            current_index = next((i for i, path in enumerate(paths)
                                                  if any(n["node_id"] == target for n in path)), current_index)
                        branch = st.selectbox("Ramificação", range(len(paths)), index=current_index,
                                              format_func=lambda i: f"Ramificação {i + 1}", key="branch",
                                              on_change=reset_page)
                        messages = [node for node in paths[branch] if node["text_content"]]
                        if not messages:
                            st.info("Esta ramificação não contém mensagens de texto.")
                        else:
                            page_count = (len(messages) + PAGE_SIZE - 1) // PAGE_SIZE
                            if "page" not in st.session_state:
                                st.session_state["page"] = next(
                                    (i // PAGE_SIZE for i, node in enumerate(messages) if node["node_id"] == target), 0
                                )
                            page = min(st.session_state["page"], page_count - 1)
                            previous, label, following = st.columns([1, 2, 1])
                            if previous.button("← Anterior", disabled=page == 0):
                                st.session_state["page"] = page - 1
                                st.rerun()
                            label.caption(f"Página {page + 1} de {page_count} · {len(messages)} mensagens")
                            if following.button("Próxima →", disabled=page == page_count - 1):
                                st.session_state["page"] = page + 1
                                st.rerun()
                            for index, node in enumerate(messages[page * PAGE_SIZE:(page + 1) * PAGE_SIZE]):
                                role = node["role"]
                                label = {"user": "Você", "assistant": "Assistente"}.get(role, "Mensagem")
                                style_role = "user" if role == "user" else "assistant"
                                with st.container(key=f"message_{style_role}_{index}"):
                                    with st.chat_message(role if role in ("user", "assistant") else "assistant"):
                                        st.caption(label)
                                        st.markdown(safe_markdown(node["text_content"]), unsafe_allow_html=False)
                        conversation_projects_panel(database, selected)
except (OSError, ValueError, LookupError, sqlite3.Error):
    st.error("Não foi possível abrir ou consultar o banco. Verifique o caminho e a compatibilidade.")
