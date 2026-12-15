'use client';

import { useEffect, useId, useRef, useState } from 'react';
import IconControls from './IconControls';
import { useUser } from '../context/UserContext';

interface AccountMenuProps {
  // Asks for confirmation, then deletes the account (the page owns that flow).
  onDeleteAccount: () => void;
}

// Colour separate, so Sign Out can be red without two text colours fighting.
const itemBase =
  'block w-full px-4 py-2 text-left text-sm hover:bg-slate-100 focus:bg-slate-100 focus:outline-none disabled:opacity-50';
const itemClass = `${itemBase} text-slate-700`;

// The account menu at the top right of the header: a round button (the first letter of the
// user's email, whether or not they have an icon) that opens a list with who is signed in, Add/Change Icon,
// Reset Icon, Delete Account and Sign Out. A disclosure (a button that shows and hides a
// panel), not an ARIA menu, so Tab moves through the items like any other buttons.
// The panel is hidden, not unmounted, when closed: IconControls inside it keeps the picked
// picture and its cropper (which it draws over the page) after the menu closes.
export default function AccountMenu({ onDeleteAccount }: AccountMenuProps) {
  const { email, logout } = useUser();
  const [open, setOpen] = useState(false);
  // Counts openings, so IconControls drops a reset error from an earlier one.
  const [session, setSession] = useState(0);
  const root = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const panelId = useId();

  // Closes on a click outside the menu, and on Escape (focus goes back to the button).
  useEffect(() => {
    if (!open) return;
    const onPointerDown = (event: PointerEvent) => {
      if (!root.current?.contains(event.target as Node)) setOpen(false);
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      setOpen(false);
      button.current?.focus();
    };
    document.addEventListener('pointerdown', onPointerDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('pointerdown', onPointerDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [open]);

  const initial = email?.[0]?.toUpperCase() ?? '?';

  return (
    <div ref={root} className="relative">
      <button
        ref={button}
        type="button"
        aria-label="Account menu"
        aria-expanded={open}
        aria-controls={panelId}
        onClick={() => {
          if (!open) setSession((value) => value + 1);
          setOpen(!open);
        }}
        className="flex h-10 w-10 items-center justify-center rounded-full bg-blue-700 text-sm font-bold text-white shadow-sm ring-2 ring-white transition hover:ring-blue-300 focus:outline-none focus-visible:ring-blue-500"
      >
        <span aria-hidden="true">{initial}</span>
      </button>

      {/* Right-aligned under the button; 224px wide so it stays on screen on a phone, where the
          button wraps to about 250px from the left edge (256px stuck out 7px past it). */}
      <div
        id={panelId}
        hidden={!open}
        className="absolute right-0 top-full z-40 mt-2 w-56 overflow-hidden rounded-xl bg-white py-1 shadow-lg ring-1 ring-slate-200"
      >
        {email && (
          <div className="border-b border-slate-100 px-4 py-3">
            <p className="text-xs text-slate-500">Signed in as</p>
            <p className="truncate text-sm font-semibold text-slate-800" title={email}>
              {email}
            </p>
          </div>
        )}
        <div className="py-1">
          <IconControls buttonClassName={itemClass} onChoose={() => setOpen(false)} session={session} />
        </div>
        <div className="border-t border-slate-100 py-1">
          <button
            type="button"
            onClick={() => {
              setOpen(false);
              // After the menu has closed: the page's confirm() blocks before React would redraw it.
              setTimeout(onDeleteAccount, 0);
            }}
            className={`${itemBase} text-slate-700 hover:text-red-700`}
          >
            Delete Account
          </button>
          <button type="button" onClick={logout} className={`${itemBase} font-semibold text-red-600`}>
            Sign Out
          </button>
        </div>
      </div>
    </div>
  );
}
