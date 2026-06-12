import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import rehypeHighlight from 'rehype-highlight'

type Props = {
  content: string
  className?: string
}

export function ChatMarkdown({ content, className }: Props) {
  if (!content.trim()) return null

  return (
    <div className={`chat-markdown${className ? ` ${className}` : ''}`}>
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        rehypePlugins={[rehypeHighlight]}
        components={{
          a: ({ href, children }) => (
            <a href={href} target="_blank" rel="noreferrer">
              {children}
            </a>
          ),
          pre: ({ children }) => <pre className="chat-code-block">{children}</pre>,
          code: ({ className: codeClass, children, ...rest }) => {
            const isBlock = codeClass?.includes('language-')
            if (isBlock) {
              return (
                <code className={codeClass} {...rest}>
                  {children}
                </code>
              )
            }
            return (
              <code className="chat-inline-code" {...rest}>
                {children}
              </code>
            )
          },
        }}
      >
        {content}
      </ReactMarkdown>
    </div>
  )
}
