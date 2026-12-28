import React from "react";
import { Truncate } from "@/components/ui/truncate";

export function StudioModelRow({ name, info, children }: { name: string; info: React.ReactNode; children?: React.ReactNode }) {
  return (
    <div className="flex min-w-0 items-center gap-3 border-b py-2.5 last:border-b-0">
      <div className="grid min-w-0 flex-1 gap-1">
        <Truncate className="font-medium">{name}</Truncate>
        <div className="text-ui-xs break-words text-muted-foreground">{info}</div>
      </div>
      {children}
    </div>
  );
}
