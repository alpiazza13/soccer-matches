import type { SelectHTMLAttributes } from 'react';

// A native <select> with its own chevron (#77): browsers place the built-in arrow themselves, often
// against the right border whatever the padding, so it is hidden (appearance-none) and this one sits
// 10px in from the edge, with room for it in the right padding.
export default function Select({ className = '', children, ...props }: SelectHTMLAttributes<HTMLSelectElement>) {
  return (
    <div className="relative inline-flex">
      <select
        {...props}
        className={`appearance-none rounded-lg border border-slate-300 bg-white py-1 pl-2 pr-8 text-sm text-slate-700 ${className}`}
      >
        {children}
      </select>
      <svg
        aria-hidden="true"
        viewBox="0 0 16 16"
        className="pointer-events-none absolute right-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-slate-500"
      >
        <path d="M4 6l4 4 4-4" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    </div>
  );
}
