"use client";

import { Check, Download } from "lucide-react";
import * as React from "react";

import { getMessages } from "@/i18n/messages";
import type { Locale } from "@/i18n/config";
import { type Channel, downloadChannels, preferredChannel, STORAGE_KEY } from "@/lib/download-channel";
import { SITE } from "@/lib/site";
import { cn } from "@/lib/utils";

// 服务端先渲染默认渠道，水合后所有入口共享访客的选择。
const options = downloadChannels(SITE);
const listeners = new Set<() => void>();
let chosen: Channel | null = null;

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

function currentChoice(): Channel {
  chosen ??= initialChoice();
  return chosen;
}

function choose(next: Channel) {
  try {
    window.localStorage.setItem(STORAGE_KEY, next.preference);
  } catch {
    // 存不下就只在这一页生效。
  }
  chosen = next;
  listeners.forEach((notify) => notify());
}

function initialChoice(): Channel {
  let stored: string | null = null;
  try {
    stored = window.localStorage.getItem(STORAGE_KEY);
  } catch {
    // 隐私模式、禁用存储:当没选过。
  }
  return preferredChannel(options, stored);
}

function useDownloadChannel(): Channel {
  return React.useSyncExternalStore(subscribe, currentChoice, () => options[0]);
}

/** 顶栏、首页、页脚那几颗「下载」:样式由调用方给,这里只管链接指向哪条路。 */
export function DownloadLink({
  className,
  children,
}: {
  className?: string;
  children: React.ReactNode;
}) {
  const channel = useDownloadChannel();
  return (
    <a href={channel.href} target="_blank" rel="noreferrer" className={className}>
      {children}
    </a>
  );
}

export function DownloadChoice({ locale }: { locale: Locale }) {
  const t = getMessages(locale).downloadChannel;
  const channel = useDownloadChannel();

  return (
    <div className="not-prose my-7 font-sans">
      <div className={cn("grid gap-3", options.length > 1 && "sm:grid-cols-2")}>
        {options.map((option) => {
          const active = option.id === channel.id;
          const copy = t[option.id];
          return (
            <div
              key={option.id}
              className={cn(
                "flex flex-col gap-3 rounded-2xl border p-5 transition-colors",
                active ? "border-primary/60 bg-primary/5" : "border-border bg-muted/30",
              )}
            >
              <div className="flex items-start justify-between gap-3">
                <div>
                  <p className="m-0 text-base font-semibold">{copy.title}</p>
                  <p className="m-0 mt-0.5 text-sm text-muted-foreground">{copy.via}</p>
                </div>
                {active && options.length > 1 && (
                  <span className="inline-flex items-center gap-1 rounded-full bg-primary/12 px-2 py-0.5 text-xs font-medium text-primary">
                    <Check className="size-3" aria-hidden />
                    {t.selected}
                  </span>
                )}
              </div>
              <p className="m-0 text-sm leading-relaxed text-muted-foreground">{copy.body}</p>
              <a
                href={option.href}
                target="_blank"
                rel="noreferrer"
                onClick={() => choose(option)}
                className={cn(
                  "mt-auto inline-flex min-h-10 items-center justify-center gap-2 rounded-full px-5 text-sm font-semibold transition-colors focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-ring",
                  active ? "bg-primary text-primary-foreground hover:bg-primary/88" : "border border-border hover:bg-secondary",
                )}
              >
                <Download className="size-4" aria-hidden />
                {copy.title}
              </a>
            </div>
          );
        })}
      </div>
      {options.length > 1 && <p className="m-0 mt-3 text-xs text-muted-foreground">{t.switchHint}</p>}
    </div>
  );
}
