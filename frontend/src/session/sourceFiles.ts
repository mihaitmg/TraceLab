/**
 * The seam between recorded source files and editor buffers. Breakpoints, coverage and
 * run-to-cursor targets are keyed by `(file, line)`; a recorded frame's `source_file` (a
 * sandbox path) reaches a buffer only through a `FileMapper`.
 */

export interface SourceLocation {
  /** The editor buffer's name. */
  file: string;
  /** 1-based line. */
  line: number;
}

/** The buffer name of a workspace that never named its source. */
export const DEFAULT_SOURCE_NAME = "main.c";

export type FileMapper = (recordedFile: string) => string;

/** A run compiles exactly one source today, so every recorded file is that buffer. */
export function singleSourceMapper(bufferFile: string): FileMapper {
  return () => bufferFile;
}
