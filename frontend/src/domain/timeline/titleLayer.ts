/**
 * 花字落在哪条轨:一条**花字图层** —— 没锁、上面只有花字(没有画面素材)的视频轨,而且要放的那段时间是空的。
 *
 * 只看「这条轨上有没有素材」不够:放下是覆盖,挑一条那段时间已经有花字的图层,会把那条花字切掉一截。
 * 找不到就由调用方新建一条视频轨(新视频轨默认在最上面,压在画面之上)。
 */

import { clipEnd, type ClipLike } from "@/domain/timeline/geometry";

export interface TitleLayerTrack {
  id: string;
  kind: string;
  locked?: boolean;
  clips?: readonly (ClipLike & { asset_id?: string | null })[];
}

/** 每段 [start, end) 都空着的那条花字图层;按轨道次序(从上到下)取第一条。 */
export function freeTitleLayer<T extends TitleLayerTrack>(
  tracks: readonly T[],
  spans: readonly { start: number; end: number }[],
): T | undefined {
  return tracks.find((track) => {
    if (track.kind !== "video" || track.locked) return false;
    const clips = track.clips ?? [];
    if (clips.some((clip) => clip.asset_id)) return false;
    return spans.every(({ start, end }) => clips.every((clip) => clipEnd(clip) <= start || clip.timeline_start >= end));
  });
}
