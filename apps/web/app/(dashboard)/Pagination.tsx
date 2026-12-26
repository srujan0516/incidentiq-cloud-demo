"use client";

import { ChevronLeft, ChevronRight } from "lucide-react";

export const PAGE_SIZE = 25;

export default function Pagination({ total, offset, change, label }: {
  total: number; offset: number; change: (offset: number) => void; label: string;
}) {
  if (total <= PAGE_SIZE && !offset) return null;
  return (
    <nav aria-label={label} className="iq-row border-t border-slate-700/60 px-5 py-3">
      <span role="status" className="iq-muted">
        {offset >= total ? "No more results" : `${offset + 1}–${Math.min(total, offset + PAGE_SIZE)} of ${total}`}
      </span>
      <div className="iq-row">
        <button type="button" className="iq-button" disabled={!offset}
          onClick={() => change(Math.max(0, offset - PAGE_SIZE))}>
          <ChevronLeft size={14} />Previous
        </button>
        <button type="button" className="iq-button" disabled={offset + PAGE_SIZE >= total}
          onClick={() => change(offset + PAGE_SIZE)}>
          Next<ChevronRight size={14} />
        </button>
      </div>
    </nav>
  );
}
