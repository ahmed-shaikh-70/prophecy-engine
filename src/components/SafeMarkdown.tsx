import React from 'react';
import { sanitizeHttpUrl } from '../utils/sanitizeUrl';

interface SafeMarkdownProps {
  content: string;
  className?: string;
  /** Optional handler invoked when an inline `[n]` citation chip is clicked. */
  onCitationClick?: (citationNumber: number) => void;
  /** Maximum valid 1-based citation index; numbers outside 1..citationCount stay plain text. */
  citationCount?: number;
  /** Optional anchor href prefix (e.g. `#source-`) so `[n]` renders as an in-page link. */
  citationHrefPrefix?: string;
}

export interface InlineTokenizeOptions {
  enableCitations?: boolean;
  citationCount?: number;
}

export type InlineToken =
  | { type: 'text'; text: string }
  | { type: 'code'; text: string }
  | { type: 'link'; label: string; url: string }
  | { type: 'citation'; index: number }
  | { type: 'bold'; content: string }
  | { type: 'italic'; content: string };

const WHITESPACE_RE = /\s/;
const WORD_CHAR_RE = /[\p{L}\p{N}_]/u;
const MAX_LINK_SCAN_LEN = 4096;

function isWhitespaceChar(ch: string | undefined): boolean {
  return ch !== undefined && WHITESPACE_RE.test(ch);
}

function isWordChar(ch: string | undefined): boolean {
  return ch !== undefined && WORD_CHAR_RE.test(ch);
}

function tryParseLinkAt(
  text: string,
  start: number,
  lastCloseParenIdx: number
): { label: string; url: string; endIndex: number } | null {
  const limit = Math.min(text.length, start + MAX_LINK_SCAN_LEN);
  let bracketDepth = 1;
  let closeBracketIdx = -1;

  for (let j = start + 1; j < limit; j++) {
    const ch = text[j];
    if (ch === '\\' && j + 1 < limit) {
      j += 1;
      continue;
    }
    if (ch === '\n' || ch === '\r') {
      return null;
    }
    if (ch === '[') {
      bracketDepth += 1;
    } else if (ch === ']') {
      bracketDepth -= 1;
      if (bracketDepth === 0) {
        closeBracketIdx = j;
        break;
      }
    }
  }

  if (
    closeBracketIdx <= start + 1 ||
    closeBracketIdx + 1 >= limit ||
    text[closeBracketIdx + 1] !== '('
  ) {
    return null;
  }

  const urlStart = closeBracketIdx + 2;
  if (lastCloseParenIdx < urlStart) {
    return null;
  }

  const urlLimit = Math.min(limit, lastCloseParenIdx + 1);
  let parenDepth = 1;

  for (let k = urlStart; k < urlLimit; k++) {
    const ch = text[k];
    if (ch === '\\' && k + 1 < urlLimit) {
      k += 1;
      continue;
    }
    if (ch === '\n' || ch === '\r') {
      return null;
    }
    if (ch === '(') {
      parenDepth += 1;
    } else if (ch === ')') {
      parenDepth -= 1;
      if (parenDepth === 0) {
        return {
          label: text.slice(start + 1, closeBracketIdx),
          url: text.slice(urlStart, k).trim(),
          endIndex: k + 1,
        };
      }
    }
  }

  return null;
}

function findClosingBold(text: string, openIdx: number): { closeIdx: number; exhausted: boolean } {
  if (openIdx + 2 >= text.length || isWhitespaceChar(text[openIdx + 2])) {
    return { closeIdx: -1, exhausted: false };
  }

  for (let k = openIdx + 2; k < text.length - 1; k++) {
    const ch = text[k];
    if (ch === '`') {
      const closeTick = text.indexOf('`', k + 1);
      if (closeTick !== -1) {
        k = closeTick;
      }
      continue;
    }
    if (ch === '*' && text[k + 1] === '*') {
      let runEnd = k + 1;
      while (runEnd + 1 < text.length && text[runEnd + 1] === '*') {
        runEnd += 1;
      }
      const closeStart = runEnd - 1;
      if (closeStart > openIdx + 2 && !isWhitespaceChar(text[closeStart - 1])) {
        return { closeIdx: closeStart, exhausted: false };
      }
      k = runEnd;
    }
  }

  return { closeIdx: -1, exhausted: true };
}

function canOpenItalic(text: string, openIdx: number): boolean {
  if (openIdx > 0 && text[openIdx - 1] === '*') return false;
  const nextChar = text[openIdx + 1];
  if (nextChar === undefined || nextChar === '*' || isWhitespaceChar(nextChar)) {
    return false;
  }
  const prevChar = openIdx > 0 ? text[openIdx - 1] : undefined;
  return !isWordChar(prevChar);
}

function canCloseItalic(text: string, closeIdx: number, openIdx: number): boolean {
  if (closeIdx <= openIdx + 1) return false;
  if (text[closeIdx - 1] === '*' || text[closeIdx + 1] === '*') return false;
  if (isWhitespaceChar(text[closeIdx - 1])) return false;
  const nextChar = closeIdx + 1 < text.length ? text[closeIdx + 1] : undefined;
  return !isWordChar(nextChar);
}

function findClosingItalic(text: string, openIdx: number): { closeIdx: number; exhausted: boolean } {
  for (let k = openIdx + 1; k < text.length; k++) {
    const ch = text[k];
    if (ch === '`') {
      const closeTick = text.indexOf('`', k + 1);
      if (closeTick !== -1) {
        k = closeTick;
      }
      continue;
    }
    if (ch === '*') {
      if (text[k + 1] === '*') {
        while (k + 1 < text.length && text[k + 1] === '*') {
          k += 1;
        }
        continue;
      }
      if (canCloseItalic(text, k, openIdx)) {
        return { closeIdx: k, exhausted: false };
      }
      // Unpaired single '*' (e.g., separate proto-form *word1 ... *word2) aborts this range
      return { closeIdx: -1, exhausted: false };
    }
  }
  return { closeIdx: -1, exhausted: true };
}

function tryParseCitationAt(
  text: string,
  start: number,
  citationCount?: number
): { index: number; endIndex: number } | null {
  let j = start + 1;
  let digits = 0;
  while (j < text.length && digits < 3) {
    const code = text.charCodeAt(j);
    if (code >= 48 && code <= 57) {
      digits += 1;
      j += 1;
    } else {
      break;
    }
  }
  if (digits === 0 || j >= text.length || text[j] !== ']') {
    return null;
  }
  if (j + 1 < text.length && text[j + 1] === '(') {
    return null;
  }
  const index = Number(text.slice(start + 1, j));
  if (!Number.isInteger(index) || index < 1) {
    return null;
  }
  if (citationCount !== undefined && index > citationCount) {
    return null;
  }
  return { index, endIndex: j + 1 };
}

/**
 * Linear O(n) inline Markdown tokenizer with zero backtracking regexes.
 * Protects Semitic/Indo-European proto-forms (*baʿl, *ʾil, *k-t-b) from false italic spans.
 */
export function tokenizeInlineMarkdown(
  text: string,
  options?: InlineTokenizeOptions
): InlineToken[] {
  const tokens: InlineToken[] = [];
  if (!text) return tokens;

  const enableCitations = Boolean(options?.enableCitations);
  const citationCount = options?.citationCount;
  const lastCloseParenIdx = text.lastIndexOf(')');
  let noBoldAfter = text.length;
  let noItalicAfter = text.length;
  let textStart = 0;
  let i = 0;

  const flushText = (endIdx: number) => {
    if (endIdx > textStart) {
      tokens.push({ type: 'text', text: text.slice(textStart, endIdx) });
    }
  };

  while (i < text.length) {
    const ch = text[i];

    if (ch === '`') {
      const closeTick = text.indexOf('`', i + 1);
      if (closeTick > i + 1) {
        flushText(i);
        tokens.push({ type: 'code', text: text.slice(i + 1, closeTick) });
        i = closeTick + 1;
        textStart = i;
        continue;
      }
      i += 1;
      continue;
    }

    if (ch === '[') {
      if (lastCloseParenIdx > i) {
        const link = tryParseLinkAt(text, i, lastCloseParenIdx);
        if (link) {
          flushText(i);
          tokens.push({ type: 'link', label: link.label, url: link.url });
          i = link.endIndex;
          textStart = i;
          continue;
        }
      }
      if (enableCitations) {
        const citation = tryParseCitationAt(text, i, citationCount);
        if (citation) {
          flushText(i);
          tokens.push({ type: 'citation', index: citation.index });
          i = citation.endIndex;
          textStart = i;
          continue;
        }
      }
      i += 1;
      continue;
    }

    if (ch === '*' && text[i + 1] === '*') {
      if (i < noBoldAfter) {
        const { closeIdx, exhausted } = findClosingBold(text, i);
        if (closeIdx !== -1) {
          flushText(i);
          tokens.push({ type: 'bold', content: text.slice(i + 2, closeIdx) });
          i = closeIdx + 2;
          textStart = i;
          continue;
        }
        if (exhausted) {
          noBoldAfter = i;
        }
      }
      i += 2;
      continue;
    }

    if (ch === '*' && i < noItalicAfter && canOpenItalic(text, i)) {
      const { closeIdx, exhausted } = findClosingItalic(text, i);
      if (closeIdx !== -1) {
        flushText(i);
        tokens.push({ type: 'italic', content: text.slice(i + 1, closeIdx) });
        i = closeIdx + 1;
        textStart = i;
        continue;
      }
      if (exhausted) {
        noItalicAfter = i;
      }
      i += 1;
      continue;
    }

    i += 1;
  }

  flushText(text.length);
  return tokens;
}

interface CitationRenderConfig {
  enableCitations: boolean;
  citationCount?: number;
  safeFragmentPrefix?: string;
  onCitationClick?: (citationNumber: number) => void;
}

function renderInline(
  text: string,
  keyPrefix: string,
  depth = 0,
  citationConfig?: CitationRenderConfig
): React.ReactNode[] {
  if (depth > 8 || !text) {
    return text ? [text] : [];
  }

  const tokens = tokenizeInlineMarkdown(
    text,
    citationConfig?.enableCitations
      ? { enableCitations: true, citationCount: citationConfig.citationCount }
      : undefined
  );
  const noNestedCitations: CitationRenderConfig | undefined = citationConfig
    ? { ...citationConfig, enableCitations: false }
    : undefined;

  return tokens.map((token, tokenIdx) => {
    const key = `${keyPrefix}-${tokenIdx}`;
    switch (token.type) {
      case 'text':
        return token.text;
      case 'code':
        return (
          <code
            key={key}
            className="px-1.5 py-0.5 rounded bg-stone-950 border border-stone-800 text-amber-300 font-mono text-[0.85em]"
          >
            {token.text}
          </code>
        );
      case 'citation': {
        const chipClass =
          'inline-flex items-center justify-center align-baseline mx-0.5 px-1.5 py-0.2 rounded bg-amber-950/70 hover:bg-amber-900/80 text-amber-300 hover:text-amber-200 border border-amber-700/60 font-mono text-[11px] font-semibold no-underline transition-colors cursor-pointer focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-amber-400';
        const prefix = citationConfig?.safeFragmentPrefix;
        const onClick = citationConfig?.onCitationClick;
        if (prefix) {
          return (
            <a
              key={key}
              href={`${prefix}${token.index}`}
              aria-label={`Jump to source ${token.index}`}
              onClick={(e) => {
                if (onClick) {
                  e.preventDefault();
                  onClick(token.index);
                }
              }}
              className={chipClass}
            >
              [{token.index}]
            </a>
          );
        }
        return (
          <button
            key={key}
            type="button"
            aria-label={`Jump to source ${token.index}`}
            onClick={() => onClick?.(token.index)}
            className={chipClass}
          >
            [{token.index}]
          </button>
        );
      }
      case 'link': {
        const safeHref = sanitizeHttpUrl(token.url);
        if (safeHref) {
          return (
            <a
              key={key}
              href={safeHref}
              target="_blank"
              rel="noopener noreferrer"
              className="text-amber-300 hover:text-amber-200 underline decoration-amber-600/70 underline-offset-2 transition-colors"
            >
              {renderInline(token.label, `${key}-lnk`, depth + 1, noNestedCitations)}
            </a>
          );
        }
        return (
          <span key={key} className="text-stone-300">
            {renderInline(token.label, `${key}-txt`, depth + 1, noNestedCitations)}
          </span>
        );
      }
      case 'bold':
        return (
          <strong key={key} className="font-semibold text-stone-100">
            {renderInline(token.content, `${key}-b`, depth + 1, citationConfig)}
          </strong>
        );
      case 'italic':
        return (
          <em key={key} className="italic text-stone-200">
            {renderInline(token.content, `${key}-i`, depth + 1, citationConfig)}
          </em>
        );
    }
  });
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
 * Supports #, ##, ### headings, blockquotes, ordered/unordered lists, code, bold, italic,
 * sanitized http(s) links, and optional inline [n] citation chips.
 */
export const SafeMarkdown: React.FC<SafeMarkdownProps> = ({
  content,
  className,
  onCitationClick,
  citationCount,
  citationHrefPrefix,
}) => {
  const safeFragmentPrefix =
    citationHrefPrefix && citationHrefPrefix.startsWith('#') ? citationHrefPrefix : undefined;
  const citationConfig: CitationRenderConfig | undefined =
    onCitationClick || safeFragmentPrefix || (citationCount !== undefined && citationCount > 0)
      ? {
          enableCitations: true,
          citationCount,
          safeFragmentPrefix,
          onCitationClick,
        }
      : undefined;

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
            {renderInline(text, key, 0, citationConfig)}
          </h1>
        );
      } else if (level === 2) {
        blocks.push(
          <h2 key={key} className="font-serif font-bold text-base sm:text-lg text-amber-200 mt-2">
            {renderInline(text, key, 0, citationConfig)}
          </h2>
        );
      } else {
        blocks.push(
          <h3 key={key} className="font-serif font-bold text-sm sm:text-base text-amber-300 mt-1.5">
            {renderInline(text, key, 0, citationConfig)}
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
              {renderInline(qLine, `${key}-${qIdx}`, 0, citationConfig)}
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
              {renderInline(item, `${key}-${itemIdx}`, 0, citationConfig)}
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
              {renderInline(item, `${key}-${itemIdx}`, 0, citationConfig)}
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
            {renderInline(pLine, `${key}-${pIdx}`, 0, citationConfig)}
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
