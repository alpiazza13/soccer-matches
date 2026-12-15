// Turns the part of a picture chosen in the icon cropper into the PNG the backend stores
// (PUT /users/me/icon): a square of ICON_SIZE pixels, with transparent corners for a circle.

export type IconShape = 'square' | 'circle';

// The picked area in the original picture's pixels, as react-easy-crop reports it.
export interface CropArea {
  x: number;
  y: number;
  width: number;
  height: number;
}

// Sharp in the header (shown at 120px) and on high-density screens' tabs, and usually 5-40 KB,
// well under the backend's 100 KB limit.
export const ICON_SIZE = 128;

function loadImage(src: string): Promise<HTMLImageElement> {
  return new Promise((resolve, reject) => {
    const image = new Image();
    image.onload = () => resolve(image);
    image.onerror = () => reject(new Error("The picture couldn't be read"));
    image.src = src;
  });
}

// A PNG data URL ("data:image/png;base64,…") of `area` of the picture at `src`, scaled to
// ICON_SIZE. PNG because it keeps transparency (a circle's corners, a logo's background).
export async function cropToPng(src: string, area: CropArea, shape: IconShape): Promise<string> {
  const image = await loadImage(src);
  const canvas = document.createElement('canvas');
  canvas.width = ICON_SIZE;
  canvas.height = ICON_SIZE;
  const context = canvas.getContext('2d');
  if (!context) throw new Error("This browser can't draw the icon");

  context.imageSmoothingQuality = 'high';
  if (shape === 'circle') {
    context.beginPath();
    context.arc(ICON_SIZE / 2, ICON_SIZE / 2, ICON_SIZE / 2, 0, 2 * Math.PI);
    context.clip();
  }
  context.drawImage(image, area.x, area.y, area.width, area.height, 0, 0, ICON_SIZE, ICON_SIZE);
  return canvas.toDataURL('image/png');
}
