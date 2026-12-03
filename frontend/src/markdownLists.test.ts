import { describe, expect, it } from 'vitest'
import { formatMarkdownList } from './markdownLists'

describe('formatação de listas Markdown', () => {
  it('marca as linhas selecionadas, preservando indentação, linhas vazias e a próxima linha', () => {
    const original = '\nRaiz\n  Filha\n \nOutra\nFora'
    const end = original.indexOf('Fora')
    const result = formatMarkdownList(original, 0, end, false)
    expect(result.content).toBe('\n- Raiz\n  - Filha\n \n- Outra\nFora')
    expect(result.start).toBe(0)
    expect(result.content.slice(result.start, result.end)).toBe('\n- Raiz\n  - Filha\n \n- Outra\n')
  })

  it('converte marcadores e mantém a tarefa concluída ao repetir a formatação', () => {
    const original = '+ Alfa\n  - [x] Beta\n3. Gama'
    const formatted = formatMarkdownList(original, 0, original.length, true)
    expect(formatted.content).toBe('- [ ] Alfa\n  - [x] Beta\n- [ ] Gama')
    expect(formatMarkdownList(formatted.content, formatted.start, formatted.end, true)).toEqual(formatted)
  })

  it('formata a linha inteira ao selecionar parte dela e mantém a seleção no texto original', () => {
    const result = formatMarkdownList('Primeira\nSegunda', 10, 13, false)
    expect(result.content).toBe('Primeira\n- Segunda')
    expect(result.content.slice(result.start, result.end)).toBe('egu')
  })

  it('insere o modelo numa linha vazia preservando a indentação', () => {
    const result = formatMarkdownList('Acima\n  \nAbaixo', 8, 8, true)
    expect(result.content).toBe('Acima\n  - [ ] Tarefa\nAbaixo')
    expect(result.content.slice(result.start, result.end)).toBe('Tarefa')
  })
})
