'use client';

import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import IconCropper from './IconCropper';
import { useUser } from '../context/UserContext';
import { api, authHeader, errorDetail } from '../lib/api';
import { cropToPng, type CropArea, type IconShape } from '../lib/iconImage';

const buttonClass =
  'text-xs font-bold text-slate-600 hover:text-blue-700 uppercase tracking-wider transition-colors disabled:opacity-50';

// "Add Icon" ("Change Icon" once there is one: pick a picture, crop it, upload it) and, once
// there is an icon, "Reset Icon".
// The icon is the signed-in user's own: shown only to them, in the header and on the tab.
interface IconControlsProps {
  // The buttons' look; the account menu passes its menu-item style.
  buttonClassName?: string;
  // Called when Add/Change Icon is pressed, before the file picker opens (the menu closes).
  onChoose?: () => void;
  // Changes each time the account menu opens: a reset error from an earlier opening isn't shown.
  session?: number;
}

export default function IconControls({ buttonClassName = buttonClass, onChoose, session = 0 }: IconControlsProps = {}) {
  const { token, iconUrl, setIconUrl, signOutIfCurrent } = useUser();
  const fileInput = useRef<HTMLInputElement>(null);
  // The picked picture as an object URL while the cropper is open.
  const [source, setSource] = useState<string | null>(null);
  const [resetting, setResetting] = useState(false);
  // The reset error and the menu opening it happened in (see `session`).
  const [resetFailure, setResetFailure] = useState<{ message: string; session: number } | null>(null);
  const resetError = resetFailure?.session === session ? resetFailure.message : null;
  const setResetError = (message: string | null) => setResetFailure(message ? { message, session } : null);
  const chooseButton = useRef<HTMLButtonElement>(null);

  // Frees the picked picture's memory once the cropper closes.
  useEffect(() => {
    if (!source) return;
    return () => URL.revokeObjectURL(source);
  }, [source]);

  if (!token) return null;

  const pick = (file: File | undefined) => {
    if (!file) return;
    setResetError(null);
    setSource(URL.createObjectURL(file));
  };

  const save = async (area: CropArea, shape: IconShape): Promise<string | null> => {
    if (!source) return null;
    let dataUrl: string;
    try {
      dataUrl = await cropToPng(source, area, shape);
    } catch (err) {
      console.error('Failed to crop the icon', err);
      return "This picture can't be opened here. Try a PNG or JPEG.";
    }
    try {
      const { error, response } = await api.PUT('/users/me/icon', {
        headers: authHeader(token),
        body: { data_url: dataUrl },
      });
      if (response.status === 401) {
        // Usually unmounts the cropper. If another tab has signed in since, this token isn't
        // current and nothing signs out, so the message keeps the cropper from staying on "Saving…".
        signOutIfCurrent(token);
        return 'Your session has expired. Please sign in again.';
      }
      if (!response.ok) return errorDetail(error) ?? 'Could not save the icon';
    } catch (err) {
      console.error('Icon upload failed', err);
      return 'Server connection failed. Please try again later.';
    }
    setIconUrl(dataUrl);
    setSource(null);
    return null;
  };

  const reset = async () => {
    setResetting(true);
    setResetError(null);
    try {
      const { error, response } = await api.DELETE('/users/me/icon', { headers: authHeader(token) });
      if (response.status === 401) signOutIfCurrent(token);
      else if (response.ok) {
        setIconUrl(null);
        // Reset Icon disappears with the icon: keep keyboard focus in the menu, on Add Icon.
        chooseButton.current?.focus();
      }
      else setResetError(errorDetail(error) ?? 'Could not reset the icon');
    } catch (err) {
      console.error('Icon reset failed', err);
      setResetError('Server connection failed. Please try again later.');
    } finally {
      setResetting(false);
    }
  };

  return (
    <>
      <button
        ref={chooseButton}
        type="button"
        onClick={() => {
          onChoose?.();
          fileInput.current?.click();
        }}
        className={buttonClassName}
      >
        {iconUrl ? 'Change Icon' : 'Add Icon'}
      </button>
      <input
        ref={fileInput}
        type="file"
        accept="image/*"
        aria-label="Icon picture"
        className="hidden"
        onChange={(e) => {
          pick(e.target.files?.[0]);
          e.target.value = ''; // so picking the same file again still opens the cropper
        }}
      />
      {iconUrl && (
        <button type="button" onClick={reset} disabled={resetting} className={buttonClassName}>
          Reset Icon
        </button>
      )}
      {resetError && (
        <span role="alert" className="block px-4 py-1 text-xs text-red-600">
          {resetError}
        </span>
      )}
      {/* Drawn into <body>, so it still shows when the account menu around these buttons closes. */}
      {source && createPortal(<IconCropper src={source} onSave={save} onCancel={() => setSource(null)} />, document.body)}
    </>
  );
}
