import type { PlayState } from "./playground";
import { encodeState } from "./shareState";

/**
 * Send a run to the ledger playground through its #run= link: the Playground loads it on
 * hashchange, scrolls to itself and says so. An unchanged hash fires no hashchange, so in that
 * case the event is sent by hand (the hero's "Open in the playground" and the palette's
 * presets both come through here).
 */
export function sendToPlayground(state: PlayState): void {
  const hash = `#run=${encodeState(state)}`;
  if (window.location.hash === hash) window.dispatchEvent(new HashChangeEvent("hashchange"));
  else window.location.hash = hash;
}
