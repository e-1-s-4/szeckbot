import type { Metadata } from "next";

export const metadata: Metadata = {
  title: "Szeckbot — Discord Activity",
  description: "Listen together, reorder queues, follow synced lyrics, and play Music Trivia inside Discord.",
};

export default function ActivityLayout({ children }: { children: React.ReactNode }) {
  return <div className="min-h-screen bg-[#0B0E14] text-[#F1F5F9]">{children}</div>;
}
