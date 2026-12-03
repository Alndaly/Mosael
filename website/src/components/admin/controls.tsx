"use client";

import type { ReactNode } from "react";
import { Loader2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { cn } from "@/lib/utils";

/** 管理台采用 shadcn 的标准密度（36px），不继承官网营销页的 48px 大字段。 */
export function AButton({ className, loading = false, disabled, children, ...props }: React.ComponentProps<typeof Button> & { loading?: boolean }) {
  return (
    <Button {...props} disabled={loading || disabled} className={cn("h-9 rounded-md px-3 text-sm", className)}>
      {loading && <Loader2 className="size-3.5 animate-spin" aria-hidden />}
      {children}
    </Button>
  );
}

export function AInput({ className, ...props }: React.ComponentProps<"input">) {
  return <Input density="compact" {...props} className={className} />;
}

export function Field({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid gap-2">
      <Label className="text-sm font-medium text-foreground">{label}</Label>
      {children}
    </div>
  );
}
