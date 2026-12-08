import Markdown from 'react-markdown'
import remarkGfm from 'remark-gfm'

export default function KnowledgeMarkdown({ content, className = '' }: {
  content: string
  className?: string
}) {
  return (
    <div className={`markdown-content ${className}`}>
      <Markdown
        remarkPlugins={[remarkGfm]}
        skipHtml
        components={{
          img: ({ alt }) => <span>[Imagem: {alt || 'anexo'}]</span>,
          a: ({ children }) => <span className="markdown-link">{children}</span>,
          table: ({ children }) => (
            <div className="markdown-table-scroll" role="region" aria-label="Tabela Markdown" tabIndex={0}>
              <table>{children}</table>
            </div>
          ),
        }}
      >
        {content || '_Página sem conteúdo._'}
      </Markdown>
    </div>
  )
}
