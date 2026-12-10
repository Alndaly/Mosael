import { Skeleton } from "@/components/ui/skeleton";

/** 管理台首屏加载用的一套骨架；已有数据刷新时不使用，避免列表闪烁。 */
export function AdminTableSkeleton({ rows = 5, columns = 5, title = true }: { rows?: number; columns?: number; title?: boolean }) {
  return (
    <div className="grid gap-3">
      {title && (
        <div className="flex items-center justify-between gap-3">
          <Skeleton className="h-6 w-40" />
          <Skeleton className="h-9 w-28" />
        </div>
      )}
      <div className="overflow-hidden rounded-xl border border-border bg-card/60">
        <div className="grid gap-3 border-b border-border px-4 py-3" style={{ gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))` }}>
          {Array.from({ length: columns }, (_, index) => <Skeleton key={index} className="h-3 w-2/3" />)}
        </div>
        {Array.from({ length: rows }, (_, row) => (
          <div key={row} className="grid items-center gap-3 border-b border-border px-4 py-3 last:border-b-0" style={{ gridTemplateColumns: `repeat(${columns}, minmax(0, 1fr))` }}>
            {Array.from({ length: columns }, (_, column) => (
              <div key={column} className="grid gap-1">
                <Skeleton className="h-3.5 w-4/5" />
                {column === 0 && <Skeleton className="h-2.5 w-3/5" />}
              </div>
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}

export function AdminCardsSkeleton({ count = 6 }: { count?: number }) {
  return (
    <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
      {Array.from({ length: count }, (_, index) => (
        <div key={index} className="rounded-xl border border-border bg-card/60 p-4">
          <Skeleton className="h-3 w-1/2" />
          <Skeleton className="mt-4 h-8 w-1/3" />
        </div>
      ))}
    </div>
  );
}

export function AdminListSkeleton({ rows = 4 }: { rows?: number }) {
  return (
    <div className="overflow-hidden rounded-xl border border-border bg-card/60">
      {Array.from({ length: rows }, (_, index) => (
        <div key={index} className="flex items-center gap-3 border-b border-border px-4 py-3 last:border-b-0">
          <div className="grid min-w-0 flex-1 gap-1.5">
            <Skeleton className="h-3.5 w-2/5" />
            <Skeleton className="h-2.5 w-3/5" />
          </div>
          <Skeleton className="h-8 w-20" />
        </div>
      ))}
    </div>
  );
}

export function AdminOverviewSkeleton() {
  return (
    <div className="grid gap-3">
      <AdminCardsSkeleton count={7} />
      <AdminCardsSkeleton count={4} />
    </div>
  );
}

export function AdminRowsSkeleton({ rows = 4 }: { rows?: number }) {
  return (
    <div className="grid">
      {Array.from({ length: rows }, (_, index) => (
        <div key={index} className="flex items-center gap-3 border-b border-border px-3 py-3 last:border-b-0">
          <div className="grid min-w-0 flex-1 gap-1.5">
            <Skeleton className="h-3.5 w-2/5" />
            <Skeleton className="h-2.5 w-3/5" />
          </div>
          <Skeleton className="h-7 w-16 shrink-0" />
        </div>
      ))}
    </div>
  );
}
