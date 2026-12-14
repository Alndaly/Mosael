import React from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2 } from "lucide-react";
import { toast } from "sonner";

import { getCodingSandbox, setCodingSandboxImages, type CodingSandboxSettings } from "@/api/client";
import { errorText } from "@/api/errorMessage";
import { codingSandboxKeys } from "@/api/queryKeys";
import { useI18n } from "@/app/preferences";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ADMIN_CARD, AdminRow, AdminRowState, AdminSection } from "./adminLayout";

/** 两种项目(后端 domain/coding_sandbox/images.KINDS):有 package.json 的按 node,其余按 python。 */
const KINDS = [
  { kind: "python", label: "codingSandboxPythonImage" },
  { kind: "node", label: "codingSandboxNodeImage" },
] as const;

/**
 * 编码沙箱(ADR 0126 决定 5):智能体把项目拷一份进容器里改、跑测试,改完一张卡落回去。
 *
 * 镜像跑在**这台机器**的 Docker 上,所以是部署设置,放在「引擎」里和 FFmpeg 那些挨着。第一行说这台机器上有没有 Docker ——
 * 没有的话智能体拿不到这组工具(照旧在信任目录里直接改),镜像设了也用不上,但照样能先设好。
 * 每种项目一行:空着就用缺省(输入框里的占位);填成和缺省一样的,后端也当没改。
 */
export function CodingSandboxSection() {
  const t = useI18n();
  const settings = useQuery({ queryKey: codingSandboxKeys.settings(), queryFn: getCodingSandbox });
  const data = settings.data;
  return (
    <AdminSection id="coding-sandbox" title={t("codingSandboxTitle")} description={t("codingSandboxDesc")}>
      <div className={ADMIN_CARD}>
        <AdminRow label={t("codingSandboxRuntime")} description={t(data?.runtime ? "codingSandboxRuntimeReady" : "codingSandboxRuntimeMissing")}>
          {data?.runtime ? (
            <AdminRowState tone="success" icon={<CheckCircle2 size={14} />}>
              {data.runtime}
            </AdminRowState>
          ) : data ? (
            <AdminRowState>{t("codingSandboxRuntimeNone")}</AdminRowState>
          ) : null}
        </AdminRow>
        {KINDS.map(({ kind, label }) => (
          <ImageRow key={kind} kind={kind} label={t(label)} settings={data} />
        ))}
      </div>
    </AdminSection>
  );
}

function ImageRow({ kind, label, settings }: { kind: string; label: string; settings: CodingSandboxSettings | undefined }) {
  const t = useI18n();
  const qc = useQueryClient();
  const fallback = settings?.defaults[kind] ?? "";
  const saved = settings && settings.images[kind] !== fallback ? settings.images[kind] : "";
  const [draft, setDraft] = React.useState<string | null>(null);
  const current = draft ?? saved;
  const save = useMutation({
    mutationFn: (value: string) => setCodingSandboxImages({ ...settings?.images, [kind]: value || fallback }),
    onSuccess: (data) => {
      qc.setQueryData(codingSandboxKeys.settings(), data);
      setDraft(null);
      toast.success(t("saved"));
    },
    onError: (error) => toast.error(errorText(error)),
  });
  return (
    <AdminRow label={label} description={t("codingSandboxImageDesc").replace("{image}", fallback)}>
      <Input
        className="w-56 font-mono"
        aria-label={label}
        placeholder={fallback}
        value={current}
        disabled={!settings}
        onChange={(event) => setDraft(event.currentTarget.value)}
      />
      <Button disabled={!settings || current.trim() === saved} loading={save.isPending} onClick={() => save.mutate(current.trim())}>
        {t("save")}
      </Button>
    </AdminRow>
  );
}
