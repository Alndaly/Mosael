import { useQuery } from "@tanstack/react-query";

import { getEditingCatalog, type TextCatalog } from "@/api/client";
import { editingKeys } from "@/api/queryKeys";

/** 花字模板与文字动效的目录(ADR 0117 §2),和滤镜库同一个请求、同一份缓存。 */
export function useTextCatalog(): TextCatalog | undefined {
  return useQuery({ queryKey: editingKeys.catalog(), queryFn: getEditingCatalog, staleTime: Infinity, select: (data) => data.text }).data;
}
