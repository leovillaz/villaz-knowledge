"""Apresentação Streamlit dos serviços de projetos e documentos."""

import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

import streamlit as st

from villaz_knowledge import knowledge as service
from villaz_knowledge.database import SCHEMA_VERSION
from villaz_knowledge.presentation import safe_markdown


class _DomainCursor(sqlite3.Cursor):
    def executescript(self, sql):
        raise ValueError('Scripts SQL não são permitidos na conexão de domínio.')

    def execute(self, sql, parameters=()):
        db = self.connection
        release = sql.lstrip().upper().startswith('RELEASE ')
        db._fts_internal = release and db._fts_pending
        try:
            return super().execute(sql, parameters)
        finally:
            db._fts_internal = False
            if release and not db.in_transaction:
                db._fts_pending = False

    def executemany(self, sql, parameters):
        db = self.connection
        db._fts_internal = False
        try:
            return super().executemany(sql, parameters)
        finally:
            db._fts_internal = False


class _DomainConnection(sqlite3.Connection):
    _fts_internal = False
    _fts_pending = False
    _fts_maintenance = False

    @contextmanager
    def _rebuild_fts(self):
        self._fts_maintenance = True
        try:
            yield
        finally:
            self._fts_maintenance = False

    def cursor(self, factory=_DomainCursor):
        if factory is not _DomainCursor:
            raise ValueError('Cursor personalizado não permitido.')
        return super().cursor(factory)

    def execute(self, sql, parameters=()):
        return self.cursor().execute(sql, parameters)

    def executemany(self, sql, parameters):
        return self.cursor().executemany(sql, parameters)

    def executescript(self, sql):
        raise ValueError('Scripts SQL não são permitidos na conexão de domínio.')

    def commit(self):
        self._fts_internal = self._fts_pending
        try:
            return super().commit()
        finally:
            self._fts_internal = False
            if not self.in_transaction:
                self._fts_pending = False


def open_domain_database(path):
    """Abre somente banco existente compatível e limita tabelas graváveis."""
    target = Path(path).expanduser().resolve(strict=True)
    if not target.is_file():
        raise ValueError("Banco inválido")
    db = sqlite3.connect(target.as_uri() + "?mode=rw", uri=True,
                         factory=_DomainConnection, cached_statements=0)
    try:
        if db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA_VERSION:
            raise ValueError("Versão incompatível")
        db.execute("PRAGMA foreign_keys=ON")
        allowed = {"projects", "documents", "document_revisions", "conversation_projects", "pages",
                   "workspaces", "tags", "page_tags", "page_references", "page_conversations"}
        fts_tables = {"pages_search_content", "pages_search_docsize", "pages_search_data", "pages_search_idx"}
        fts_triggers = {"pages_search_page_insert", "pages_search_page_delete",
                        "pages_search_page_update", "pages_search_document_update"}
        def authorizer(action, arg1, arg2, database, trigger):
            if action == sqlite3.SQLITE_PRAGMA:
                ok = arg2 is None and arg1.lower() in {"foreign_keys", "data_version"}
                return sqlite3.SQLITE_OK if ok else sqlite3.SQLITE_DENY
            if action in (sqlite3.SQLITE_INSERT, sqlite3.SQLITE_UPDATE, sqlite3.SQLITE_DELETE):
                if arg1 == 'pages_search' and (trigger in fts_triggers or db._fts_maintenance):
                    db._fts_internal = db._fts_pending = True
                    return sqlite3.SQLITE_OK
                if arg1 in fts_tables:
                    return sqlite3.SQLITE_OK if db._fts_internal or db._fts_maintenance else sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK if arg1 in allowed else sqlite3.SQLITE_DENY
            if action in (sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH, sqlite3.SQLITE_ALTER_TABLE,
                          sqlite3.SQLITE_DROP_TABLE, sqlite3.SQLITE_DROP_TRIGGER,
                          sqlite3.SQLITE_CREATE_TABLE, sqlite3.SQLITE_CREATE_TRIGGER,
                          sqlite3.SQLITE_CREATE_INDEX, sqlite3.SQLITE_DROP_INDEX):
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK
        db.set_authorizer(authorizer)
        return db
    except Exception:
        db.close()
        raise


def _run(action, success):
    try:
        result = action()
    except service.RevisionConflict:
        st.error("Conflito de revisão: o documento mudou. Recarregue antes de salvar; seu texto permanece no editor.")
        return None
    except (ValueError, LookupError, sqlite3.Error):
        st.error("Não foi possível concluir a operação. Verifique os dados e tente novamente.")
        return None
    st.success(success)
    return result


def projects_page(db):
    st.subheader("Projetos")
    with st.expander("Novo projeto"):
        with st.form("project_create"):
            name = st.text_input("Nome do novo projeto")
            description = st.text_area("Descrição do novo projeto")
            if st.form_submit_button("Criar projeto"):
                created = _run(lambda: service.create_project(db, name, description or None), "Projeto criado.")
                if created:
                    st.session_state["project_selection"] = created["id"]
                    st.rerun()
    projects = service.list_projects(db)
    if not projects:
        st.info("Nenhum projeto cadastrado.")
        return
    names = {p["id"]: p["name"] + (" (arquivado)" if p["status"] == "archived" else "") for p in projects}
    selected = st.selectbox("Selecionar projeto", list(names), format_func=names.get, key="project_selection")
    project = service.get_project(db, selected)
    st.caption("Estado: " + ("Arquivado" if project["status"] == "archived" else "Ativo"))
    with st.form("project_edit_" + selected):
        name = st.text_input("Nome", value=project["name"])
        description = st.text_area("Descrição", value=project["description"] or "")
        if st.form_submit_button("Salvar projeto"):
            _run(lambda: service.update_project(db, selected, name=name, description=description or None), "Projeto salvo.")
    if project["status"] == "active":
        confirm = st.checkbox("Confirmar arquivamento do projeto", key="archive_confirm_" + selected)
        if st.button("Arquivar projeto", disabled=not confirm):
            if _run(lambda: service.set_project_status(db, selected, "archived"), "Projeto arquivado."):
                st.rerun()
    elif st.button("Reativar projeto"):
        if _run(lambda: service.set_project_status(db, selected, "active"), "Projeto reativado."):
            st.rerun()
    st.markdown("**Documentos associados**")
    documents = [d for d in service.list_documents(db) if d["project_id"] == selected]
    if not documents:
        st.caption("Nenhum documento associado.")
    for doc in documents:
        st.text(doc["title"] + (" · Lixeira" if doc["status"] == "trashed" else ""))
    st.markdown("**Conversas associadas**")
    conversations = service.list_project_conversations(db, selected)
    if conversations:
        st.caption(f"{len(conversations)} conversa(s) associada(s)")
        for conversation in conversations:
            st.text(conversation["title"] or "Conversa sem título")
            if st.button("Remover conversa", key=f"unlink_project_{selected}_{conversation['id']}"):
                if _run(lambda: service.unlink_conversation_project(db, conversation["id"], selected),
                        "Associação removida.") is None:
                    continue
                st.rerun()
    else:
        st.caption("Nenhuma conversa associada.")
    available = service.list_unlinked_conversations(db, selected)
    if available and project["status"] == "active":
        labels = {row["id"]: row["title"] or "Conversa sem título" for row in available}
        chosen = st.selectbox("Conversa para associar", list(labels), format_func=labels.get,
                              key=f"link_project_selection_{selected}")
        if st.button("Associar conversa", key=f"link_project_{selected}"):
            if _run(lambda: service.link_conversation_project(db, chosen, selected),
                    "Conversa associada."):
                st.rerun()
    elif project["status"] == "active":
        st.caption("Não há conversas disponíveis para associar.")


def conversation_projects_panel(database, conversation_id):
    """Renderiza os vínculos sem interferir na navegação da conversa."""
    st.markdown("**Projetos associados**")
    with closing(open_domain_database(database)) as db:
        projects = service.list_projects(db)
        linked = service.list_conversation_projects(db, conversation_id)
    if linked:
        for project in linked:
            st.caption(project["name"] + (" · arquivado" if project["status"] == "archived" else ""))
            if st.button("Remover vínculo", key=f"unlink_conversation_{conversation_id}_{project['id']}"):
                with closing(open_domain_database(database)) as db:
                    if _run(lambda: service.unlink_conversation_project(db, conversation_id, project["id"]),
                            "Vínculo removido."):
                        st.rerun()
    else:
        st.caption("Esta conversa ainda não está associada a nenhum projeto.")
    available = [project for project in projects if project["status"] == "active"
                 and project["id"] not in {item["id"] for item in linked}]
    if available:
        labels = {project["id"]: project["name"] for project in available}
        selected = st.selectbox("Projeto para associar", list(labels), format_func=labels.get,
                                key=f"link_conversation_selection_{conversation_id}")
        if st.button("Vincular ao projeto", key=f"link_conversation_{conversation_id}"):
            with closing(open_domain_database(database)) as db:
                if _run(lambda: service.link_conversation_project(db, conversation_id, selected),
                        "Conversa vinculada."):
                    st.rerun()


def _load_editor(doc):
    st.session_state["editing_document"] = doc["id"]
    st.session_state["editing_revision"] = doc["revision"]
    st.session_state["document_title"] = doc["title"]
    st.session_state["document_content"] = doc["content"]
    st.session_state["document_project"] = doc["project_id"] or ""


def documents_page(db):
    st.subheader("Documentos")
    projects = service.list_projects(db)
    names = {"": "Sem projeto"}
    names.update({p["id"]: p["name"] + (" (arquivado)" if p["status"] == "archived" else "") for p in projects})
    with st.expander("Novo documento"):
        with st.form("document_create"):
            title = st.text_input("Título do novo documento")
            content = st.text_area("Markdown inicial")
            project = st.selectbox("Projeto do novo documento", list(names), format_func=names.get)
            if st.form_submit_button("Criar documento"):
                created = _run(lambda: service.create_document(db, title, content, project or None), "Documento criado.")
                if created:
                    st.session_state["document_selection"] = created["id"]
                    st.session_state.pop("editing_document", None)
                    st.rerun()
    documents = service.list_documents(db)
    if not documents:
        st.info("Nenhum documento cadastrado.")
        return
    labels = {d["id"]: d["title"] + (" (lixeira)" if d["status"] == "trashed" else "") for d in documents}
    selected = st.selectbox("Selecionar documento", list(labels), format_func=labels.get, key="document_selection")
    doc = service.get_document(db, selected)
    if st.session_state.get("editing_document") != selected:
        _load_editor(doc)
    expected = st.session_state["editing_revision"]
    st.caption(f"Revisão no editor: {expected} · Estado: {'Lixeira' if doc['status'] == 'trashed' else 'Ativo'}")
    if doc["revision"] != expected:
        st.warning("Existe uma revisão mais recente. Recarregue antes de salvar; copie seu texto se desejar preservá-lo.")
    if st.button("Recarregar documento"):
        _load_editor(doc)
        st.rerun()
    title = st.text_input("Título", key="document_title")
    project = st.selectbox("Projeto", list(names), format_func=names.get, key="document_project")
    content = st.text_area("Conteúdo Markdown", key="document_content", height=280)
    st.markdown("**Pré-visualização**")
    st.markdown(safe_markdown(content), unsafe_allow_html=False)
    if st.button("Salvar documento", type="primary"):
        saved = _run(lambda: service.update_document(db, selected, expected, title=title, content=content,
                                                     project_id=project or None), "Documento salvo.")
        if saved:
            st.session_state["editing_revision"] = saved["revision"]
    if doc["status"] == "active":
        confirm = st.checkbox("Confirmar envio à lixeira", key="trash_confirm_" + selected)
        if st.button("Enviar à lixeira", disabled=not confirm):
            changed = _run(lambda: service.set_document_status(db, selected, expected, "trashed"), "Documento enviado à lixeira.")
            if changed:
                st.session_state.pop("editing_document", None)
                st.rerun()
    elif st.button("Restaurar da lixeira"):
        changed = _run(lambda: service.set_document_status(db, selected, expected, "active"), "Documento restaurado.")
        if changed:
            st.session_state.pop("editing_document", None)
            st.rerun()
    st.markdown("**Histórico de revisões**")
    history = service.document_history(db, selected)
    def reset_restore_confirmation():
        st.session_state.pop("restore_confirm_" + selected, None)
    revision = st.selectbox("Consultar revisão", [r["revision"] for r in reversed(history)],
                            key="history_" + selected, on_change=reset_restore_confirmation)
    old = next(r for r in history if r["revision"] == revision)
    st.text(old["title"])
    st.markdown(safe_markdown(old["content"]), unsafe_allow_html=False)
    confirm = st.checkbox("Confirmar recuperação da revisão", key="restore_confirm_" + selected)
    if st.button("Recuperar revisão", disabled=not confirm):
        restored = _run(lambda: service.restore_revision(db, selected, expected, revision), "Revisão recuperada.")
        if restored:
            st.session_state.pop("editing_document", None)
            st.session_state.pop("restore_confirm_" + selected, None)
            st.rerun()
