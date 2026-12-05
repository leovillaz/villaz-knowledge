"""Operações do Knowledge Core sobre os documentos existentes."""

import unicodedata
import sqlite3
from contextlib import contextmanager
from uuid import uuid4

from villaz_knowledge import knowledge, schema_versions as sv


@contextmanager
def _write(db, *, within_transaction=False):
    if within_transaction:
        if not db.in_transaction:
            raise RuntimeError('Transação externa obrigatória.')

        with knowledge._atomic(db):
            yield
        return

    if not db.execute('PRAGMA foreign_keys').fetchone()[0]:
        raise ValueError('Chaves estrangeiras devem estar habilitadas.')
    if db.in_transaction:
        raise ValueError('Encerre a transação antes da operação de árvore.')
    db.execute('BEGIN IMMEDIATE')
    try:
        yield
        db.commit()
    except Exception:
        db.rollback()
        raise


class DuplicateWorkspace(ValueError):
    pass


class WorkspaceConflict(ValueError):
    pass


def _workspace_name(name):
    knowledge._required(name, 'Nome')
    return unicodedata.normalize('NFC', name.strip())


@contextmanager
def _unique_workspace_name():
    try:
        yield
    except sqlite3.IntegrityError as exc:
        if exc.sqlite_errorcode == sqlite3.SQLITE_CONSTRAINT_UNIQUE and 'workspaces.name_key' in str(exc):
            raise DuplicateWorkspace('Já existe um workspace com esse nome.') from exc
        raise


def create_workspace(db, name):
    name = _workspace_name(name)
    identifier, now = str(uuid4()), knowledge._now()
    with _unique_workspace_name(), knowledge._atomic(db):
        db.execute('INSERT INTO workspaces VALUES (?, ?, ?, ?, ?)', (identifier, name, name.casefold(), now, now))
    return identifier


def _get_workspace(db, identifier):
    return knowledge._get(db, 'SELECT id, name FROM workspaces WHERE id=?', (identifier,))


def rename_workspace(db, identifier, name, *, expected_name):
    name = _workspace_name(name)
    with _unique_workspace_name(), _write(db):
        if _get_workspace(db, identifier)['name'] != expected_name:
            raise WorkspaceConflict('O nome do workspace mudou. Recarregue a lista.')
        db.execute('UPDATE workspaces SET name=?, name_key=?, updated_at=? WHERE id=?',
                   (name, name.casefold(), knowledge._now(), identifier))
        return _get_workspace(db, identifier)


def delete_workspace(db, identifier, *, confirmation):
    with _write(db):
        if _get_workspace(db, identifier)['name'] != confirmation:
            raise WorkspaceConflict('Digite o nome atual do workspace para confirmar.')
        if db.execute('SELECT 1 FROM pages WHERE workspace_id=? LIMIT 1', (identifier,)).fetchone():
            raise WorkspaceConflict('O workspace possui páginas ativas ou na lixeira.')
        if db.execute('SELECT 1 FROM tags WHERE workspace_id=? LIMIT 1', (identifier,)).fetchone():
            raise WorkspaceConflict('O workspace possui tags cadastradas.')
        db.execute('DELETE FROM workspaces WHERE id=?', (identifier,))


def list_workspaces(db):
    return db.execute('SELECT id, name FROM workspaces ORDER BY name, id').fetchall()


def get_page(db, identifier):
    if knowledge._has_generation(db):
        return knowledge._get(db, '''
            SELECT p.*, d.title, d.content, d.status,
                   d.project_id, d.revision, g.generation
            FROM pages p
            JOIN documents d ON d.id=p.document_id
            JOIN document_generations g ON g.document_id=d.id
            WHERE p.document_id=?
        ''', (identifier,))

    return knowledge._get(db, '''SELECT p.*, d.title, d.content, d.status, d.project_id, d.revision
        FROM pages p JOIN documents d ON d.id=p.document_id WHERE p.document_id=?''', (identifier,))


def list_pages(db, workspace, *, trashed=False):
    return db.execute('''SELECT p.document_id, p.parent_id, p.position, d.title, d.status
        FROM pages p JOIN documents d ON d.id=p.document_id
        WHERE p.workspace_id=? AND d.status=? ORDER BY p.position, p.document_id''',
        (workspace, 'trashed' if trashed else 'active')).fetchall()


def _validate_parent(db, workspace, identifier, parent):
    if parent is None:
        return
    node = get_page(db, parent)
    if node['workspace_id'] != workspace or node['status'] != 'active':
        raise ValueError('Pai deve ser ativo e pertencer ao workspace.')
    seen = set()
    while node is not None:
        if node['document_id'] == identifier or node['document_id'] in seen:
            raise ValueError('Ciclo de páginas inválido.')
        seen.add(node['document_id'])
        node = get_page(db, node['parent_id']) if node['parent_id'] is not None else None


def _siblings(db, workspace, parent, excluded=None):
    return [row[0] for row in db.execute('''SELECT document_id FROM pages
        WHERE workspace_id=? AND parent_id IS ? AND document_id IS NOT ?
        ORDER BY position, document_id''', (workspace, parent, excluded))]


def _positions(db, ids):
    db.executemany('UPDATE pages SET position=? WHERE document_id=?',
                   ((position, identifier) for position, identifier in enumerate(ids)))


def create_page(db, workspace, title, content='', *, parent=None, project_id=None):
    with _write(db):
        if db.execute('SELECT 1 FROM workspaces WHERE id=?', (workspace,)).fetchone() is None:
            raise LookupError('Workspace não encontrado.')
        _validate_parent(db, workspace, None, parent)
        if project_id is not None and knowledge.get_project(db, project_id)['status'] != 'active':
            raise ValueError('Projeto arquivado.')
        document = knowledge.create_document(db, title, content, project_id)
        siblings = _siblings(db, workspace, parent, document['id'])
        db.execute('UPDATE pages SET workspace_id=?, parent_id=?, position=?, updated_at=? WHERE document_id=?',
                   (workspace, parent, len(siblings), knowledge._now(), document['id']))
        return get_page(db, document['id'])


def move_page(db, identifier, parent, position, *, expected_location=None, within_transaction=False):
    if type(position) is not int or position < 0:
        raise ValueError('Posição inválida.')
    with _write(db, within_transaction=within_transaction):
        page = get_page(db, identifier)
        if page['status'] != 'active':
            raise ValueError('Página na lixeira.')
        workspace, old_parent = page['workspace_id'], page['parent_id']
        if expected_location is not None and expected_location != (workspace, old_parent, page['position']):
            raise knowledge.RevisionConflict('Localização da página divergente.')
        _validate_parent(db, workspace, identifier, parent)
        target = _siblings(db, workspace, parent, identifier)
        if position > len(target):
            raise ValueError('Posição fora dos limites.')
        db.execute('UPDATE pages SET parent_id=?, updated_at=? WHERE document_id=?',
                   (parent, knowledge._now(), identifier))
        if old_parent != parent:
            _positions(db, _siblings(db, workspace, old_parent, identifier))
        target.insert(position, identifier)
        _positions(db, target)
        return get_page(db, identifier)


_SUBTREE = """WITH RECURSIVE subtree(id) AS (
    SELECT ?
    UNION
    SELECT p.document_id FROM pages p JOIN subtree ON p.parent_id=subtree.id
    WHERE p.workspace_id=?
) """


def transfer_page(db, identifier, destination, *, expected_location, within_transaction=False):
    """Move a subárvore para a raiz de outro workspace, preservando vínculos compatíveis."""
    with _write(db, within_transaction=within_transaction):
        page = get_page(db, identifier)
        source = page['workspace_id']
        if page['status'] != 'active' or (source, page['parent_id'], page['position']) != expected_location:
            raise WorkspaceConflict('A página mudou de localização ou foi enviada à lixeira. Recarregue a árvore.')
        if source == destination:
            raise WorkspaceConflict('Escolha outro workspace para transferir a página.')
        _get_workspace(db, destination)
        subtree = (identifier, source)
        if db.execute(_SUBTREE + 'SELECT 1 FROM page_tags WHERE page_id IN subtree LIMIT 1', subtree).fetchone():
            raise WorkspaceConflict('A subárvore possui tags do workspace de origem.')
        if db.execute(_SUBTREE + """
            SELECT 1 FROM page_references
            WHERE workspace_id=? AND (source_id IN subtree) <> (target_id IN subtree)
            LIMIT 1
        """, (*subtree, source)).fetchone():
            raise WorkspaceConflict('A subárvore possui referências ou backlinks para páginas que ficariam na origem.')

        destination_siblings = _siblings(db, destination, None)
        _positions(db, _siblings(db, source, page['parent_id'], identifier))
        _positions(db, destination_siblings)
        # As chaves compostas são verificadas no commit, após mover páginas e referências.
        db.execute('PRAGMA defer_foreign_keys=ON')
        db.execute(_SUBTREE + """
            UPDATE page_references SET workspace_id=?
            WHERE workspace_id=? AND source_id IN subtree
        """, (*subtree, destination, source))
        db.execute(_SUBTREE + """
            UPDATE pages SET workspace_id=?, updated_at=?,
                parent_id=CASE WHEN document_id=? THEN NULL ELSE parent_id END,
                position=CASE WHEN document_id=? THEN ? ELSE position END
            WHERE document_id IN subtree
        """, (*subtree, destination, knowledge._now(), identifier, identifier, len(destination_siblings)))
        return get_page(db, identifier)


def create_tag(db, workspace, name):
    knowledge._required(name, 'Tag')
    name = unicodedata.normalize('NFC', name.strip())
    identifier = str(uuid4())
    with knowledge._atomic(db):
        knowledge._reserve_write(db)
        if db.execute('SELECT 1 FROM workspaces WHERE id=?', (workspace,)).fetchone() is None:
            raise LookupError('Workspace não encontrado.')
        db.execute('INSERT INTO tags VALUES (?, ?, ?, ?)', (identifier, workspace, name, name.casefold()))
    return identifier


def link_tag(db, page_id, tag_id):
    with knowledge._atomic(db):
        knowledge._reserve_write(db)
        page = get_page(db, page_id)
        if page['status'] != 'active':
            raise ValueError('Página na lixeira.')
        if db.execute('SELECT 1 FROM tags WHERE id=?', (tag_id,)).fetchone() is None:
            raise LookupError('Tag não encontrada.')
        db.execute('INSERT INTO page_tags VALUES (?, ?, ?)', (page['workspace_id'], page_id, tag_id))


def unlink_tag(db, page_id, tag_id):
    with knowledge._atomic(db):
        if db.execute('DELETE FROM page_tags WHERE page_id=? AND tag_id=?', (page_id, tag_id)).rowcount != 1:
            raise LookupError('Tag não associada.')


def link_reference(db, source, target):
    with knowledge._atomic(db):
        knowledge._reserve_write(db)
        page = get_page(db, source)
        destination = get_page(db, target)
        if page['status'] != 'active' or destination['status'] != 'active':
            raise ValueError('Página na lixeira.')
        db.execute('INSERT INTO page_references VALUES (?, ?, ?)', (page['workspace_id'], source, target))


def unlink_reference(db, source, target):
    with knowledge._atomic(db):
        if db.execute('DELETE FROM page_references WHERE source_id=? AND target_id=?', (source, target)).rowcount != 1:
            raise LookupError('Referência não encontrada.')


def references(db, identifier, *, backlinks=False):
    column, linked = ('target_id', 'source_id') if backlinks else ('source_id', 'target_id')
    return db.execute(f'''SELECT d.id, d.title FROM page_references r
        JOIN documents d ON d.id=r.{linked}
        JOIN documents source ON source.id=r.{column}
        WHERE r.{column}=? AND d.status='active' AND source.status='active' ORDER BY d.title, d.id''', (identifier,)).fetchall()


def link_conversation(db, page, conversation):
    with knowledge._atomic(db):
        knowledge._reserve_write(db)
        if get_page(db, page)['status'] != 'active':
            raise ValueError('Página na lixeira.')
        if db.execute('SELECT 1 FROM conversations WHERE id=?', (conversation,)).fetchone() is None:
            raise LookupError('Conversa não encontrada.')
        if db.execute("PRAGMA user_version").fetchone()[0] == sv.FINAL_VERSION:
            db.execute("""INSERT INTO page_conversations
                (page_id, conversation_id, created_at, workspace_id)
                VALUES (?, ?, ?, (SELECT workspace_id FROM pages WHERE document_id=?))""",
                (page, conversation, knowledge._now(), page))
        else:
            db.execute('INSERT INTO page_conversations VALUES (?, ?, ?)', (page, conversation, knowledge._now()))


def unlink_conversation(db, page, conversation):
    with knowledge._atomic(db):
        if db.execute('DELETE FROM page_conversations WHERE page_id=? AND conversation_id=?', (page, conversation)).rowcount != 1:
            raise LookupError('Conversa não associada.')


def restore_page(db, identifier, expected_revision, *, parent=knowledge._UNSET, expected_generation=None, within_transaction=False):
    """Recupera página da lixeira, opcionalmente escolhendo um novo pai."""
    with _write(db, within_transaction=within_transaction):
        page = get_page(db, identifier)
        if page['status'] != 'trashed':
            raise ValueError('Página não está na lixeira.')

        if within_transaction:
            knowledge._check_revision(
                page, expected_revision, expected_generation
            )

        destination = page['parent_id'] if parent is knowledge._UNSET else parent
        _validate_parent(db, page['workspace_id'], identifier, destination)
        if destination != page['parent_id']:
            old_parent = page['parent_id']
            target = _siblings(db, page['workspace_id'], destination, identifier)
            db.execute('UPDATE pages SET parent_id=?, position=?, updated_at=? WHERE document_id=?',
                       (destination, len(target), knowledge._now(), identifier))
            _positions(db, _siblings(db, page['workspace_id'], old_parent, identifier))
        if within_transaction:
            expected_generation = get_page(
                db, identifier
            )['generation']

        knowledge.set_document_status(
            db, identifier, expected_revision, 'active',
            expected_generation=expected_generation
        )
        return get_page(db, identifier)


def list_tags(db, workspace, page=None):
    if page is None:
        return db.execute('SELECT id, name FROM tags WHERE workspace_id=? ORDER BY name_key, id',
                          (workspace,)).fetchall()
    return db.execute('''SELECT t.id, t.name FROM tags t JOIN page_tags pt ON pt.tag_id=t.id
        WHERE t.workspace_id=? AND pt.page_id=? ORDER BY t.name_key, t.id''', (workspace, page)).fetchall()


def pages_with_tag(db, workspace, tag):
    return db.execute('''SELECT d.id, d.title FROM page_tags pt
        JOIN pages p ON p.document_id=pt.page_id JOIN documents d ON d.id=p.document_id
        WHERE p.workspace_id=? AND pt.tag_id=? AND d.status='active' ORDER BY d.title, d.id''',
        (workspace, tag)).fetchall()


def conversations(db, page):
    return db.execute('''SELECT c.id, c.title FROM page_conversations pc
        JOIN conversations c ON c.id=pc.conversation_id
        JOIN documents d ON d.id=pc.page_id
        WHERE pc.page_id=? AND d.status='active' ORDER BY c.title, c.id''', (page,)).fetchall()
