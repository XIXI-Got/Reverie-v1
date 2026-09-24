import { memo, type ReactNode } from 'react'
import ReactMarkdown from 'react-markdown'
import remarkGfm from 'remark-gfm'
import remarkBreaks from 'remark-breaks'
import rehypeHighlight from 'rehype-highlight'

type Props = {
  content: string
  className?: string
}

// Stable across renders — recreating these on every parent keystroke was expensive.
const remarkPlugins = [remarkGfm, remarkBreaks]
const rehypePlugins = [rehypeHighlight]
const mdComponents = {
  a: ({ href, children }: { href?: string; children?: ReactNode }) => (
    <a href={href} target="_blank" rel="noreferrer">
      {children}
    </a>
  ),
  pre: ({ children }: { children?: ReactNode }) => (
    <pre className="chat-code-block">{children}</pre>
  ),
  code: ({
    className: codeClass,
    children,
    ...rest
  }: {
    className?: string
    children?: ReactNode
  }) => {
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
}

export const ChatMarkdown = memo(function ChatMarkdown({ content, className }: Props) {
  if (!content.trim()) return null

  return (
    <div className={`chat-markdown${className ? ` ${className}` : ''}`}>
      <ReactMarkdown
        remarkPlugins={remarkPlugins}
        rehypePlugins={rehypePlugins}
        components={mdComponents}
      >
        {content}
      </ReactMarkdown>
    </div>
  )
})
