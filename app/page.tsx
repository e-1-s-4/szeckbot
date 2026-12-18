"use client";

import React, { useCallback, useEffect, useState } from "react";
import { Activity, BookOpen, Disc3, Sliders, Terminal } from "lucide-react";
import { CommandExplorer } from "@/components/dashboard/CommandExplorer";
import { DeploymentGuide } from "@/components/dashboard/DeploymentGuide";
import { FilterStudio } from "@/components/dashboard/FilterStudio";
import { StatusPayload, TelemetryPanel } from "@/components/dashboard/TelemetryPanel";

type TabId = "overview" | "filters" | "commands" | "deploy";

const TABS: Array<{ id: TabId; label: string; icon: React.ComponentType<{ className?: string }> }> = [
  { id: "overview", label: "Runtime & DB", icon: Activity },
  { id: "filters", label: "10-Band EQ & Filters", icon: Sliders },
  { id: "commands", label: "Commands", icon: Terminal },
  { id: "deploy", label: "Deployment", icon: BookOpen },
];

export default function SzeckbotCompanionPage() {
  const [activeTab, setActiveTab] = useState<TabId>("overview");
  const [status, setStatus] = useState<StatusPayload | null>(null);
  const [loading, setLoading] = useState(true);

  const loadStatus = useCallback(async (showSpinner: boolean) => {
    if (showSpinner) {
      setLoading(true);
    }
    try {
      const res = await fetch("/api/status", { cache: "no-store" });
      if (res.ok) {
        const data = (await res.json()) as StatusPayload;
        setStatus(data);
      }
    } catch {
      // keep previous status if transient network error
    } finally {
      setLoading(false);
    }
  }, []);

  const fetchStatus = useCallback(() => {
    void loadStatus(true);
  }, [loadStatus]);

  useEffect(() => {
    let active = true;
    fetch("/api/status", { cache: "no-store" })
      .then(async (res) => {
        if (res.ok && active) {
          const data = (await res.json()) as StatusPayload;
          if (active) {
            setStatus(data);
          }
        }
      })
      .catch(() => {
        // ignore transient network failure
      })
      .finally(() => {
        if (active) {
          setLoading(false);
        }
      });
    return () => {
      active = false;
    };
  }, []);

  const botOnline = Boolean(status?.heartbeat.healthy);

  return (
    <div className="min-h-screen bg-[#090b0f] text-zinc-100">
      {/* Top Studio Header */}
      <header className="sticky top-0 z-20 border-b border-white/10 bg-[#090b0f]/90 backdrop-blur-md">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-4 py-3.5 sm:px-6">
          <div className="flex items-center gap-3">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg border border-indigo-500/30 bg-indigo-500/15">
              <Disc3 className="h-5 w-5 text-indigo-400" />
            </div>
            <div>
              <div className="flex items-center gap-2">
                <h1 className="text-base font-semibold tracking-tight text-zinc-100">
                  Szeckbot Companion
                </h1>
                <span className="rounded border border-white/10 bg-white/5 px-1.5 py-0.5 font-mono text-[10px] text-zinc-400">
                  DAVE E2EE
                </span>
              </div>
              <p className="text-xs text-zinc-400">
                Multi-server Discord music engine, FFmpeg DSP &amp; LRCLIB synced lyrics
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2 rounded-md border border-white/10 bg-[#10131a] px-3 py-1.5 text-xs">
            <span
              className={`h-2 w-2 rounded-full ${
                botOnline ? "bg-emerald-400" : "bg-zinc-500"
              }`}
            />
            <span className="font-mono text-zinc-300">
              {loading
                ? "Probing..."
                : botOnline
                ? "Bot Heartbeat Live"
                : "Bot Process Offline"}
            </span>
          </div>
        </div>

        {/* Navigation Tabs */}
        <div className="mx-auto flex max-w-6xl gap-1 overflow-x-auto px-4 sm:px-6">
          {TABS.map((tab) => {
            const Icon = tab.icon;
            const active = activeTab === tab.id;
            return (
              <button
                key={tab.id}
                type="button"
                onClick={() => setActiveTab(tab.id)}
                className={`inline-flex items-center gap-2 border-b-2 px-3 py-2.5 text-xs font-medium whitespace-nowrap transition-colors cursor-pointer ${
                  active
                    ? "border-indigo-400 text-indigo-300"
                    : "border-transparent text-zinc-400 hover:text-zinc-200"
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                {tab.label}
              </button>
            );
          })}
        </div>
      </header>

      {/* Main Content */}
      <main className="mx-auto max-w-6xl px-4 py-6 sm:px-6">
        {activeTab === "overview" && (
          <TelemetryPanel status={status} loading={loading} onRefresh={() => void fetchStatus()} />
        )}
        {activeTab === "filters" && <FilterStudio />}
        {activeTab === "commands" && <CommandExplorer />}
        {activeTab === "deploy" && <DeploymentGuide />}
      </main>
    </div>
  );
}
