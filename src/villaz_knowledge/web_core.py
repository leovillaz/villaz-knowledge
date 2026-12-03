"""Interface temporária para páginas do Knowledge Core."""
import sqlite3

import streamlit as st

from villaz_knowledge import core, knowledge
from villaz_knowledge.presentation import safe_markdown
from villaz_knowledge.queries import InvalidSearch, search_pages


def _action(function):
    try:
        function()
    except (ValueError, LookupError, sqlite3.Error) as exc:
        if isinstance(exc, core.DuplicateWorkspace):
            st.error('Já existe um workspace com esse nome.')
        elif isinstance(exc, knowledge.RevisionConflict):
            st.error('Conflito de revisão. Seu texto continua no editor; recarregue antes de salvar.')
        else:
            st.error('Não foi possível concluir a operação. Confira os dados e o estado dos itens.')
        return
    st.rerun()


def _tree_labels(rows):
    children = {}
    for identifier, parent, position, title, status in rows:
        children.setdefault(parent, []).append((identifier, title))
    result = {}
    def visit(parent, depth):
        for identifier, title in children.get(parent, []):
            result[identifier] = '— ' * depth + title
            visit(identifier, depth + 1)
    visit(None, 0)
    return result


def _open_conversation(identifier):
    for key in ('node_id', 'branch', 'page'):
        st.session_state.pop(key, None)
    st.session_state['conversation_id'] = identifier
    st.session_state['navigation'] = 'Pesquisa'


def _open_page(identifier):
    st.session_state['kc_tag_filter'] = ''
    st.session_state['kc_page'] = identifier


def core_page(db):
    st.subheader('Knowledge Core')
    workspaces = dict(core.list_workspaces(db))
    with st.form('workspace_create'):
        name = st.text_input('Novo workspace')
        if st.form_submit_button('Criar workspace'):
            _action(lambda: core.create_workspace(db, name))
    if not workspaces:
        st.info('Crie um workspace para começar.')
        return
    workspace = st.selectbox('Workspace', list(workspaces), format_func=workspaces.get, key='kc_workspace')
    rows = core.list_pages(db, workspace)
    pages = _tree_labels(rows)
    with st.form('page_create'):
        title = st.text_input('Título da nova página')
        parent = st.selectbox('Página pai', [''] + list(pages), format_func=lambda x: pages.get(x, 'Raiz'))
        if st.form_submit_button('Criar página'):
            _action(lambda: core.create_page(db, workspace, title, parent=parent or None))
    query = st.text_input('Pesquisar páginas')
    if query:
        try:
            for row in search_pages(db, workspace, query):
                st.text(f'{row[1]}: {row[2]}')
        except InvalidSearch:
            st.warning('Consulta de pesquisa inválida.')
    tags = dict(core.list_tags(db, workspace))
    visible_pages = pages
    if tags:
        tag = st.selectbox('Filtrar por tag', [''] + list(tags), format_func=lambda x: tags.get(x, 'Todas'), key='kc_tag_filter')
        if tag:
            tagged = {identifier for identifier, _ in core.pages_with_tag(db, workspace, tag)}
            visible_pages = {identifier: label for identifier, label in pages.items() if identifier in tagged}
    if visible_pages:
        selected = st.selectbox('Páginas', list(visible_pages), format_func=visible_pages.get, key='kc_page')
        _page_editor(db, workspace, selected, pages)
    elif pages:
        st.info('Nenhuma página corresponde à tag selecionada.')
    trash = core.list_pages(db, workspace, trashed=True)
    if trash:
        st.subheader('Lixeira')
        labels = {row[0]: row[3] for row in trash}
        selected = st.selectbox('Página na lixeira', list(labels), format_func=labels.get)
        choices = [''] + list(pages)
        destination = st.selectbox('Destino da recuperação', choices, format_func=lambda x: pages.get(x, 'Raiz'))
        if st.button('Recuperar página'):
            current = core.get_page(db, selected)
            _action(lambda: core.restore_page(
                db, selected, current['revision'],
                parent=destination or None,
                expected_generation=current.get('generation')
            ))


def _page_editor(db, workspace, selected, pages):
    page = core.get_page(db, selected)
    if st.session_state.get('kc_edit_id') != selected:
        st.session_state['kc_edit_id'] = selected
        st.session_state['kc_revision'] = page['revision']
        st.session_state['kc_generation'] = page.get('generation')
        st.session_state['kc_title'] = page['title']
        st.session_state['kc_content'] = page['content']
    st.caption(f"Revisão no editor: {st.session_state['kc_revision']}")
    if (
        page['revision'] != st.session_state['kc_revision']
        or page.get('generation') != st.session_state.get('kc_generation')
    ):
        st.warning('A página foi alterada. Recarregue antes de salvar; o texto do editor será preservado.')
        if st.button('Recarregar página'):
            st.session_state.pop('kc_edit_id', None)
            st.rerun()
    title = st.text_input('Título', key='kc_title')
    content = st.text_area('Markdown', key='kc_content')
    st.markdown(safe_markdown(content))
    projects = {'': 'Sem projeto'}
    projects.update({p['id']: p['name'] + (' (arquivado)' if p['status'] == 'archived' else '') for p in knowledge.list_projects(db)})
    project = st.selectbox('Projeto associado', list(projects), index=list(projects).index(page['project_id'] or ''), format_func=projects.get)
    if st.button('Salvar página'):
        def save():
            result = knowledge.update_document(db, selected, st.session_state['kc_revision'], title=title, content=content, project_id=project or None,
                expected_generation=st.session_state.get('kc_generation'))
            st.session_state['kc_revision'] = result['revision']
            st.session_state['kc_generation'] = result.get('generation')
        _action(save)
    candidates = [''] + [identifier for identifier in pages if identifier != selected]
    parent = st.selectbox('Mover para', candidates, format_func=lambda x: pages.get(x, 'Raiz'))
    position = st.number_input('Posição entre irmãos', min_value=0, value=0, step=1)
    if st.button('Mover página'):
        _action(lambda: core.move_page(db, selected, parent or None, int(position)))
    if st.button('Enviar página à lixeira'):
        _action(lambda: knowledge.set_document_status(db, selected, st.session_state['kc_revision'], 'trashed',
            expected_generation=st.session_state.get('kc_generation')))
    st.markdown('**Histórico de conteúdo** — posições, tags e vínculos não são restaurados.')
    revisions = knowledge.document_history(db, selected)
    rev = st.selectbox('Revisão', [r['revision'] for r in reversed(revisions)])
    old = next(r for r in revisions if r['revision'] == rev)
    st.markdown(safe_markdown(old['content']))
    confirmed = st.checkbox(
        'Confirmar exclusão das revisões posteriores',
        key=f"kc_restore_{selected}_{rev}_{page.get('generation')}"
    )
    if st.button(
        'Restaurar conteúdo da revisão',
        disabled=not confirmed or rev >= page['revision']
    ):
        def restore():
            result = knowledge.restore_revision(
                db, selected, st.session_state['kc_revision'], rev,
                expected_generation=st.session_state.get('kc_generation'),
                expected_target_created_at=old['created_at']
            )
            st.session_state['kc_revision'] = result['revision']
            st.session_state['kc_generation'] = result.get('generation')
            st.session_state.pop('kc_edit_id', None)
        _action(restore)
    _associations(db, workspace, selected, pages)


def _associations(db, workspace, selected, pages):
    st.markdown('**Tags**')
    new_tag = st.text_input('Nova tag')
    if st.button('Criar tag'):
        _action(lambda: core.create_tag(db, workspace, new_tag))
    tags = dict(core.list_tags(db, workspace))
    linked = dict(core.list_tags(db, workspace, selected))
    if tags:
        tag = st.selectbox('Tag', list(tags), format_func=tags.get)
        if tag in linked:
            if st.button('Remover tag'):
                _action(lambda: core.unlink_tag(db, selected, tag))
        elif st.button('Associar tag'):
            _action(lambda: core.link_tag(db, selected, tag))
    st.markdown('**Referências**')
    linked_refs = dict(core.references(db, selected))
    for identifier, title in linked_refs.items():
        st.text(title)
        st.button('Abrir página referenciada', key='open_ref_' + identifier,
                  on_click=_open_page, args=(identifier,))
        if st.button('Remover referência', key='unlink_ref_' + identifier):
            _action(lambda: core.unlink_reference(db, selected, identifier))
    st.caption('Backlinks')
    for identifier, title in core.references(db, selected, backlinks=True):
        st.text(title)
        st.button('Abrir página de backlink', key='open_backlink_' + identifier,
                  on_click=_open_page, args=(identifier,))
    options = [identifier for identifier in pages if identifier != selected and identifier not in linked_refs]
    if options:
        target = st.selectbox('Página referenciada', options, format_func=pages.get)
        if st.button('Adicionar referência'):
            _action(lambda: core.link_reference(db, selected, target))
    st.markdown('**Conversas de origem**')
    linked_conversations = dict(core.conversations(db, selected))
    for identifier, title in linked_conversations.items():
        st.text(title or 'Conversa sem título')
        st.button('Abrir conversa', key='open_source_' + identifier,
                  on_click=_open_conversation, args=(identifier,))
        if st.button('Remover conversa', key='unlink_source_' + identifier):
            _action(lambda: core.unlink_conversation(db, selected, identifier))
    all_conversations = dict(db.execute('SELECT id, title FROM conversations ORDER BY title, id'))
    available = [identifier for identifier in all_conversations if identifier not in linked_conversations]
    if available:
        target = st.selectbox('Conversa para associar', available, format_func=lambda x: all_conversations[x] or 'Conversa sem título')
        if st.button('Associar conversa'):
            _action(lambda: core.link_conversation(db, selected, target))
