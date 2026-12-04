import React from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";

import { getAssetRevision } from "@/api/domains/assets";
import { assetKeys } from "@/api/queryKeys";

/**
 * 别的设备(手机 / 另一台电脑)往同一个工作区传素材后,桌面端不用手动刷新。
 *
 * 后端只给一个轻量修订号(素材数 + 最近更新时间),这里每 4 秒问一次;变了才把 `assetKeys.all()`
 * 失效一次。没有新增 / 修改时轮询只打一个很小的只读请求,不会反复重取整页素材。
 */
export function useAssetRevisionSync(workspaceId: string): void {
  const qc = useQueryClient();
  const last = React.useRef<string | null>(null);
  const query = useQuery({
    queryKey: assetKeys.revision(workspaceId),
    queryFn: () => getAssetRevision(workspaceId),
    refetchInterval: 4_000,
    refetchIntervalInBackground: false,
    refetchOnWindowFocus: true,
  });

  React.useEffect(() => {
    last.current = null;
  }, [workspaceId]);

  React.useEffect(() => {
    const data = query.data;
    if (!data) return;
    const key = `${data.count}:${data.latest ?? ""}`;
    if (last.current !== null && last.current !== key) {
      //: 素材页、筛选计数、按 id 的详情缓存全在 ["assets", 工作区] 下。
      void qc.invalidateQueries({ queryKey: assetKeys.all(workspaceId) });
    }
    last.current = key;
  }, [query.data, qc, workspaceId]);
}
