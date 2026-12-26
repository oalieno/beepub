/**
 * A book's highlights as a reader keeps them: the list, and what can be
 * done to it (add, restyle, note, remove, and heal an anchor the file's
 * rewriting moved). Shared by the text reader and the image pager, which
 * draw them each in its own way (`marks`).
 */
import type { Annotation } from "#lib/reader/annotations.ts";
import { verifyAnchors, type AnchorOptions } from "#lib/reader/anchor.ts";
import type { SyncBackend } from "#lib/reading/sync.ts";
import { toastStore } from "#lib/stores/toast.ts";
import type { HighlightOut } from "#lib/types.ts";
import * as m from "#lib/paraglide/messages.js";
import { sectionIndexFromCfi } from "./highlight-anchor";
import {
  HIGHLIGHT_COLORS,
  HIGHLIGHT_LINE_COLORS,
  parseHighlightColor,
} from "./highlight-style";

/** Where a reader draws its marks (AnnotationLayer, for one). */
export interface Marks {
  set(item: Annotation): void;
  delete(key: string): void;
  replaceAll(items: Annotation[]): void;
}

/** A passage chosen on the page. */
export interface Passage {
  cfi: string;
  text: string;
  prefix: string;
  suffix: string;
  sectionIndex: number | null;
}

// Last-used color+style (raw encoded, e.g. "blue:underline") — the plain
// highlighter button repeats it, the picker row overrides it.
const HIGHLIGHT_STYLE_KEY = "reader-highlight-style";

// The stored color string may carry a style suffix ("yellow:underline",
// see highlight-style.ts); resolve it to what is painted.
function annotationOf(h: HighlightOut): Annotation {
  const { color, style } = parseHighlightColor(h.color);
  const palette =
    style === "highlight" ? HIGHLIGHT_COLORS : HIGHLIGHT_LINE_COLORS;
  return {
    key: h.id,
    cfi: h.cfi_range,
    style: { kind: style, color: palette[color] ?? palette.yellow },
  };
}

/** Put a passage on the clipboard, and say so. */
export async function copyPassage(text: string) {
  if (!text) return;
  try {
    await navigator.clipboard.writeText(text);
    toastStore.success(m.highlight_copied());
  } catch {
    toastStore.error(m.highlight_copy_failed());
  }
}

export class Highlights {
  list: HighlightOut[] = $state([]);
  lastRaw = $state("yellow");
  /** The one whose note is being written. */
  noted: HighlightOut | null = $state(null);
  // Anchors that neither resolve nor heal — a jump goes to the section.
  #broken = new Set<string>();
  #healing: AbortController | null = null;

  #bookId: string;
  #sync: SyncBackend;
  #marks: () => Marks | null;
  #onchange: (list: HighlightOut[]) => void;
  #onbroken: (ids: string[]) => void;

  constructor(options: {
    bookId: string;
    sync: SyncBackend;
    marks: () => Marks | null;
    onchange: (list: HighlightOut[]) => void;
    /** Highlights whose anchor no longer resolves and could not be healed. */
    onbroken: (ids: string[]) => void;
  }) {
    this.#bookId = options.bookId;
    this.#sync = options.sync;
    this.#marks = options.marks;
    this.#onchange = options.onchange;
    this.#onbroken = options.onbroken;
    try {
      this.lastRaw = localStorage.getItem(HIGHLIGHT_STYLE_KEY) ?? "yellow";
    } catch {
      // storage unavailable: the default stands
    }
  }

  /** What is saved. A failure leaves the page readable without marks
   *  rather than blocking it. */
  load(): Promise<HighlightOut[]> {
    return this.#sync.listHighlights(this.#bookId).catch((e: unknown) => {
      console.error(e);
      return [] as HighlightOut[];
    });
  }

  show(list: HighlightOut[]) {
    this.list = list;
    this.#marks()?.replaceAll(list.map(annotationOf));
    this.#onchange(list);
  }

  /**
   * Verify every highlight's anchor against the book and heal the ones the
   * file rewrite moved: redraw, persist the new anchor, and report the
   * rest as broken so the list can say so.
   */
  async heal(
    book: Parameters<typeof verifyAnchors>[0],
    options: Omit<AnchorOptions, "signal"> = {},
  ) {
    if (this.list.length === 0) return;
    this.#healing?.abort();
    const { signal } = (this.#healing = new AbortController());
    try {
      const report = await verifyAnchors(
        book,
        this.list.map((h) => ({
          id: h.id,
          cfi: h.cfi_range,
          text: h.text,
          prefix: h.prefix,
          suffix: h.suffix,
          sectionIndex: h.section_index,
        })),
        { ...options, signal },
      );
      if (signal.aborted) return;
      for (const heal of report.healed) {
        const h = this.list.find((x) => x.id === heal.id);
        if (!h) continue;
        h.cfi_range = heal.cfi;
        h.section_index = heal.sectionIndex;
        this.#marks()?.set(annotationOf(h));
        // Silent by design: the writeback can 404 when the highlight was
        // deleted elsewhere meanwhile; the healed anchor still draws.
        this.#sync
          .updateHighlight(this.#bookId, heal.id, {
            cfi_range: heal.cfi,
            section_index: heal.sectionIndex,
          })
          .catch(() => {});
      }
      if (report.healed.length) {
        this.list = [...this.list];
        this.#onchange(this.list);
      }
      this.#broken = new Set(report.broken);
      if (report.broken.length) this.#onbroken(report.broken);
    } catch (e) {
      console.error(e);
    }
  }

  /** The section to go to for a highlight known to have lost its place;
   *  null when its own anchor is good. */
  sectionOfBroken(h: HighlightOut): number | null {
    return this.#broken.has(h.id)
      ? (h.section_index ?? sectionIndexFromCfi(h.cfi_range))
      : null;
  }

  async create(passage: Passage, raw?: string): Promise<HighlightOut | null> {
    const { cfi, text, prefix, suffix, sectionIndex } = passage;
    if (!cfi || !text) return null;
    const colorRaw = raw ?? this.lastRaw;
    this.#remember(colorRaw);
    try {
      const created = await this.#sync.createHighlight(this.#bookId, {
        cfi_range: cfi,
        text,
        color: colorRaw,
        prefix: prefix || null,
        suffix: suffix || null,
        section_index: sectionIndex ?? sectionIndexFromCfi(cfi),
      });
      this.list = [...this.list, created];
      this.#marks()?.set(annotationOf(created));
      this.#onchange(this.list);
      toastStore.success(m.highlight_saved());
      return created;
    } catch (e) {
      toastStore.error((e as Error).message);
      return null;
    }
  }

  /** Change color/style. */
  async restyle(target: HighlightOut | null, raw: string) {
    if (!target || target.color === raw) return;
    this.#remember(raw);
    try {
      const updated = await this.#sync.updateHighlight(
        this.#bookId,
        target.id,
        { color: raw },
      );
      this.#marks()?.set(annotationOf(updated));
      this.#replace(updated);
    } catch (e) {
      toastStore.error((e as Error).message);
    }
  }

  /** The note written for `noted`. */
  async saveNote(note: string) {
    const target = this.noted;
    if (!target) return;
    try {
      // Empty string clears the note (backend excludes only None).
      this.#replace(
        await this.#sync.updateHighlight(this.#bookId, target.id, { note }),
      );
      toastStore.success(m.highlight_note_saved());
      this.noted = null;
    } catch (e) {
      toastStore.error((e as Error).message);
    }
  }

  /** Delete a highlight: the mark and the list entry go first and come
   *  back if the delete fails (the error is rethrown for the caller). */
  async remove(hl: HighlightOut) {
    const prev = this.list;
    this.list = this.list.filter((h) => h.id !== hl.id);
    this.#marks()?.delete(hl.id);
    this.#onchange(this.list);
    try {
      await this.#sync.deleteHighlight(this.#bookId, hl.id);
    } catch (e) {
      this.list = prev;
      this.#marks()?.set(annotationOf(hl));
      this.#onchange(this.list);
      throw e;
    }
  }

  /** The same from the menu, which says how it went. */
  async removeAndSay(target: HighlightOut | null) {
    if (!target) return;
    try {
      await this.remove(target);
      toastStore.success(m.book_highlight_removed());
    } catch (e) {
      toastStore.error((e as Error).message);
    }
  }

  destroy() {
    this.#healing?.abort();
  }

  #replace(updated: HighlightOut) {
    this.list = this.list.map((h) => (h.id === updated.id ? updated : h));
    this.#onchange(this.list);
  }

  #remember(raw: string) {
    this.lastRaw = raw;
    try {
      localStorage.setItem(HIGHLIGHT_STYLE_KEY, raw);
    } catch {
      // private mode etc. — losing the preference is fine
    }
  }
}
