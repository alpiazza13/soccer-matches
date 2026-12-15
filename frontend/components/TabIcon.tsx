'use client';

import { useEffect } from 'react';
import { useUser } from '../context/UserContext';
import { NO_ICON } from '../lib/noIcon';

// Puts the signed-in user's own icon on the browser tab. Without one (signed out, none uploaded,
// or after a reset) the browser shows its generic page icon. It's set after the page loads and
// the profile says there is an icon, so for a moment on each load the tab shows the generic icon.
export default function TabIcon() {
  const { iconUrl } = useUser();

  useEffect(() => {
    let link = document.head.querySelector<HTMLLinkElement>('link[data-user-icon]');
    // Never had one on this page: the layout's own <link rel="icon"> already points at NO_ICON.
    if (!iconUrl && !link) return;
    // Added after the layout's link, so the browser uses this one.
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
