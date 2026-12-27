import React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useForm } from "react-hook-form";
import { zodResolver } from "@hookform/resolvers/zod";
import { z } from "zod";
import { CheckCircle2, CircleAlert } from "lucide-react";
import { toast } from "sonner";

import {
  cancelTtsModel,
  downloadTtsModel,
  getTtsConfig,
  listTtsModels,
  removeTtsModel,
  updateTtsConfig,
} from "@/api/client";
import { ttsKeys } from "@/api/queryKeys";
import { useI18n } from "@/app/preferences";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Form, FormField } from "@/components/ui/form";
import { Input } from "@/components/ui/input";
import { SETTINGS_FIELD_WIDTH } from "@/components/settings/settings-layout";
import type { TtsConfig, TtsEngine } from "@/api/domains/speech";
import { pollWhileUnsettled } from "@/lib/pollWhileUnsettled";
import { ADMIN_CARD, AdminRow, AdminSection } from "./adminLayout";
import { AdminDefaultMarker, AdminDefaultSelect, AdminOnlyOneNote, hasDefaultChoice } from "./defaultRow";
import { ModelDownloadRow } from "./ModelDownloadRow";
import { ConfirmDialog } from "@/components/app/modals";

type ConfigForm = Pick<TtsConfig, "engine" | "python_path">;

/** 权重表的一个能力分区:组头(小标题 + 一句说明)+ 组里的「默认」那一个控件 + 那一组的行。
 *  分组**只**是渲染时的分区 —— 下载、状态、进度、失败、重试仍是同一份 ModelDownloadRow 和同一个 mutation。
 *  「默认」永远在组说明之后、列表之前(和转写那一节同一个位置),而且只属于这一组 —— 克隆引擎的默认
 *  不该挂在含预置音色引擎的整节顶上。
 *
 *  间距和 `AdminSection` 同一档(`gap-3`):转写、人声分离、降噪那几节里「默认」卡和列表卡隔 12px,
 *  这里是同一种结构,不能因为多包了一层就成了 8px —— 截图上一眼就能看出这一节"挤"。 */
function EngineGroup({
  kind,
  title,
  description,
  before,
  children,
}: {
  kind: "clone" | "preset";
  title: string;
  description: string;
  /** 组说明之后、列表之前的那一行(默认行 / 只有一种实现时的那句话)。 */
  before?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <section data-engine-group={kind} aria-label={title} className="grid min-w-0 gap-3">
      <div className="grid min-w-0 gap-0.5">
        <h3 className="m-0 text-ui-sm font-semibold leading-snug">{title}</h3>
        <p className="m-0 text-ui-xs leading-normal text-muted-foreground">{description}</p>
      </div>
      {before}
      <div className={ADMIN_CARD}>{children}</div>
    </section>
  );
}

/** 管理 → 引擎 → 语音合成引擎:选默认克隆引擎、指定装了引擎的 Python 解释器,并下载引擎权重。这几项存在整台部署
    共用的那一行 TtsConfig 里,写入只给部署管理员(routes/voices.set_tts_config:解释器路径会进子进程的 argv;
    下载同理),所以在管理页。**模型下载源不在这里**:本机识别(NSFW)、Mosael 起的本机 ComfyUI 下模型读的也是它,
    它是这一页顶上「下载源」里的一行(体检 UM-16)。 */
export function VoiceCloneSection() {
  const t = useI18n();
  const qc = useQueryClient();
  const config = useQuery({
    queryKey: ttsKeys.config(),
    queryFn: getTtsConfig,
    // 解释器探测是后台跑的(要起子进程 import f5_tts,实测 7 秒),所以这个接口**不等**它,
    // 先回「还没测」。没测完就隔一会儿再问一次,否则那句「已就绪 · 解释器 …」永远补不上。
    refetchInterval: (query) => (query.state.data && query.state.data.worker_checked === false ? 1500 : false),
  });
  const models = useQuery({
    queryKey: ttsKeys.models(),
    queryFn: listTtsModels,
    refetchInterval: (query) => pollWhileUnsettled(query.state.data),
  });

  const form = useForm<ConfigForm>({
    resolver: zodResolver(
      z.object({
        engine: z.string(),
        python_path: z.string(),
      }),
    ),
    defaultValues: { engine: "", python_path: "" },
  });

  const { reset } = form;
  const applyConfig = React.useCallback((data: TtsConfig, keepDirtyValues = false) => {
    reset({ engine: data.engine, python_path: data.python_path }, { keepDirtyValues });
  }, [reset]);

  React.useEffect(() => {
    // 后台探测或卸载模型会刷新默认引擎，但不能覆盖正在输入的解释器路径。
    if (config.data) applyConfig(config.data, true);
  }, [config.data, applyConfig]);

  const refreshEngines = () => {
    void qc.invalidateQueries({ queryKey: ttsKeys.config() });
    void qc.invalidateQueries({ queryKey: ttsKeys.models() });
    void qc.invalidateQueries({ queryKey: ttsKeys.engines() });
  };
  const onSaved = (saved: TtsConfig) => {
    applyConfig(saved);
    qc.setQueryData(ttsKeys.config(), saved);
    refreshEngines();
  };
  const save = useMutation({
    mutationFn: (values: ConfigForm) => updateTtsConfig(values),
    onSuccess: (saved) => {
      onSaved(saved);
      toast.success(t("saved"));
    },
    onError: (error: Error) => toast.error(error.message),
  });
  const submit = form.handleSubmit((values) => save.mutate(values));

  // 切换默认引擎时一并保存用户输入的解释器路径。
  const makeDefault = useMutation({
    mutationFn: (engineId: string) => updateTtsConfig({ ...form.getValues(), engine: engineId }),
    // 用写入的回读立即同步 engine，避免紧接着保存解释器时把旧默认写回去。
    onSuccess: onSaved,
    onError: (error: Error) => toast.error(error.message),
  });

  const download = useMutation({
    // 下载和重试读后端配置，有改动时先保存。
    mutationFn: async (id: string) => {
      if (form.formState.isDirty) {
        await save.mutateAsync(form.getValues());
      }
      return downloadTtsModel(id);
    },
    onSuccess: () => void qc.invalidateQueries({ queryKey: ttsKeys.models() }),
    onError: (error: Error) => toast.error(error.message),
  });
  // **只看这一个引擎自己在不在下**,不看别人。它们各有各的 venv 和权重目录、跑在各自的
  // 一次性子进程里,同时装不会互相弄坏 —— 而"一个在下,所有按钮都变灰"此前正是这么来的。
  const [removeTarget, setRemoveTarget] = React.useState<string | null>(null);
  const remove = useMutation({
    mutationFn: (id: string) => removeTtsModel(id),
    onSuccess: () => {
      setRemoveTarget(null);
      refreshEngines();
      toast.success(t("modelRemoved"));
    },
    onError: (error: Error) => toast.error(error.message),
  });
  const cancel = useMutation({
    mutationFn: (id: string) => cancelTtsModel(id),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ttsKeys.models() });
      toast.success(t("ttsDownloadCancelled"));
    },
    onError: (error: Error) => toast.error(error.message),
  });
  const startingId = download.isPending ? download.variables : null;
  const unsaved = form.formState.isDirty;
  // 与配音面板共用 /api/tts/models 的能力标记，同一系列的不同模型也可能分属两组。
  const engineModels = models.data ?? [];
  const cloneModels = engineModels.filter((model) => model.clones_voices);
  const presetModels = engineModels.filter((model) => !model.clones_voices);
  // 横幅和下载卡片读同一行。目录尚未返回或默认已清空时不猜测运行状态。
  const selected = form.watch("engine");
  const row = cloneModels.find((item) => item.id === selected);
  // **解释器就绪 ≠ 能合成出真实音色**:前者只证明 `import f5_tts` 通得过,后者还要权重在盘上。
  const weightsReady = row?.status === "installed";
  const runtimeReady = Boolean(row?.runtime_ready);
  // 探测是后台跑的。**"还不知道"不能显示成"不行"** —— 那会让人去重下一个已经在盘上的模型。
  const runtimeChecking = Boolean(row) && !row?.runtime_checked;
  const ready = runtimeReady && weightsReady;
  // 模型行决定是否就绪。配置里的解释器只代表已保存的默认引擎，探测确认可用后才展示路径。
  const showsPython = ready && selected === config.data?.engine && config.data.worker_checked
    && config.data.worker_ready && Boolean(config.data.worker_python);

  // 默认克隆引擎 = TtsConfig.engine 这一个字段。它的**唯一写入口**是克隆组顶上那个选择器;
  // 配置/权重表还没到(options = undefined)时那个控件什么都不画(见 defaultRow)。
  const cloneOptions = config.data
    ? cloneModels.map((model) => ({
        id: model.id,
        label: model.label,
        //: 设默认看的是权重在不在盘上(status);运行环境探没探完是另一件事。
        installed: model.status === "installed",
      }))
    : undefined;
  const savedClone = cloneModels.some((model) => model.id === config.data?.engine) ? config.data?.engine : undefined;
  // **同一个渲染器给两组用** —— 两组只是分区,不是两套下载/状态逻辑。
  const renderModelRow = (model: TtsEngine) => {
    const busy = startingId === model.id || model.status === "downloading";
    const preset = !model.clones_voices;
    // 默认只属于克隆引擎,而且只在这一组有 ≥2 个候选时才存在(见 defaultRow);配置还没到就不猜。
    const canSetDefault = !preset && Boolean(config.data) && hasDefaultChoice(cloneModels.length);
    return (
      <div key={model.id}>
        <ModelDownloadRow
          model={model}
          noRuntimeText={t("voiceModelNoRuntime")}
          busy={busy}
          // **禁用了就要说为什么。** 按钮此前只是静静地变灰 —— 用户看到的是"点了没反应",
          // 而不是"这一个正在下"。和「重试点不动」是同一类:不给理由的禁用等于坏掉。
          busyReason={t("ttsThisDownloading")}
          actionHint={unsaved ? t("ttsSaveAndDownload") : undefined}
          // 已默认只是名字右边**一枚 badge**,不可点、也不占右边状态槽:改默认在克隆组顶上那个
          // 选择器里(唯一可写处)。
          tags={canSetDefault && config.data?.engine === model.id ? <AdminDefaultMarker /> : null}
          onDownload={() => download.mutate(model.id)}
          onCancel={busy ? () => cancel.mutate(model.id) : undefined}
          onRemove={model.status === "installed" ? () => setRemoveTarget(model.id) : undefined}
        />
        {/* 预置音色在配音或创作页选择，不能设为默认克隆引擎。 */}
        {preset && (
          <p className="m-0 px-4 pb-3 text-ui-xs leading-normal text-muted-foreground">
            {t("voiceClonePickElsewhere")}
          </p>
        )}
      </div>
    );
  };

  return (
    <AdminSection id="engine-clone" title={t("voiceCloneTitle")} description={t("voiceCloneDesc")}>
      {config.data && row && (
        <Alert variant={ready || runtimeChecking ? "default" : "destructive"}>
          {ready ? <CheckCircle2 size={14} /> : <CircleAlert size={14} />}
          <AlertDescription>
            {ready
              ? showsPython
                ? t("voiceCloneReady").replace("{python}", config.data.worker_python)
                : t("voiceCloneReadyOther").replace("{engine}", row.label)
              : runtimeChecking
                ? t("runtimeChecking")
                : runtimeReady
                  ? t("voiceCloneWeightsMissing").replace("{engine}", row.label)
                  : t("voiceCloneNotReady").replace("{engine}", row.label)}
          </AlertDescription>
        </Alert>
      )}

      <Form {...form}>
        <form className={ADMIN_CARD} onSubmit={submit} noValidate>
          {/* **默认只在这一组顶上那个选择器里设,那是唯一可写处**(见 defaultRow)。表单里的
              `engine` 只是把已保存的默认原样带回去保存(它没有可改的控件),所以同一个默认
              不会有两个写入口。 */}
          <FormField
            control={form.control}
            name="python_path"
            render={({ field }) => (
              <AdminRow label={t("voiceCloneInterpreter")} description={t("voiceCloneInterpreterHint")}>
                {/* 控件格:输入框 + 保存 —— **和「FFmpeg 路径」那一行同一个语法**。此前保存飘在
                    节头,不属于任何一行,读的人得先猜它存的是哪张表单。保存是这张 `<form>` 的
                    提交键,所以写 `type="submit"`(棘轮:design/buttonTypes);尺寸用默认档,
                    和旁边的输入框一样高(棘轮:design/controlRhythm)。
                    「改了还没保存」讲的是**这个表单**的状态,所以只说一次、贴在这颗保存下面
                    (此前每张引擎卡片下面各挂一遍,同一句话一屏两三次,像是每个引擎各自出了问题)。 */}
                <div className="flex min-w-0 flex-col items-end gap-1">
                  <div className="flex min-w-0 items-center gap-2">
                    <Input
                      className={SETTINGS_FIELD_WIDTH}
                      aria-label={t("voiceCloneInterpreter")}
                      placeholder="/path/to/venv/bin/python"
                      readOnly={!config.data || save.isPending || makeDefault.isPending}
                      {...field}
                    />
                    <Button type="submit" loading={save.isPending} disabled={!config.data || makeDefault.isPending}>
                      {t("save")}
                    </Button>
                  </div>
                  {unsaved && (
                    <small className="max-w-72 text-right text-ui-xs leading-normal text-muted-foreground">
                      {t("ttsSaveAndDownload")}
                    </small>
                  )}
                </div>
              </AdminRow>
            )}
          />
          {/* pip 镜像、模型下载源不在这里 —— 它们是这一页顶上的「下载源」。转写、人声分离装依赖读的也是 pip 那一行,
              本机识别、本机 ComfyUI 下模型读的也是模型下载源;挂在克隆名下时,想给它们换源的人得来「声音克隆」里找。 */}
        </form>
      </Form>

      {engineModels.length > 0 && (
        <div className="grid min-w-0 gap-4">
          {cloneModels.length > 0 && (
            <EngineGroup
              kind="clone"
              title={t("voiceCloneGroupClones")}
              description={t("voiceCloneGroupClonesDesc")}
              before={
                <AdminDefaultSelect
                  label={t("voiceCloneEngine")}
                  options={cloneOptions}
                  value={savedClone}
                  placeholder={t("defaultNotSet")}
                  disabled={makeDefault.isPending || save.isPending}
                  onChange={(id) => makeDefault.mutate(id)}
                />
              }
            >
              {cloneModels.map(renderModelRow)}
            </EngineGroup>
          )}
          {presetModels.length > 0 && (
            <EngineGroup
              kind="preset"
              title={t("voiceCloneGroupPreset")}
              description={t("voiceCloneGroupPresetDesc")}
              before={<AdminOnlyOneNote optionCount={models.data ? presetModels.length : undefined} />}
            >
              {presetModels.map(renderModelRow)}
            </EngineGroup>
          )}
        </div>
      )}
      <ConfirmDialog
        open={removeTarget !== null}
        title={t("modelRemoveTitle")}
        body={t("ttsModelRemoveBody")}
        pending={remove.isPending}
        confirmLabel={t("delete")}
        onCancel={() => setRemoveTarget(null)}
        onConfirm={() => removeTarget && remove.mutate(removeTarget)}
      />
    </AdminSection>
  );
}
