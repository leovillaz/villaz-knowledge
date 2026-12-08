"""Validação CP-UI-03 em Chromium, com Vite, Uvicorn e SQLite temporários."""

import argparse
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
from contextlib import ExitStack
from pathlib import Path
from urllib.error import URLError
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
PYTHON = sys.executable
PASSWORD = "senha-browser-sintetica"
SEED = """
from contextlib import closing
from pathlib import Path
from villaz_knowledge import core, knowledge
from villaz_knowledge.auth import provision
from villaz_knowledge.storage import open_database

with closing(open_database(Path("knowledge.sqlite3"))) as db:
    workspace = core.list_workspaces(db)[0][0]
    page = core.create_page(db, workspace, "Página sintética", "Alfa um\\nBeta dois")
    core.create_page(db, workspace, "Página móvel", "Marcador catavento")
    active = knowledge.create_project(db, "Zeta ativo")
    archived = knowledge.create_project(db, "Alfa arquivado")
    knowledge.set_project_status(db, archived["id"], "archived")
    with db:
        db.executemany("INSERT INTO conversations VALUES (?, ?, ?, ?, ?, '{}')", [
            ("match", "Café sintético", 1, 100, "root"),
            ("linked", "Café já vinculado", 1, 101, "root"),
            *[(f"filler-{i}", f"Conversa {i:02}", 1, i, None) for i in range(51)],
        ])
        db.executemany("INSERT INTO message_nodes VALUES (?, 'root', NULL, 0, 'user', 'text', ?)", [
            ("match", "A maçã traz alegria."),
            ("linked", "A maçã já está vinculada."),
        ])
    core.link_conversation(db, page["document_id"], "linked")
    knowledge.link_conversation_project(db, "linked", active["id"])
provision(Path.cwd() / "auth.sqlite3", PASSWORD)
"""
VITE = """
import {createServer} from 'vite'
const [root, port, api] = process.argv.slice(1)
const server = await createServer({
  root, configFile: false,
  server: {host: '127.0.0.1', port: Number(port), strictPort: true, proxy: {'/api': {target: api}}}
})
await server.listen()
"""


def port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def start(stack, command, cwd, env, log):
    with log.open("w") as output:
        process = subprocess.Popen(command, cwd=cwd, env=env, stdout=output, stderr=subprocess.STDOUT)

    def stop():
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()

    stack.callback(stop)
    return process


def wait_for(url, process, log):
    for _ in range(100):
        if process.poll() is not None:
            break
        try:
            with urlopen(url, timeout=1):
                return
        except (URLError, TimeoutError):
            time.sleep(0.1)
    raise RuntimeError(f"Serviço temporário indisponível em {url}\n{log.read_text()}")


def archive(revision, path, directory):
    directory.mkdir()
    data = subprocess.check_output(["git", "archive", revision, path], cwd=ROOT)
    subprocess.run(["tar", "-xf", "-", "-C", directory], input=data, check=True)


def services(stack, mode):
    directory = Path(stack.enter_context(tempfile.TemporaryDirectory(prefix="villaz-browser-")))
    python_path = ROOT / "src"
    frontend = ROOT / "frontend"
    if mode != "fixed":
        archive("12d765f", "src", directory / "legacy")
        python_path = directory / "legacy/src"
    if mode == "baseline":
        archive("b8c1eb0", "frontend", directory / "baseline")
        frontend = directory / "baseline/frontend"
        (frontend / "node_modules").symlink_to(ROOT / "frontend/node_modules", target_is_directory=True)
    web_port, api_port = port(), port()
    while api_port == web_port:
        api_port = port()
    origin = f"http://127.0.0.1:{web_port}"
    upstream = f"http://127.0.0.1:{api_port}"
    env = os.environ | {
        "PYTHONPATH": str(python_path),
        "VILLAZ_ENV": "dev",
        "VILLAZ_DATABASE": str(directory / "knowledge.sqlite3"),
        "VILLAZ_AUTH_DATABASE": str(directory / "auth.sqlite3"),
        "VILLAZ_AUTH_ORIGIN": origin,
        "VILLAZ_AUTH_ALLOW_HTTP": "1",
        "VILLAZ_AUTH_IDLE_SECONDS": "0",
    }
    subprocess.run([PYTHON, "-c", f"PASSWORD = {PASSWORD!r}\n" + SEED], cwd=directory, env=env, check=True)
    api = """
from pathlib import Path
import sys
import uvicorn
from villaz_knowledge.api import write
write.DEV_ROOT = Path.cwd()
uvicorn.run('villaz_knowledge.api.main:app', host='127.0.0.1', port=int(sys.argv[1]),
            access_log=False, proxy_headers=False)
"""
    api_log, web_log = directory / "api.log", directory / "vite.log"
    start(stack, [PYTHON, "-c", api, str(api_port)], directory, env, api_log)
    web = start(stack, ["node", "--input-type=module", "-e", VITE, str(frontend), str(web_port), upstream],
                ROOT / "frontend", env, web_log)
    wait_for(origin + "/api/v1/health", web, web_log)
    return origin


def login(page, origin, mode):
    page.goto(origin)
    page.get_by_label("Senha", exact=True).fill(PASSWORD)
    page.get_by_role("button", name="Entrar").click()
    if mode != "baseline":
        open_page(page, "Página sintética")
    expect(page.get_by_role("heading", name="Página sintética")).to_be_visible()


def open_page(page, title):
    page.get_by_role("navigation", name="Árvore de páginas").get_by_role(
        "button", name=title, exact=True
    ).click()


def search(page, term):
    field = page.get_by_role("textbox", name="Pesquisar conversas")
    field.fill(term)
    field.press("Enter")


def menu(scope, label, action):
    trigger = scope.get_by_role("button", name=label)
    trigger.click()
    trigger.page.get_by_role("menuitem", name=action, exact=True).click()


def legacy(page, mode):
    page.get_by_role("button", name="Conversas", exact=True).click()
    search(page, "ZZZ sem resultados")
    if mode == "guard":
        expect(page.get_by_role("alert").filter(has_text="Pesquisa incompatível")).to_be_visible()
    else:
        expect(page.get_by_role("button", name="Café sintético", exact=True)).to_be_visible()
    page.get_by_label("Campo da pesquisa de conversas").select_option("content")
    with page.expect_response(lambda response: "/conversations/search?" in response.url) as info:
        search(page, "maçã")
    assert isinstance(info.value.json(), list)
    if mode == "guard":
        expect(page.get_by_role("alert").filter(has_text="Pesquisa incompatível")).to_be_visible()
    else:
        expect(page.get_by_text("Nenhum resultado encontrado.")).to_be_visible()
    page.get_by_role("button", name="Projetos", exact=True).click()
    page.get_by_role("button", name="Zeta ativo", exact=False).filter(has_text="Zeta ativo").click()
    picker = page.get_by_role("combobox", name="Conversa para associar")
    search(page, "ZZZ sem resultados")
    if mode == "guard":
        expect(page.get_by_role("alert").filter(has_text="Pesquisa incompatível")).to_be_visible()
    else:
        expect(picker.get_by_role("option", name="Café já vinculado")).to_have_count(1)
        page.get_by_role("button", name="Páginas", exact=True).click()
        page.get_by_role("button", name="Gerenciar", exact=True).click()
        page.get_by_role("dialog").get_by_role("button", name="Fontes", exact=True).click()
        search(page, "ZZZ sem resultados")
        expect(page.get_by_role("combobox", name="Conversa para vincular")
               .get_by_role("option", name="Café já vinculado")).to_have_count(1)


def fixed_search(page):
    page.get_by_role("button", name="Conversas", exact=True).click()
    expect(page.get_by_text("1–50 de 53")).to_be_visible()
    page.get_by_role("button", name="Próxima").click()
    expect(page.get_by_text("51–53 de 53")).to_be_visible()
    search(page, " cafe sin ")
    expect(page.get_by_role("button", name="Café sintético", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Café já vinculado", exact=True)).to_have_count(0)
    page.get_by_label("Campo da pesquisa de conversas").select_option("content")
    search(page, "maçã")
    expect(page.get_by_text("A maçã traz alegria.")).to_be_visible()
    page.get_by_text("A maçã traz alegria.").click()
    expect(page.get_by_role("article").filter(has_text="A maçã traz alegria.")).to_have_attribute("aria-current", "true")
    search(page, '"')
    expect(page.get_by_role("alert")).to_contain_text("Consulta de pesquisa inválida.")
    search(page, "  ")
    expect(page.get_by_text("1–50 de 53")).to_be_visible()

    menu(page.locator(".conversation-entry"), "Ações da conversa Café sintético", "Associar a projeto")
    modal = page.get_by_role("dialog")
    expect(modal.get_by_role("option", name="Alfa arquivado")).to_have_count(0)
    modal.get_by_label("Projeto", exact=True).select_option(label="Zeta ativo")
    modal.get_by_role("button", name="Associar a projeto").click()
    expect(page.get_by_text("Conversa vinculada.")).to_be_visible()
    expect(page.locator(".conversation-grid .tag").get_by_text("Zeta ativo")).to_be_visible()
    menu(page.locator(".conversation-entry"), "Ações da conversa Café sintético", "Vincular a página")
    modal.get_by_label("Workspace", exact=True).select_option(label="Principal")
    modal.get_by_label("Página", exact=True).select_option(label="Página móvel")
    modal.get_by_role("button", name="Vincular a página").click()
    expect(modal).to_have_count(0)

    page.get_by_role("button", name="Projetos", exact=True).click()
    expect(page.locator(".project-card strong")).to_have_text(["Zeta ativo", "Alfa arquivado"])
    expect(page.locator(".archived-project")).to_contain_text("ARQUIVADO")
    menu(page, "Ações do projeto Zeta ativo", "Gerenciar associações")
    expect(page.get_by_role("heading", name="Páginas associadas")).to_be_focused()
    search(page, "Conversa 42")
    expect(page.get_by_role("combobox", name="Conversa para associar")
           .get_by_role("option", name="Conversa 42")).to_have_count(1)
    search(page, "Café")
    expect(page.get_by_text("Nenhum resultado encontrado.")).to_be_visible()
    page.once("dialog", lambda confirm: confirm.accept())
    menu(page, "Ações do projeto Alfa arquivado", "Reativar")
    expect(page.get_by_role("menuitem", name="Reativar")).to_have_count(0)
    expect(page.locator(".project-card strong")).to_have_text(["Alfa arquivado", "Zeta ativo"])

    page.get_by_role("button", name="Início", exact=True).click()
    open_page(page, "Página sintética")
    menu(page.locator(".page-header"), "Ações da página Página sintética", "Gerenciar conversas de origem")
    search(page, "Café")
    picker = page.get_by_role("combobox", name="Conversa para vincular")
    expect(picker.get_by_role("option", name="Café sintético")).to_have_count(1)
    expect(picker.get_by_role("option", name="Café já vinculado")).to_have_count(0)
    page.get_by_label("Campo da pesquisa de conversas").select_option("content")
    search(page, "maçã")
    expect(picker.get_by_role("option", name="Café sintético")).to_have_count(1)
    page.keyboard.press("Escape")
    expect(page.get_by_role("dialog")).to_have_count(0)


def fixed_editor_and_tags(page):
    header = page.locator(".page-header")
    menu(header, "Ações da página Página sintética", "Editar")
    editor = page.get_by_label("Conteúdo Markdown")
    editor.evaluate("(input) => { input.focus(); input.setSelectionRange(2, 13, 'backward') }")
    page.get_by_role("button", name="Lista", exact=True).click()
    expect(editor).to_have_value("- Alfa um\n- Beta dois")
    expect(editor).to_be_focused()
    assert editor.evaluate("(e) => e.value.slice(e.selectionStart, e.selectionEnd)") == "fa um\n- Beta "
    page.get_by_role("button", name="Tarefas", exact=True).click()
    expect(editor).to_have_value("- [ ] Alfa um\n- [ ] Beta dois")
    expect(page.locator(".editor-preview input[type=checkbox]")).to_have_count(2)
    page.get_by_role("button", name="Salvar", exact=True).click()

    menu(header, "Ações da página Página sintética", "Gerenciar tags")
    modal = page.get_by_role("dialog")
    modal.get_by_label("Nome da tag").fill("Sintética")
    modal.get_by_role("button", name="Criar tag").click()
    expect(modal.get_by_role("status")).to_have_text("Tag criada.")
    modal.get_by_label("Tag disponível").select_option(label="Sintética")
    modal.get_by_role("button", name="Associar tag").click()
    expect(modal.get_by_role("status")).to_have_text("Tag associada.")
    expect(header.get_by_text("# Sintética")).to_be_visible()
    modal.get_by_role("button", name="Remover tag Sintética").click()
    expect(modal.get_by_role("status")).to_have_text("Associação removida.")
    expect(modal.get_by_role("option", name="Sintética")).to_have_count(1)
    expect(header.get_by_text("# Sintética")).to_have_count(0)
    modal.get_by_role("button", name="Fechar", exact=True).click()
    expect(page.get_by_label("Filtrar páginas por tag").get_by_role("option", name="Sintética")).to_have_count(1)

    menu(header, "Ações da página Página sintética", "Histórico de revisões")
    modal.get_by_role("button", name="Visualizar revisão 1").click()
    expect(page.get_by_text("VISUALIZAÇÃO DA REVISÃO 1")).to_be_visible()
    expect(page.get_by_text("KNOWLEDGE NODE // REV 2")).to_be_visible()
    bar = page.locator(".revision-preview-heading")
    title = bar.get_by_text("VISUALIZAÇÃO DA REVISÃO 1")
    cancel = bar.get_by_role("button", name="Cancelar")
    restore = bar.get_by_role("button", name="Restaurar revisão")
    assert abs(title.bounding_box()["y"] - cancel.bounding_box()["y"]) < cancel.bounding_box()["height"]
    assert abs(cancel.bounding_box()["y"] - restore.bounding_box()["y"]) < 1

    viewport = page.viewport_size
    page.set_viewport_size({"width": 390, "height": 730})
    expect(cancel).to_be_visible()
    expect(restore).to_be_visible()
    assert cancel.bounding_box()["y"] >= title.bounding_box()["y"] + title.bounding_box()["height"]
    cancel.click()
    expect(page.get_by_text("KNOWLEDGE NODE // REV 2")).to_be_visible()
    expect(page.locator(".document-panel input[type=checkbox]")).to_have_count(2)
    page.set_viewport_size(viewport)

    page.get_by_role("button", name="Revisão 1", exact=True).click()
    confirmations = []

    def confirm_restore(dialog):
        confirmations.append(dialog.message)
        dialog.accept()

    page.once("dialog", confirm_restore)
    restore.click()
    assert "A revisão 2 será excluída definitivamente." in confirmations[0]
    expect(page.get_by_text("KNOWLEDGE NODE // REV 1")).to_be_visible()
    expect(page.get_by_role("button", name="Revisão 1 ATUAL")).to_be_visible()
    expect(page.get_by_role("button", name="Revisão 2", exact=True)).to_have_count(0)
    expect(bar).to_have_count(0)
    expect(page.locator(".document-panel input[type=checkbox]")).to_have_count(0)


    # A restauracao deve persistir apos recarregar.
    page.reload()
    open_page(page, "Página sintética")

    expect(page.get_by_role(
        "heading", name="Página sintética"
    )).to_be_visible()

    expect(page.get_by_text(
        "KNOWLEDGE NODE // REV 1"
    )).to_be_visible()

    expect(page.get_by_role(
        "button", name="Revisão 1 ATUAL"
    )).to_be_visible()

    expect(page.get_by_role(
        "button", name="Revisão 2", exact=True
    )).to_have_count(0)

    # A proxima edicao deve recriar a revisao 2, nao a 3.
    page.get_by_role(
        "button", name="Editar página"
    ).click()

    page.get_by_label("Conteúdo Markdown").fill(
        "Conteúdo criado após a restauração."
    )

    page.get_by_role(
        "button", name="Salvar", exact=True
    ).click()

    expect(page.get_by_text(
        "KNOWLEDGE NODE // REV 2"
    )).to_be_visible()

    expect(page.get_by_role(
        "button", name="Revisão 2 ATUAL"
    )).to_be_visible()

    expect(page.get_by_role(
        "button", name="Revisão 3", exact=True
    )).to_have_count(0)


def fixed_trash(page):
    modal = page.get_by_role("dialog")

    # Acesso permanente com paginas ativas.
    page.get_by_role(
        "button", name="Lixeira", exact=True
    ).click()

    expect(modal.get_by_text(
        "Lixeira vazia."
    )).to_be_visible()

    page.keyboard.press("Escape")

    # Exclusao da pagina atual.
    menu(
        page.locator(".page-header"),
        "Ações da página Página sintética",
        "Enviar à lixeira",
    )

    page.once("dialog", lambda confirm: confirm.accept())

    modal.get_by_role(
        "button", name="Enviar página atual à lixeira"
    ).click()

    expect(modal).to_have_count(0)

    expect(page.get_by_role(
        "heading", name="Página móvel"
    )).to_be_visible()

    # Recuperacao pelo novo acesso permanente.
    page.get_by_role(
        "button", name="Lixeira", exact=True
    ).click()

    expect(modal.get_by_text(
        "Página sintética", exact=True
    )).to_be_visible()

    page.once("dialog", lambda confirm: confirm.accept())

    modal.get_by_role(
        "button", name="Recuperar", exact=True
    ).click()

    expect(modal).to_have_count(0)

    expect(page.get_by_role(
        "heading", name="Página sintética"
    )).to_be_visible()

    expect(page.get_by_text(
        "Café já vinculado", exact=True
    )).to_be_visible()

    page.get_by_role(
        "button", name="Lixeira", exact=True
    ).click()

    expect(modal.get_by_text(
        "Lixeira vazia."
    )).to_be_visible()

    page.keyboard.press("Escape")


def fixed_workspaces(page):
    nav = page.get_by_role("complementary", name="Navegação do Notebook")
    page.get_by_role("button", name="Criar workspace").click()
    modal = page.get_by_role("dialog")
    modal.get_by_label("Nome do workspace").fill("Destino")
    modal.get_by_role("button", name="Criar workspace").click()
    expect(page.get_by_role("heading", name="Destino")).to_be_visible()
    page.get_by_role("main").get_by_role("button", name="Mover página existente").click()
    modal.get_by_label("Workspace de origem").select_option(label="Principal")
    modal.get_by_label("Página a mover").select_option(label="Página móvel")
    modal.get_by_role("button", name="Mover página existente").click()
    expect(page.get_by_role("heading", name="Página móvel")).to_be_visible()
    expect(page.get_by_text("Marcador catavento")).to_be_visible()
    expect(page.get_by_text("Café sintético", exact=True)).to_be_visible()

    menu(page, "Ações do workspace Destino", "Renomear")
    modal.get_by_label("Novo nome").fill("Destino renomeado")
    modal.get_by_role("button", name="Renomear workspace").click()
    expect(nav.get_by_role("combobox", name="Workspace")
           .locator("option:checked")).to_have_text("Destino renomeado")
    expect(page.locator(".breadcrumbs")).to_contain_text("Destino renomeado")
    menu(page, "Ações do workspace Destino renomeado", "Excluir workspace vazio")
    expect(modal.get_by_role("button", name="Excluir workspace vazio")).to_be_disabled()
    modal.get_by_label("Digite o nome do workspace para confirmar").fill("Destino renomeado")
    modal.get_by_role("button", name="Excluir workspace vazio").click()
    expect(modal.get_by_role("alert")).to_contain_text("páginas ativas ou na lixeira")
    page.keyboard.press("Escape")

    page.set_viewport_size({"width": 390, "height": 730})
    page.get_by_role("button", name="Alternar navegação").click()
    trigger = nav.get_by_role("button", name="Ações do workspace Destino renomeado")
    trigger.focus()
    trigger.press("ArrowDown")
    expect(page.get_by_role("menuitem", name="Renomear")).to_be_focused()
    page.keyboard.press("End")
    expect(page.get_by_role("menuitem", name="Excluir workspace vazio")).to_be_focused()
    page.keyboard.press("Escape")
    expect(trigger).to_be_focused()
    expect(page.get_by_role("menu")).to_have_count(0)
    menu(page, "Ações do workspace Destino renomeado", "Abrir lixeira")
    expect(modal.get_by_text("Lixeira vazia.")).to_be_visible()
    page.keyboard.press("Escape")

    page.get_by_role("button", name="Alternar navegação").click()
    page.get_by_role("button", name="Criar workspace", exact=True).click()
    modal.get_by_label("Nome do workspace").fill("Vazio")
    modal.get_by_role("button", name="Criar workspace").click()
    expect(page.get_by_role("heading", name="Vazio")).to_be_visible()
    page.get_by_role("main").get_by_role("button", name="Abrir lixeira").click()
    expect(modal.get_by_text("Lixeira vazia.")).to_be_visible()
    page.keyboard.press("Escape")
    page.get_by_role("button", name="Alternar navegação").click()
    menu(page, "Ações do workspace Vazio", "Excluir workspace vazio")
    modal.get_by_label("Digite o nome do workspace para confirmar").fill("Vazio")
    modal.get_by_role("button", name="Excluir workspace vazio").click()
    expect(modal).to_have_count(0)
    page.get_by_role("main").get_by_role("button", name="Página móvel", exact=True).click()
    expect(page.get_by_role("heading", name="Página móvel")).to_be_visible()


def run(browser, mode):
    with ExitStack() as stack:
        origin = services(stack, mode)
        context = browser.new_context()
        stack.callback(context.close)
        page = context.new_page()
        page.set_default_timeout(8000)
        page_errors = []
        page.on("pageerror", lambda error: page_errors.append(str(error)))
        login(page, origin, mode)
        if mode == "fixed":
            fixed_search(page)
            fixed_editor_and_tags(page)
            fixed_trash(page)
            fixed_workspaces(page)
            cookie, = context.cookies(origin)
            assert cookie["httpOnly"] and cookie["sameSite"] == "Strict" and cookie["expires"] > time.time() + 29 * 86400
        else:
            legacy(page, mode)
        assert not page_errors, json.dumps(page_errors)
    print(f"{mode}: Chromium aprovado", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("modes", nargs="*", default=["baseline", "guard", "fixed"])
    options = parser.parse_args()
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch()
        for scenario in options.modes:
            if scenario not in {"baseline", "guard", "fixed"}:
                parser.error(f"Cenário inválido: {scenario}")
            run(browser, scenario)
        browser.close()
