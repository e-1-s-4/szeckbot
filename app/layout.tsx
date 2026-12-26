import type { Metadata } from "next";
import localFont from "next/font/local";
import "./globals.css";

const plusJakartaSans = localFont({
  src: "./fonts/plus-jakarta-sans-latin.woff2",
  weight: "400 800",
  style: "normal",
  variable: "--font-plus-jakarta",
  display: "swap",
  fallback: ["ui-sans-serif", "system-ui", "sans-serif"],
});

const jetbrainsMono = localFont({
  src: "./fonts/jetbrains-mono-latin.woff2",
  weight: "400 700",
  style: "normal",
  variable: "--font-jetbrains-mono",
  display: "swap",
  fallback: ["ui-monospace", "SFMono-Regular", "monospace"],
});

export const metadata: Metadata = {
  title: "Szeckbot — Discord Music Bot & Audio Control Companion",
  description:
    "Multi-server Discord music bot in Python with DAVE E2EE voice, persistent queues, real-time FFmpeg filters, and LRCLIB synced lyrics.",
  openGraph: {
    title: "Szeckbot — Discord Music Bot & Audio Control Companion",
    description:
      "Multi-server Discord music bot in Python with DAVE E2EE voice, persistent queues, real-time FFmpeg filters, and LRCLIB synced lyrics.",
    type: "website",
  },
  twitter: {
    card: "summary_large_image",
    title: "Szeckbot — Discord Music Bot & Audio Control Companion",
    description:
      "Multi-server Discord music bot in Python with DAVE E2EE voice, persistent queues, real-time FFmpeg filters, and LRCLIB synced lyrics.",
  },
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="en" className={`${plusJakartaSans.variable} ${jetbrainsMono.variable} dark`}>
      <body className="min-h-screen bg-[#0B0E14] text-[#F1F5F9] font-sans antialiased selection:bg-indigo-500/30 selection:text-indigo-200">
        <a
          href="#main-content"
          className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-[100] focus:rounded-md focus:bg-indigo-600 focus:px-4 focus:py-2 focus:text-sm focus:font-medium focus:text-white focus:shadow-lg"
        >
          Skip to main content
        </a>
        {children}
      </body>
    </html>
  );
}
