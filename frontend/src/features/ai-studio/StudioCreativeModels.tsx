import React from "react";
import { useIsDeploymentAdmin } from "@/app/auth";
import { useI18n } from "@/app/preferences";
import { Segmented } from "@/components/ui/segmented";
import { CreativeAudio, CreativeSpeech } from "./creative/CreativeAudio";
import { CreativePlugins, type CreativeVisualProps } from "./creative/CreativePlugins";
import type { VoicedOption } from "./voicedCreation";

type Section = "visual" | "speech" | "audio" | "documents";

export function StudioCreativeModels({ kind, voicedOptions = [], ...props }: CreativeVisualProps & {
  kind?: string;
  voicedOptions?: readonly VoicedOption[];
}) {
  const t = useI18n();
  const admin = useIsDeploymentAdmin();
  const [section, setSection] = React.useState<Section>(
    kind === "speech" || kind === "podcast" ? "speech" : kind === "audio" ? "audio" : "visual",
  );
  return (
    <div className="grid min-w-0 gap-3">
      <div className="overflow-x-auto">
        <Segmented<Section>
          value={section}
          size="sm"
          onValueChange={setSection}
          aria-label={t("creativeGroup")}
          options={[
            { value: "visual", label: t("creativeVisual") },
            { value: "speech", label: t("creativeSpeech") },
            { value: "audio", label: t("creativeAudio") },
            { value: "documents", label: t("creativeDocuments") },
          ]}
        />
      </div>
      {!admin && <p className="text-ui-xs text-muted-foreground">{t("creativeAdminHint")}</p>}
      <div className="grid min-w-0 gap-1">
        {section === "visual" && <CreativePlugins {...props} documents={false} />}
        {section === "speech" && <CreativeSpeech onSelect={props.onSelect} voicedOptions={voicedOptions} />}
        {section === "audio" && <CreativeAudio />}
        {section === "documents" && <CreativePlugins {...props} documents />}
      </div>
    </div>
  );
}
