/**
 * Export the loaded trace as a `.tracelab.json` recording, or import one. A refused file
 * is reported in the failure banner and leaves the loaded trace untouched.
 */
import { Download, Upload } from "lucide-react";
import { useRef } from "react";
import { RecordingError } from "../../api/recording";
import { IconButton } from "../../components/IconButton";
import { selectIsLive, traceStore, useTrace } from "../../session/traceStore";
import { workspaceStore } from "../../session/workspaceStore";
import { canExport, currentRecording, downloadRecording, importRecording, readRecordingFile } from "./recordingIo";

async function importFile(file: File): Promise<void> {
  const { reportImportFailure } = traceStore.getState();
  try {
    importRecording(await readRecordingFile(file), (message) => window.confirm(message));
  } catch (error) {
    if (error instanceof RecordingError) reportImportFailure(error.message);
    else if (error instanceof DOMException) reportImportFailure(`The file could not be read (${error.message}).`);
    else throw error;
  }
}

export function RecordingMenu() {
  const exportable = useTrace(canExport);
  const live = useTrace(selectIsLive);
  const inputRef = useRef<HTMLInputElement | null>(null);

  return (
    <div className="flex items-center gap-1">
      <IconButton
        label="Export recording"
        icon={<Download className="size-4" />}
        disabled={!exportable}
        onClick={() => {
          const recording = currentRecording(traceStore.getState(), workspaceStore.getState());
          if (recording) downloadRecording(recording);
        }}
      />
      <IconButton
        label="Import recording"
        icon={<Upload className="size-4" />}
        disabled={live}
        onClick={() => {
          inputRef.current?.click();
        }}
      />
      <input
        ref={inputRef}
        type="file"
        accept=".json,application/json"
        aria-label="Recording file"
        tabIndex={-1}
        className="sr-only"
        onChange={(event) => {
          const file = event.target.files?.[0];
          // Cleared so that choosing the same file again fires another change.
          event.target.value = "";
          if (file) void importFile(file);
        }}
      />
    </div>
  );
}
