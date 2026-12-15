'use client';

import { useEffect, useRef, useState } from 'react';
import Cropper from 'react-easy-crop';
import type { CropArea, IconShape } from '../lib/iconImage';

interface IconCropperProps {
  // The picked file, as an object URL.
  src: string;
  // Crops, uploads and closes; resolves to an error message to show, or null on success.
  onSave: (area: CropArea, shape: IconShape) => Promise<string | null>;
  onCancel: () => void;
}

// A pop-up where the user drags and zooms a square or circle over their picture, then saves it
// as their icon. react-easy-crop does the dragging (mouse or touch) and pinch or wheel zooming.
export default function IconCropper({ src, onSave, onCancel }: IconCropperProps) {
  const [crop, setCrop] = useState({ x: 0, y: 0 });
  const [zoom, setZoom] = useState(1);
  const [shape, setShape] = useState<IconShape>('circle');
  // Known once the picture has loaded and after every move.
  const [area, setArea] = useState<CropArea | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [unreadable, setUnreadable] = useState(false);
  const [saving, setSaving] = useState(false);
  // Focus moves into the pop-up when it opens (it's left on the file picker otherwise), so
  // Escape closes it straight away and Tab starts inside it. After a tick, because the file
  // input's own handling of the pick can still move focus back to itself.
  const cancelButton = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const timer = setTimeout(() => cancelButton.current?.focus(), 0);
    return () => clearTimeout(timer);
  }, []);

  const save = async () => {
    if (!area) return;
    setSaving(true);
    setError(null);
    const message = await onSave(area, shape);
    // On success the parent closes the pop-up, so there's nothing left to update.
    if (message) {
      setError(message);
      setSaving(false);
    }
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="icon-cropper-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-900/60 p-4"
      onKeyDown={(e) => {
        if (e.key === 'Escape' && !saving) onCancel();
      }}
    >
      <div className="w-full max-w-md rounded-2xl bg-white p-6 shadow-xl">
        <h2 id="icon-cropper-title" className="mb-4 text-lg font-bold text-slate-800">
          Choose your icon
        </h2>

        <div className="relative h-72 w-full overflow-hidden rounded-lg bg-slate-800">
          <Cropper
            image={src}
            crop={crop}
            zoom={zoom}
            aspect={1}
            cropShape={shape === 'circle' ? 'round' : 'rect'}
            showGrid={false}
            onCropChange={setCrop}
            onZoomChange={setZoom}
            onCropComplete={(_, pixels) => setArea(pixels)}
            mediaProps={{ onError: () => setUnreadable(true) }}
          />
        </div>

        <div className="mt-4 flex items-center gap-3">
          <label htmlFor="icon-zoom" className="text-xs font-bold uppercase tracking-wider text-slate-600">
            Zoom
          </label>
          <input
            id="icon-zoom"
            type="range"
            min={1}
            max={3}
            step={0.01}
            value={zoom}
            onChange={(e) => setZoom(Number(e.target.value))}
            className="flex-1"
          />
        </div>

        <fieldset className="mt-3 flex items-center gap-4">
          <legend className="sr-only">Shape</legend>
          {(['circle', 'square'] as const).map((option) => (
            <label key={option} className="flex cursor-pointer items-center gap-1.5 text-sm text-slate-700">
              <input
                type="radio"
                name="icon-shape"
                value={option}
                checked={shape === option}
                onChange={() => setShape(option)}
              />
              {option === 'circle' ? 'Circle' : 'Square'}
            </label>
          ))}
        </fieldset>

        {(unreadable || error) && (
          <p role="alert" className="mt-3 text-sm text-red-600">
            {unreadable ? "This picture can't be opened here. Try a PNG or JPEG." : error}
          </p>
        )}

        <div className="mt-5 flex justify-end gap-3">
          <button
            ref={cancelButton}
            type="button"
            onClick={onCancel}
            disabled={saving}
            className="rounded-lg px-4 py-2 text-sm font-bold text-slate-600 hover:bg-slate-100 disabled:opacity-50"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={save}
            disabled={!area || unreadable || saving}
            className="rounded-lg bg-blue-600 px-4 py-2 text-sm font-bold text-white hover:bg-blue-700 disabled:opacity-50"
          >
            {saving ? 'Saving…' : 'Save'}
          </button>
        </div>
      </div>
    </div>
  );
}
