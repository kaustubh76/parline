/// <reference types="vite/client" />

interface ImportMetaEnv {
  readonly VITE_REPO_URL?: string;
  /** Public site origin, for absolute og:image / og:url (build time). */
  readonly VITE_SITE_URL?: string;
}
