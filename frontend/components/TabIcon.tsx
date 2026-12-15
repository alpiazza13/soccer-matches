'use client';

import { useEffect } from 'react';
import { useUser } from '../context/UserContext';

// Puts the signed-in user's own icon on the browser tab. The app ships no icon, so without one
// (signed out, none uploaded, or after a reset) the browser shows its generic page icon.
// It's set after the page loads and the profile says there is an icon, so for a moment on each
// load the tab shows the generic icon first.
export default function TabIcon() {
  const { iconUrl } = useUser();

  useEffect(() => {
    if (!iconUrl) return;
    const link = document.createElement('link');
    link.rel = 'icon';
    link.type = 'image/png';
    link.href = iconUrl;
    link.dataset.userIcon = '';
    document.head.appendChild(link);
    return () => link.remove();
  }, [iconUrl]);

  return null;
}
