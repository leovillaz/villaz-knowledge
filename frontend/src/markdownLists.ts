export function formatMarkdownList(content: string, start: number, end: number, task: boolean) {
  const lineStart = start === 0 ? 0 : content.lastIndexOf('\n', start - 1) + 1
  const nextBreak = content.indexOf('\n', end > start ? end - 1 : end)
  const lineEnd = nextBreak === -1 ? content.length : nextBreak
  const lines = content.slice(lineStart, lineEnd).split('\n')
  let position = lineStart
  let selectionStart = start
  let selectionEnd = end

  const formatted = lines.map(line => {
    const linePosition = position
    position += line.length + 1
    if (!line.trim()) return line

    const indent = line.match(/^[ \t]*/)![0]
    const body = line.slice(indent.length)
    const marker = body.match(/^(?:[-+*]|\d{1,9}[.)])[ \t]+/)?.[0] ?? ''
    const isTask = /^\[[ xX]\](?:[ \t]|$)/.test(body.slice(marker.length))
    if (marker && (!task || isTask)) return line

    const prefix = task ? '- [ ] ' : '- '
    const markerStart = linePosition + indent.length
    function translate(offset: number) {
      if (offset <= markerStart) return 0
      return prefix.length - Math.min(marker.length, offset - markerStart)
    }
    selectionStart += translate(start)
    selectionEnd += translate(end)
    return indent + prefix + body.slice(marker.length)
  }).join('\n')

  if (start === end && !formatted.trim()) {
    const template = task ? '- [ ] Tarefa' : '- Item'
    const insertion = lineEnd
    return {
      content: content.slice(0, insertion) + template + content.slice(insertion),
      start: insertion + template.indexOf(task ? 'Tarefa' : 'Item'),
      end: insertion + template.length,
    }
  }
  return {
    content: content.slice(0, lineStart) + formatted + content.slice(lineEnd),
    start: selectionStart,
    end: selectionEnd,
  }
}
