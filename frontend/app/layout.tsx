import type { Metadata } from "next";
import { Geist, Geist_Mono } from "next/font/google";
import "./globals.css";
import { UserProvider } from '../context/UserContext';
import TabIcon from '../components/TabIcon';
import { NO_ICON } from '../lib/noIcon';

const geistSans = Geist({
  variable: "--font-geist-sans",
  subsets: ["latin"],
});

const geistMono = Geist_Mono({
  variable: "--font-geist-mono",
  subsets: ["latin"],
});

export const metadata: Metadata = {
  title: "Matches Queue",
  description: "Track the soccer matches you've watched, without spoilers.",
  // The app has no icon: every page links to one that doesn't exist, so the tab shows the
  // browser's generic icon, and a browser never asks for /favicon.ico, where it may still have
  // the old head icon cached. TabIcon adds the user's own icon after this one.
  icons: { icon: NO_ICON },
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en">
      <body
        className={`${geistSans.variable} ${geistMono.variable} antialiased`}
      >
        <UserProvider>
          <TabIcon />
          {children}
        </UserProvider>
      </body>
    </html>
  );
}
