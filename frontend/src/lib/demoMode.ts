/**
 * Static demo mode: a build (`vite build --mode demo`, see `.env.demo`) with no backend,
 * where each example replays its bundled recording and every action that needs the server
 * is replaced by an explanation. The flag is fixed at build time.
 */
export interface DemoEnv {
  VITE_DEMO_MODE?: string;
  VITE_REPOSITORY_URL?: string;
}

const UPSTREAM_REPOSITORY_URL = "https://github.com/mihaitmg/TraceLab";

export function isDemoMode(env: DemoEnv): boolean {
  return env.VITE_DEMO_MODE === "true";
}

/** The repository the demo links to; a fork's Pages build passes its own. */
export function repositoryUrl(env: DemoEnv): string {
  const override = env.VITE_REPOSITORY_URL?.trim() ?? "";
  return override === "" ? UPSTREAM_REPOSITORY_URL : override;
}

export const IS_DEMO_MODE: boolean = isDemoMode(import.meta.env);
export const REPOSITORY_URL: string = repositoryUrl(import.meta.env);
