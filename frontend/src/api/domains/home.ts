import { api } from "@/api/transport";

/** 今日诗词(首页那块)。取不到时首页用自己的本地精选,不在这里兜底。 */
export type DailyPoem = {
  text: string;
  author: string;
  source: string;
  dynasty: string;
};

export function getDailyPoem(): Promise<DailyPoem> {
  return api<DailyPoem>("/api/home/poem");
}
