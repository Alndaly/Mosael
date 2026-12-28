// 中文文案表:各分区按原先的先后拼起来(键序不变)。分区与 ../en-US/ 同名文件一一对应、键集相同。
import { agentHooks } from "./agentHooks";
import { agentMemory } from "./agentMemory";
import { agentSkills } from "./agentSkills";
import { studioModels } from "./studioModels";
import { studioCreative } from "./studioCreative";
import { aiStudio } from "./aiStudio";
import { assetLibrary } from "./assetLibrary";
import { browserTools } from "./browserTools";
import { bulkSelection } from "./bulkSelection";
import { canvasMarkers } from "./canvasMarkers";
import { community } from "./community";
import { desktop } from "./desktop";
import { localServices } from "./localServices";
import { mediaLibrary } from "./mediaLibrary";
import { nodeToolbar } from "./nodeToolbar";
import { otherUi } from "./otherUi";
import { plugins } from "./plugins";
import { publish } from "./publish";
import { scene3d } from "./scene3d";
import { shell } from "./shell";
import { transcription } from "./transcription";
import { workflowTriggers } from "./workflowTriggers";

export const zhCN = {
  ...scene3d,
  ...shell,
  ...mediaLibrary,
  ...agentMemory,
  ...agentSkills,
  ...agentHooks,
  ...bulkSelection,
  ...publish,
  ...nodeToolbar,
  ...otherUi,
  ...aiStudio,
  ...studioModels,
  ...studioCreative,
  ...plugins,
  ...localServices,
  ...canvasMarkers,
  ...desktop,
  ...community,
  ...assetLibrary,
  ...browserTools,
  ...workflowTriggers,
  ...transcription,
} as const;
