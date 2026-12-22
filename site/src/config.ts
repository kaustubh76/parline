/** Site settings that differ per deployment (Vite env, set at build time). */

const repo = import.meta.env.VITE_REPO_URL?.trim();

/** Public repository URL; null until the repository is published (the Source button and
 * the git+ install line stay hidden until then). An empty value counts as unset. */
export const REPO_URL: string | null = repo && repo.length > 0 ? repo : null;

export const START_URL = "/start/";
