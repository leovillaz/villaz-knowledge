"""Testes sintéticos de Markdown e navegação Streamlit."""

import os
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from villaz_knowledge.presentation import environment_label, safe_markdown
from villaz_knowledge.storage import open_database, save_conversation

try:
    from streamlit.testing.v1 import AppTest
except ImportError:
    AppTest = None


class TestMarkdown(unittest.TestCase):
    def test_environment_labels_validate_input(self):
        for value, expected in (("prd", ("PRD — Production", "green")),
                                ("stg", ("STG — Staging", "orange")),
                                ("dev", ("DEV — Development", "blue")),
                                (None, ("Ambiente não identificado", "gray")),
                                ("PRD", ("Ambiente não identificado", "gray")),
                                ("<script>", ("Ambiente não identificado", "gray"))):
            with self.subTest(value=value):
                self.assertEqual(environment_label(value), expected)

    def test_markdown_images_html_and_code(self):
        source = ('# Título\n\n**negrito** [link](https://example.invalid)\n'
                  '![imagem](https://example.invalid/x.png) ![ref][fig]\n'
                  '[fig]: https://example.invalid/x.png\n<img src="https://example.invalid/a">\n'
                  '`print("!")`\n```python\nprint("![imagem](url)!")\n```\n')
        result = safe_markdown(source)
        self.assertIn('&#33;[imagem](https://example.invalid/x.png)', result)
        self.assertIn('&#33;[ref][fig]', result)
        self.assertIn('**negrito**', result)
        self.assertIn('`print("!")`', result)
        self.assertIn('```python\nprint("![imagem](url)!")\n```', result)
        self.assertIn('<img src=', result)  # Streamlit recebe unsafe_allow_html=False.
        self.assertIn('![imagem]', source)

    def test_escaped_backtick_does_not_exempt_image(self):
        self.assertIn('&#33;[x]', safe_markdown('\\` ![x](https://example.invalid/x) `'))


@unittest.skipIf(AppTest is None, "Streamlit não instalado")
class TestNavigation(unittest.TestCase):
    def test_search_pagination_branch_and_state(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "synthetic.sqlite"
            nodes = [{"node_id": "0"}]
            for i in range(1, 26):
                nodes.append({"node_id": str(i), "parent_node_id": str(i - 1), "child_order": 0,
                              "role": "user" if i % 2 else "assistant", "content_type": "text",
                              "text_content": f"Mensagem {i}" + (" termounico **negrito** ![x](https://example.invalid/x)" if i == 22 else "")})
            nodes.append({"node_id": "alt", "parent_node_id": "0", "child_order": 1,
                          "role": "user", "content_type": "text", "text_content": "Ramo alternativo"})
            with closing(open_database(path)) as db:
                save_conversation(db, {"id": "c", "title": "Sintética", "current_node_id": "25", "raw": {}}, nodes)
            app_path = str(Path(__file__).resolve().parents[1] / "app.py")
            with patch.dict(os.environ, {"VILLAZ_DATABASE": str(path)}):
                app = AppTest.from_file(app_path).run()
                self.assertEqual(app.sidebar.radio[0].value, "Pesquisa")
                self.assertEqual([item.value for item in app.sidebar.text],
                                 ["Conversas", "Decisões"])
                self.assertTrue(any("EM BREVE" in item.value for item in app.sidebar.caption))
                self.assertEqual(len(app.sidebar.button), 0)
                app.text_input[0].set_value("termounico").run()
                self.assertEqual(len(app.exception), 0)
                app.button[0].click().run()
                self.assertEqual(len(app.exception), 0)
                self.assertEqual(len(app.get("chat_message")), 5)
                self.assertTrue(any("Página 2 de 2" in item.value for item in app.caption))
                self.assertTrue(any("&#33;[x]" in item.value for item in app.markdown))
                self.assertTrue(all(not item.proto.allow_html for item in app.markdown))
                self.assertTrue(any("Sintética" in item.value for item in app.text))
                app.button[1].click().run()
                self.assertTrue(any("Página 1 de 2" in item.value for item in app.caption))
                app.selectbox[0].select(1).run()
                self.assertTrue(any("Ramo alternativo" in item.value for item in app.markdown))
                self.assertEqual(app.text_input[0].value, "termounico")
                self.assertEqual(app.button[0].label, "Selecionado")
                app.text_input[0].set_value("Mensagem").run()
                self.assertTrue(any("Selecione um resultado" in item.value for item in app.caption))
                self.assertEqual(len(app.selectbox), 0)
                self.assertGreater(len(app.button), 1)
                app.button[0].click().run()
                first_node = app.session_state["node_id"]
                app.button[1].click().run()
                self.assertNotEqual(first_node, app.session_state["node_id"])
                self.assertEqual(app.button[1].label, "Selecionado")
                app.text_input[0].set_value("palavrainexistente").run()
                self.assertTrue(any("Selecione um resultado" in item.value for item in app.caption))
                self.assertEqual(len(app.selectbox), 0)
                self.assertEqual(len(app.exception), 0)


if __name__ == "__main__":
    unittest.main()
