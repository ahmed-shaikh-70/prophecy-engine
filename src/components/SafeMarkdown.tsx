import React from 'react';
import { sanitizeHttpUrl } from '../utils/sanitizeUrl';

interface SafeMarkdownProps {
  content: string;
  className?: string;
}

const INLINE_TOKEN_SOURCE =
  /`([^`]+)`|\[([^\]]+)\]\(\s*((?:[^()]|\([^()]*\))*)\s*\)|\*\*([^*]+?)\*\*|\*(\S(?:[^*]*?\S)?)\*/.source;

function renderInline(text: string, keyPrefix: string, depth = 0): React.ReactNode[] {
  if (depth > 8) {
    return [text];
  }
  const nodes: React.ReactNode[] = [];
  const tokenRe = new RegExp(INLINE_TOKEN_SOURCE, 'g');
  let lastIndex = 0;
  let tokenIdx = 0;

  let match: RegExpExecArray | null;

  while ((match = tokenRe.exec(text)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(text.slice(lastIndex, match.index));
    }

    const key = `${keyPrefix}-${tokenIdx++}`;
    const [, codeText, linkLabel, linkUrl, boldText, italicText] = match;

    if (codeText !== undefined) {
      nodes.push(
        <code
          key={key}
          className="px-1.5 py-0.5 rounded bg-stone-950 border border-stone-800 text-amber-300 font-mono text-[0.85em]"
        >
          {codeText}
        </code>
      );
    } else if (linkLabel !== undefined) {
      const safeHref = sanitizeHttpUrl(linkUrl);
      if (safeHref) {
        nodes.push(
          <a
            key={key}
            href={safeHref}
            target="_blank"
            rel="noopener noreferrer"
            className="text-amber-300 hover:text-amber-200 underline decoration-amber-600/70 underline-offset-2 transition-colors"
          >
            {renderInline(linkLabel, `${key}-lnk`, depth + 1)}
          </a>
        );
      } else {
        nodes.push(
          <span key={key} className="text-stone-300">
            {renderInline(linkLabel, `${key}-txt`, depth + 1)}
          </span>
        );
      }
    } else if (boldText !== undefined) {
      nodes.push(
        <strong key={key} className="font-semibold text-stone-100">
          {renderInline(boldText, `${key}-b`, depth + 1)}
        </strong>
      );
    } else if (italicText !== undefined) {
      nodes.push(
        <em key={key} className="italic text-stone-200">
          {renderInline(italicText, `${key}-i`, depth + 1)}
        </em>
      );
    }

    lastIndex = match.index + match[0].length;
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex));
  }

  return nodes;
}

const HEADING_RE = /^(#{1,3})\s+(.+)$/;
const BLOCKQUOTE_RE = /^\s*>\s?(.*)$/;
const UNORDERED_LIST_RE = /^\s*[-*]\s+(.+)$/;
const ORDERED_LIST_RE = /^\s*\d+\.\s+(.+)$/;

function isBlockBoundary(line: string): boolean {
  return (
    line.trim() === '' ||
    line.trim().startsWith('```') ||
    HEADING_RE.test(line) ||
    BLOCKQUOTE_RE.test(line) ||
    UNORDERED_LIST_RE.test(line) ||
    ORDERED_LIST_RE.test(line)
  );
}

/**
 * Pure-React lightweight Markdown renderer without dangerouslySetInnerHTML.
 * Supports #, ##, ### headings, blockquotes, ordered/unordered lists, code, bold, italic, and sanitized http(s) links.
 */
export const SafeMarkdown: React.FC<SafeMarkdownProps> = ({ content, className }) => {
  const lines = (content || '').replace(/\r\n?/g, '\n').split('\n');
  const blocks: React.ReactNode[] = [];
  let i = 0;
  let blockIdx = 0;

  while (i < lines.length) {
    const line = lines[i];

    if (line.trim() === '') {
      i += 1;
      continue;
    }

    if (line.trim().startsWith('```')) {
      const codeLines: string[] = [];
      i += 1;
      while (i < lines.length && !lines[i].trim().startsWith('```')) {
        codeLines.push(lines[i]);
        i += 1;
      }
      if (i < lines.length && lines[i].trim().startsWith('```')) {
        i += 1;
      }
      blocks.push(
        <pre
          key={`code-${blockIdx++}`}
          className="p-3 rounded-lg bg-stone-950 border border-stone-800 text-xs font-mono text-stone-200 overflow-x-auto"
        >
          <code>{codeLines.join('\n')}</code>
        </pre>
      );
      continue;
    }

    const headingMatch = HEADING_RE.exec(line);
    if (headingMatch) {
      const level = headingMatch[1].length;
      const text = headingMatch[2].trim();
      const key = `h-${blockIdx++}`;
      if (level === 1) {
        blocks.push(
          <h1 key={key} className="font-serif font-bold text-lg sm:text-xl text-stone-100 mt-2">
            {renderInline(text, key)}
          </h1>
        );
      } else if (level === 2) {
        blocks.push(
          <h2 key={key} className="font-serif font-bold text-base sm:text-lg text-amber-200 mt-2">
            {renderInline(text, key)}
          </h2>
        );
      } else {
        blocks.push(
          <h3 key={key} className="font-serif font-bold text-sm sm:text-base text-amber-300 mt-1.5">
            {renderInline(text, key)}
          </h3>
        );
      }
      i += 1;
      continue;
    }

    if (BLOCKQUOTE_RE.test(line)) {
      const quoteLines: string[] = [];
      while (i < lines.length) {
        const bq = BLOCKQUOTE_RE.exec(lines[i]);
        if (!bq) break;
        quoteLines.push(bq[1]);
        i += 1;
      }
      const key = `bq-${blockIdx++}`;
      blocks.push(
        <blockquote
          key={key}
          className="border-l-2 border-amber-600/70 pl-3 py-1 text-stone-300 italic space-y-1 bg-stone-950/40 rounded-r"
        >
          {quoteLines.map((qLine, qIdx) => (
            <p key={`${key}-${qIdx}`} className="leading-relaxed">
              {renderInline(qLine, `${key}-${qIdx}`)}
            </p>
          ))}
        </blockquote>
      );
      continue;
    }

    if (UNORDERED_LIST_RE.test(line)) {
      const items: string[] = [];
      while (i < lines.length) {
        const ul = UNORDERED_LIST_RE.exec(lines[i]);
        if (!ul) break;
        items.push(ul[1]);
        i += 1;
      }
      const key = `ul-${blockIdx++}`;
      blocks.push(
        <ul key={key} className="list-disc pl-5 space-y-1 text-stone-200">
          {items.map((item, itemIdx) => (
            <li key={`${key}-${itemIdx}`} className="leading-relaxed">
              {renderInline(item, `${key}-${itemIdx}`)}
            </li>
          ))}
        </ul>
      );
      continue;
    }

    if (ORDERED_LIST_RE.test(line)) {
      const items: string[] = [];
      while (i < lines.length) {
        const ol = ORDERED_LIST_RE.exec(lines[i]);
        if (!ol) break;
        items.push(ol[1]);
        i += 1;
      }
      const key = `ol-${blockIdx++}`;
      blocks.push(
        <ol key={key} className="list-decimal pl-5 space-y-1 text-stone-200">
          {items.map((item, itemIdx) => (
            <li key={`${key}-${itemIdx}`} className="leading-relaxed">
              {renderInline(item, `${key}-${itemIdx}`)}
            </li>
          ))}
        </ol>
      );
      continue;
    }

    const paraLines: string[] = [];
    while (i < lines.length && !isBlockBoundary(lines[i])) {
      paraLines.push(lines[i]);
      i += 1;
    }
    const key = `p-${blockIdx++}`;
    blocks.push(
      <p key={key} className="leading-relaxed break-words">
        {paraLines.map((pLine, pIdx) => (
          <React.Fragment key={`${key}-${pIdx}`}>
            {pIdx > 0 && <br />}
            {renderInline(pLine, `${key}-${pIdx}`)}
          </React.Fragment>
        ))}
      </p>
    );
  }

  return (
    <div className={className ? `space-y-2.5 ${className}` : 'space-y-2.5'}>
      {blocks}
    </div>
  );
};

export default SafeMarkdown;
