import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import react from "@vitejs/plugin-react";
import { loadEnv, type Plugin } from "vite";
import { defineConfig } from "vitest/config";
import { MEASURED, scriptedDataProblem } from "./src/lib/sources.ts";

const root = import.meta.dirname;

/** Open Graph / Twitter tags need absolute URLs, which only exist once the site has a
 * home: VITE_SITE_URL at build time. Without it they stay root-relative. */
function socialMeta(siteUrl: string | undefined): Plugin {
  const base = (siteUrl ?? "").replace(/\/+$/, "");
  return {
    name: "parline-social-meta",
    transformIndexHtml(html, ctx) {
      const page = ctx.path.startsWith("/start") ? "/start/" : "/";
      const title = /<title>([^<]*)<\/title>/.exec(html)?.[1] ?? "Parline";
      const description = /<meta name="description" content="([^"]*)"/.exec(html)?.[1] ?? "";
      const tags: [string, string, string][] = [
        ["property", "og:type", "website"],
        ["property", "og:site_name", "Parline"],
        ["property", "og:title", title],
        ["property", "og:description", description],
        ["property", "og:image", `${base}/og.png`],
        ["property", "og:image:width", "1200"],
        ["property", "og:image:height", "630"],
        ["property", "og:image:alt", "Parline: what should this agent run have cost? A waterfall from par to actual."],
        ...(base ? [["property", "og:url", `${base}${page}`] as [string, string, string]] : []),
        ["name", "twitter:card", "summary_large_image"],
        ["name", "twitter:title", title],
        ["name", "twitter:description", description],
        ["name", "twitter:image", `${base}/og.png`],
      ];
      return tags.map(([attr, key, content]) => ({ tag: "meta", attrs: { [attr]: key, content }, injectTo: "head" as const }));
    },
  };
}

/** The two fonts the first paint needs (display headline, body text), preloaded by the HTML
 * so they arrive with the JS instead of after it: the page renders on the client, so the
 * browser would otherwise find them only once the hero exists, and swap them in with a
 * layout shift. Build only: the dev server serves fonts from node_modules. */
const PRELOAD_FONTS = ["bricolage-grotesque-latin-wdth-normal.woff2", "instrument-sans-latin-wght-normal.woff2"];

function fontPreload(): Plugin {
  return {
    name: "parline-font-preload",
    apply: "build",
    transformIndexHtml() {
      return PRELOAD_FONTS.map((f) => ({
        tag: "link",
        attrs: { rel: "preload", href: `/fonts/${f}`, as: "font", type: "font/woff2", crossorigin: "" },
        injectTo: "head" as const,
      }));
    },
  };
}

/** The deploy build (it alone sets VITE_SITE_URL) ships only real runs: the hero, the traces
 * and the statements must come from the collection, never from scripted or generated runs
 * (src/lib/sources.ts). PARLINE_ALLOW_SCRIPTED=1 overrides it, loudly; local and CI builds
 * (no VITE_SITE_URL) are unaffected. */
function realDataOnly(siteUrl: string | undefined, allowScripted: boolean): Plugin {
  return {
    name: "parline-real-data-only",
    apply: "build",
    buildStart() {
      if (!siteUrl) return;
      const docs: Record<string, unknown> = {};
      for (const file of MEASURED) {
        try {
          docs[file] = JSON.parse(readFileSync(resolve(root, "src/data", file), "utf8"));
        } catch {
          docs[file] = undefined;
        }
      }
      const problem = scriptedDataProblem(docs);
      if (!problem) return;
      if (allowScripted) this.warn(`PARLINE_ALLOW_SCRIPTED is set: shipping data that is not real.\n${problem}`);
      else this.error(problem);
    },
  };
}

// Two real pages, so any static host serves /start/ without rewrites. Other HTML files
// (kitchen/) are served by the dev server only: they are not build inputs.
export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, root, "VITE_");
  return {
    plugins: [
      react(), socialMeta(env.VITE_SITE_URL), fontPreload(),
      realDataOnly(env.VITE_SITE_URL, process.env.PARLINE_ALLOW_SCRIPTED === "1"),
    ],
    build: {
      target: "es2022",
      // No source maps: a deploy publishes the built site, never its source.
      sourcemap: false,
      rolldownOptions: {
        input: {
          main: resolve(root, "index.html"),
          start: resolve(root, "start/index.html"),
        },
        output: {
          // Fonts keep stable names (outside /assets, so not under the immutable cache rule),
          // which lets the HTML preload them; everything else stays content-hashed.
          assetFileNames: (info) =>
            (info.names[0] ?? "").endsWith(".woff2") ? "fonts/[name][extname]" : "assets/[name]-[hash][extname]",
        },
      },
    },
    test: {
      environment: "jsdom",
      setupFiles: ["./src/test/setup.ts"],
      include: ["src/**/*.test.{ts,tsx}"],
      css: false,
      // jsdom renders plus axe scans take 1-2 s alone and run ~2.5x slower on a shared CI
      // box, past vitest's 5 s default; a hung test still fails, at 20 s.
      testTimeout: 20_000,
    },
  };
});
