/**
 * The report as one JSON bundle: every derived figure plus the raw audit and profile
 * responses, under a versioned envelope. Trace frames are not embedded (a recording file
 * is the format for those); the trace section carries its analytics and terminal event.
 */
import { type AuditResponse, type ProfileResponse, SCHEMA_VERSION } from "../../../api/contracts";
import type { ReportData } from "../model/buildReport";

export const REPORT_FORMAT = "tracelab.report";
export const REPORT_VERSION = 1;

export interface RawResults {
  audit?: AuditResponse;
  profile?: ProfileResponse;
}

export function renderJson(data: ReportData, raw: RawResults): string {
  const { options, ...rest } = data;
  const bundle = {
    format: REPORT_FORMAT,
    report_version: REPORT_VERSION,
    schema_version: SCHEMA_VERSION,
    ...rest,
    options: { sections: [...options.sections], appendices: [...options.appendices] },
    raw,
  };
  return `${JSON.stringify(bundle, null, 2)}\n`;
}
