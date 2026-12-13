/** The top bar's *Export report* button; the dialog and every formatter load on first open. */
import { FileText } from "lucide-react";
import { lazy, Suspense, useState } from "react";
import { IconButton } from "../../../components/IconButton";

const ExportReportDialog = lazy(() => import("./ExportReportDialog"));

export function ExportReportButton() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <IconButton
        label="Export report"
        icon={<FileText className="size-4" />}
        onClick={() => {
          setOpen(true);
        }}
      />
      {open && (
        <Suspense fallback={null}>
          <ExportReportDialog
            onClose={() => {
              setOpen(false);
            }}
          />
        </Suspense>
      )}
    </>
  );
}
