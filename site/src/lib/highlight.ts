/**
 * highlight.js core with only the three grammars the site shows (Python, shell, JSON):
 * a fraction of the full bundle. Output is HTML-escaped by highlight.js itself.
 */
import hljs from "highlight.js/lib/core";
import bash from "highlight.js/lib/languages/bash";
import json from "highlight.js/lib/languages/json";
import python from "highlight.js/lib/languages/python";

hljs.registerLanguage("python", python);
hljs.registerLanguage("bash", bash);
hljs.registerLanguage("json", json);

export type CodeLanguage = "python" | "bash" | "json" | "text";

const escape = (s: string) =>
  s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

export function highlight(code: string, language: CodeLanguage): string {
  if (language === "text") return escape(code);
  return hljs.highlight(code, { language, ignoreIllegals: true }).value;
}

/** Indexes of lines that differ from the previous version (for the change flash). */
export function changedLines(before: string | null, after: string): number[] {
  if (before === null || before === after) return [];
  const a = before.split("\n");
  return after.split("\n").flatMap((line, i) => (a[i] === line ? [] : [i]));
}
