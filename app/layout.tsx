import type { Metadata } from "next";
import { JetBrains_Mono, Plus_Jakarta_Sans } from "next/font/google";
import "./globals.css";

const plusJakartaSans = Plus_Jakarta_Sans({
  subsets: ["latin"],
  variable: "--font-sans",
  display: "swap",
});

const jetbrainsMono = JetBrains_Mono({
  subsets: ["latin"],
  variable: "--font-mono",
  display: "swap",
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
        {children}
      </body>
    </html>
  );
}
