import type { ComponentChildren } from "preact";
import type { State } from "./types.ts";

export type Tone = State | "new";

// A box drawn from three faces. The colour says how the job ended; the word is always written on it too.
export function Crate({ tone, children, class: more = "" }: { tone: Tone; children: ComponentChildren; class?: string }) {
  return (
    <div class={`crate ${tone} ${more}`}>
      <i class="top" aria-hidden="true" />
      <i class="side" aria-hidden="true" />
      <div class="front">{children}</div>
    </div>
  );
}
