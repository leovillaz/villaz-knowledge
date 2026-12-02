"""Transformações locais para apresentação de Markdown sem imagens automáticas."""

import re


_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})([^\n]*)$")


def environment_label(value: str | None) -> tuple[str, str]:
    """Retorna somente rótulos e cores conhecidos, inclusive para valores inválidos."""
    return {
        "prd": ("PRD — Production", "green"),
        "stg": ("STG — Staging", "orange"),
        "dev": ("DEV — Development", "blue"),
    }.get(value or "", ("Ambiente não identificado", "gray"))


def _escape_images_outside_inline_code(line: str) -> str:
    parts = []
    cursor = 0
    while cursor < len(line):
        preceding = cursor - 1
        while preceding >= 0 and line[preceding] == "\\":
            preceding -= 1
        escaped = (cursor - preceding - 1) % 2 == 1
        if line[cursor] == "`" and not escaped:
            end = cursor
            while end < len(line) and line[end] == "`":
                end += 1
            marker = line[cursor:end]
            match = re.search(r"(?<!`)" + re.escape(marker) + r"(?!`)", line[end:])
            if match:
                closing = end + match.end()
                parts.append(line[cursor:closing])
                cursor = closing
                continue
        parts.append("&#33;" if line[cursor] == "!" else line[cursor])
        cursor += 1
    return "".join(parts)


def safe_markdown(text: str) -> str:
    """Impede a sintaxe de imagem fora de trechos de código sem alterar a origem."""
    output = []
    fence = None
    for line in text.splitlines(keepends=True):
        content = line.rstrip("\r\n")
        match = _FENCE.match(content)
        if fence:
            output.append(line)
            if match and match.group(1)[0] == fence[0] and len(match.group(1)) >= len(fence) and not match.group(2).strip():
                fence = None
        elif match and not (match.group(1)[0] == "`" and "`" in match.group(2)):
            fence = match.group(1)
            output.append(line)
        else:
            output.append(_escape_images_outside_inline_code(line))
    return "".join(output)
