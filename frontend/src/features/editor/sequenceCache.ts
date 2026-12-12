import type { QueryClient } from "@tanstack/react-query";

import type { Sequence } from "@/api/domains/editor";

/**
 * 一条时间线的两个读取面必须写同一份事实。
 *
 * 剪辑页读工程下的列表(`/projects/{id}/sequences`),画板的时间线格读单条
 * (`/sequences/{id}`),两者此前各用一套 query key、各写各的缓存:在剪辑页改完回到画板格,
 * 60 秒 staleTime 内看到的是旧片段;反过来也一样。服务端 CAS 保证不会写坏,但界面会不一致。
 *
 * 所有返回 `Sequence` 的 mutation 都走 `writeSequence`:列表在缓存里就更新它,画板格在缓存里
 * 就更新它。没在缓存里的不凭空创建 —— 那会把「本来不读这条」的页面也拖进来。
 */
/** 整族。删掉一条、或只回 job 的 mutation 用它一次性作废列表与画板格。 */
export const sequenceAllKey = () => ["sequences"] as const;

export const sequenceListKey = (projectId: string) => ["sequences", projectId] as const;

export const sequenceCellKey = (sequenceId: string) => ["sequences", "board-cell", sequenceId] as const;

export function writeSequence(qc: QueryClient, sequence: Sequence): void {
  qc.setQueryData<Sequence[]>(sequenceListKey(sequence.project_id), (old) =>
    old ? old.map((item) => (item.id === sequence.id ? sequence : item)) : old,
  );
  if (qc.getQueryData(sequenceCellKey(sequence.id))) {
    qc.setQueryData(sequenceCellKey(sequence.id), sequence);
  }
}
