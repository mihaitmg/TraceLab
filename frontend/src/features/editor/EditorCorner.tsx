/**
 * The editor's top-right controls: the heat mode toggle and, while a trace is loaded, the
 * replay lock. One positioned row lays them out side by side; positioned separately they
 * would sit on the same spot and the lock would cover the toggle.
 */
import { HeatModeToggle, type HeatModeToggleProps } from "./HeatModeToggle";
import { ReplayLock, type ReplayLockProps } from "./ReplayLock";

export interface EditorCornerProps {
  heat: HeatModeToggleProps;
  /** The replay lock's props while a trace is loaded, else `null`. */
  replay: ReplayLockProps | null;
}

export function EditorCorner({ heat, replay }: EditorCornerProps) {
  return (
    // Spans the pane between both insets and wraps there, so a narrow pane never pushes
    // the heat toggle past its left edge.
    <div data-testid="editor-corner" className="pointer-events-none absolute left-3 right-3 top-2 z-10 flex flex-wrap items-center justify-end gap-2">
      <div className="pointer-events-auto">
        <HeatModeToggle {...heat} />
      </div>
      {replay && <ReplayLock {...replay} />}
    </div>
  );
}
