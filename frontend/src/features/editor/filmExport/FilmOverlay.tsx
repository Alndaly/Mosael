import type { Clip, TextCatalog } from "@/api/client";
import { clipEnd } from "@/domain/timeline/geometry";
import type { AiLabelSpec, Film, FilmMoment } from "@/features/editor/filmExport/film";
import { stackedSubtitleText, subtitleFrames, textLayers } from "@/features/editor/playback/textLayers";
import { SceneSubtitle, SceneTitle } from "@/features/editor/SceneText";
import { readSubtitleStyle } from "@/features/editor/subtitleStyle";

const isOn = (clip: Clip, { shown }: FilmMoment) => clip.timeline_start <= shown && shown < clipEnd(clip);

/** 画面上面的字:字幕、花字(和监视器同一对组件),以及只有成片才有的「AI 生成」标识。 */
export function FilmOverlay({ sequence, moment, aiLabels, catalog }: {
  sequence: Film["sequence"];
  moment: FilmMoment;
  aiLabels: AiLabelSpec[];
  catalog: TextCatalog;
}) {
  const { subtitles, titles, subtitleLanes } = textLayers(sequence.tracks ?? []);
  const subtitle = stackedSubtitleText(subtitles.filter((clip) => isOn(clip, moment)), subtitleLanes);
  const subtitleStyle = readSubtitleStyle(sequence.subtitle_style as Record<string, unknown>);
  const moves = subtitleStyle.animation.in || subtitleStyle.animation.out;
  return (
    <>
      {subtitle && (
        <SceneSubtitle
          data-film-text=""
          text={subtitle}
          style={subtitleStyle}
          at={moment.at}
          frame={moves ? subtitleFrames(subtitles, subtitleLanes).find((one) => one.start <= moment.shown && moment.shown < one.end) : undefined}
          size={sequence}
          animations={catalog.animations}
        />
      )}
      {titles.filter((clip) => isOn(clip, moment)).map((clip) => (
        <SceneTitle key={clip.id} data-film-text={clip.id} clip={clip} at={moment.at} frameWidth={sequence.width} animations={catalog.animations} />
      ))}
      {aiLabels.filter((one) => one.start <= moment.shown && moment.shown < one.start + one.duration).map((one) => (
        <AiLabel key={one.placement} spec={one} />
      ))}
    </>
  );
}

/**
 * 半透明深色底框 + 白字,压在纯黑、纯白、花哨的画面上都读得出。不用描边:浏览器的描边骑在字形轮廓上画,小字号下黑边
 * 把白芯吃掉大半。
 */
function AiLabel({ spec }: { spec: AiLabelSpec }) {
  return (
    <div
      style={{
        position: "absolute", top: spec.margin, [spec.placement === "top_left" ? "left" : "right"]: spec.margin,
        whiteSpace: "pre", fontSize: spec.font_size, lineHeight: 1.2, fontWeight: 700, color: "#ffffff",
        fontFamily: 'system-ui, -apple-system, "PingFang SC", "Microsoft YaHei", "Helvetica Neue", sans-serif',
        padding: "0.12em 0.25em", borderRadius: "0.25em", background: "rgba(0,0,0,0.55)",
      }}
    >
      {spec.text}
    </div>
  );
}
