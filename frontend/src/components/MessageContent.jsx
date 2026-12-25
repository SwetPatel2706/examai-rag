import React, { useState } from 'react';
import { cn } from '@/lib/utils';
import { formatLocator } from '@/lib/format';

/** [N] marker with a tooltip naming the teacher, material and location. */
function Citation({ citation }) {
  const [show, setShow] = useState(false);
  const { num, teacherName, materialFilename, sourceLocator } = citation;
  const locator = formatLocator(sourceLocator);
  return (
    <span className="relative inline-block">
      <button
        type="button"
        onMouseEnter={() => setShow(true)}
        onMouseLeave={() => setShow(false)}
        onFocus={() => setShow(true)}
        onBlur={() => setShow(false)}
        className="inline-flex items-center justify-center w-5 h-5 rounded-full bg-primary text-on-primary text-[10px] font-bold mx-0.5 cursor-help align-super leading-none"
        aria-label={`Citation ${num}: ${teacherName} — ${materialFilename}${locator ? `, ${locator}` : ''}`}
      >
        {num}
      </button>
      {show && (
        <span className="absolute bottom-full left-1/2 -translate-x-1/2 mb-2 z-50 w-52 bg-inverse-surface text-inverse-on-surface text-[12px] rounded-xl px-3 py-2 shadow-lg pointer-events-none whitespace-normal">
          <span className="font-bold block">{teacherName}</span>
          <span className="opacity-80 break-words">{materialFilename}</span>
          {locator && <span className="opacity-80 block">{locator}</span>}
        </span>
      )}
    </span>
  );
}

// Inline tokens, in priority order: `code`, **bold**, *italic*, [1] / [1, 2].
// Italic needs non-space edges so "2 * 3 * 4" stays arithmetic.
const INLINE = /(`[^`\n]+`|\*\*[^\n]+?\*\*|\*(?![\s*])[^*\n]*[^\s*]\*|\[\d+(?:\s*,\s*\d+)*\])/g;

function renderInline(text, citations) {
  return text.split(INLINE).map((part, i) => {
    if (!part) return null;
    if (/^`[^`]+`$/.test(part)) {
      return <code key={i} className="px-1 rounded bg-surface-container text-[0.9em]">{part.slice(1, -1)}</code>;
    }
    if (part.length > 4 && part.startsWith('**') && part.endsWith('**')) {
      return <strong key={i}>{renderInline(part.slice(2, -2), citations)}</strong>;
    }
    if (part.length > 2 && part.startsWith('*') && part.endsWith('*') && !part.startsWith('**')) {
      return <em key={i}>{renderInline(part.slice(1, -1), citations)}</em>;
    }
    if (/^\[\d+(?:\s*,\s*\d+)*\]$/.test(part)) {
      const cited = part.slice(1, -1).split(',').map((n) => citations.find((c) => c.num === Number(n)));
      // An unresolved number is ordinary text (e.g. an array index).
      if (cited.every(Boolean)) return cited.map((c) => <Citation key={`${i}-${c.num}`} citation={c} />);
    }
    return <React.Fragment key={i}>{part}</React.Fragment>;
  });
}

const FENCE = /^\s*```/;
const HEADING = /^\s*#{1,6}\s+(.*)$/;
const LIST_ITEM = /^\s*(?:[-*•]|(\d+)[.)])\s+(.*)$/;

/** Group lines into code, heading, list and paragraph blocks. */
function parseBlocks(text) {
  const blocks = [];
  const lines = text.split(/\r?\n/);
  let open = null; // paragraph or list still accepting lines
  for (let i = 0; i < lines.length; i += 1) {
    const line = lines[i];
    if (FENCE.test(line)) {
      const code = [];
      for (i += 1; i < lines.length && !FENCE.test(lines[i]); i += 1) code.push(lines[i]);
      blocks.push({ type: 'code', text: code.join('\n') });
      open = null;
      continue;
    }
    if (!line.trim()) {
      // A blank line ends a paragraph; list items may be separated by one.
      if (open?.type === 'p') open = null;
      continue;
    }
    const heading = line.match(HEADING);
    if (heading) {
      blocks.push({ type: 'h', text: heading[1] });
      open = null;
      continue;
    }
    const item = line.match(LIST_ITEM);
    if (item) {
      const type = item[1] ? 'ol' : 'ul';
      if (open?.type !== type) {
        open = { type, start: item[1] ? Number(item[1]) : undefined, items: [] };
        blocks.push(open);
      }
      open.items.push(item[2]);
      continue;
    }
    if (open?.type === 'p') {
      open.lines.push(line);
    } else {
      open = { type: 'p', lines: [line] };
      blocks.push(open);
    }
  }
  return blocks;
}

/**
 * Renders an assistant answer: the small markdown subset the model uses, plus
 * citation markers. Everything goes through React nodes, never raw HTML, so
 * model output cannot inject markup.
 */
export default function MessageContent({ text, citations = [] }) {
  return (
    <div className="space-y-2 break-words">
      {parseBlocks(text).map((block, i) => {
        if (block.type === 'code') {
          return <pre key={i} className="p-3 rounded-xl bg-surface-container overflow-x-auto text-[13px]"><code>{block.text}</code></pre>;
        }
        if (block.type === 'h') return <p key={i} className="font-bold">{renderInline(block.text, citations)}</p>;
        if (block.type === 'ul' || block.type === 'ol') {
          const List = block.type;
          return (
            <List key={i} start={block.start} className={cn('pl-5 space-y-1', List === 'ol' ? 'list-decimal' : 'list-disc')}>
              {block.items.map((item, j) => <li key={j}>{renderInline(item, citations)}</li>)}
            </List>
          );
        }
        return <p key={i} className="whitespace-pre-line">{renderInline(block.lines.join('\n'), citations)}</p>;
      })}
    </div>
  );
}
