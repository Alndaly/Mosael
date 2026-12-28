import React from "react";
import { Boxes } from "lucide-react";
import { useIsDeploymentAdmin } from "@/app/auth";
import { useI18n } from "@/app/preferences";
import { IconButton } from "@/components/ui/icon-button";
import type { StudioCenterProps } from "./StudioModelCenter";

const Center = React.lazy(() => import("./StudioModelCenter"));

/** Opening the manager is the only action that initiates local discovery. */
export function StudioModelButton(props: Omit<StudioCenterProps, "close">) {
  const [open, setOpen] = React.useState(false);
  const t = useI18n();
  const admin = useIsDeploymentAdmin();
  if (!admin) return null;
  return (
    <>
      <IconButton variant="ghost" size="icon-xs" label={t("studioModelTitle")}
        aria-haspopup="dialog" aria-expanded={open} onClick={() => setOpen(true)}>
        <Boxes />
      </IconButton>
      {open && (
        <React.Suspense fallback={null}>
          <Center {...props} close={() => setOpen(false)} />
        </React.Suspense>
      )}
    </>
  );
}
