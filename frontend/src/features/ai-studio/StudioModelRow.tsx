import React from "react";
import { Truncate } from "@/components/ui/truncate";

export function StudioModelRow({ name, info, children }: { name: string; info: React.ReactNode; children?: React.ReactNode }) {
  return (
    <div className="flex min-w-0 flex-wrap items-center gap-2 border-b py-2 last:border-b-0">
      <div className="grid min-w-0 flex-[1_1_12rem] gap-0.5">
        <Truncate className="font-medium">{name}</Truncate>
        <div className="text-ui-xs break-words text-muted-foreground">{info}</div>
      </div>
      {children && <div className="ml-auto flex min-w-0 flex-wrap items-center justify-end gap-2">{children}</div>}
    </div>
  );
}
