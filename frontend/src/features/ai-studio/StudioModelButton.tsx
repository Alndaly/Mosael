import React from "react";
import { Boxes } from "lucide-react";
import { useIsDeploymentAdmin } from "@/app/auth";
import { useI18n } from "@/app/preferences";
import { Button } from "@/components/ui/button";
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
      <Button variant="ghost" size="xs" onClick={() => setOpen(true)}>
        <Boxes />
        {t("studioModelTitle")}
      </Button>
      {open && (
        <React.Suspense fallback={null}>
          <Center {...props} close={() => setOpen(false)} />
        </React.Suspense>
      )}
    </>
  );
}
