'use client';

import { useEffect } from 'react';
import { useUser } from '../context/UserContext';

// The address the tab icon points at when there is no user icon: a path that never existed, so
// it fails to load (a 404, or a page that isn't an image), and a browser shows its generic page
// icon. Not /favicon.ico, where the app's head icon used to be: a browser may still have that
// in its own icon cache and show it without asking the server.
export const NO_ICON = '/no-icon.png';

// Puts the signed-in user's own icon on the browser tab. Without one (signed out, none uploaded,
// or after a reset) the browser shows its generic page icon. It's set after the page loads and
// the profile says there is an icon, so for a moment on each load the tab shows the generic icon.
export default function TabIcon() {
  const { iconUrl } = useUser();

  useEffect(() => {
    let link = document.head.querySelector<HTMLLinkElement>('link[data-user-icon]');
    if (!iconUrl && !link) return; // never had one on this page: leave the browser's default
    // Once a user icon has been shown, the link stays and is pointed at NO_ICON instead of being
    // removed: browsers keep showing a removed icon until the next page load, which would leave
    // the user's picture on the tab after Sign Out or Reset Icon.
    if (!link) {
      link = document.createElement('link');
      link.rel = 'icon';
      link.dataset.userIcon = '';
      document.head.appendChild(link);
    }
    link.href = iconUrl ?? NO_ICON;
  }, [iconUrl]);

  return null;
}
