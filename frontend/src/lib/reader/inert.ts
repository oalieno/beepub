/**
 * A book's documents are made inert before they are shown.
 *
 * A chapter is rendered in a frame that shares the app's origin (the
 * reader measures and decorates it from outside), so a script in a book
 * — in a `<script>`, an `onerror`, a `javascript:` link — would run as
 * the reader who opened it: it could call any API with their session.
 * Books are files from anywhere; none of them is given that.
 *
 * Nor does it fetch anything from another site (see outside.ts): only
 * the book's own files, which the reader hands it as blobs, and what the
 * app sets a page in, its fonts.
 *
 * This is one of several layers, each meant to hold by itself: the app's
 * own policy, which the frame inherits (vite.config.ts), the frame's
 * sandbox (frame-sandbox.ts), and the server, which sends no file of a
 * book as a script (book_content.py).
 *
 * A document gets a Content-Security-Policy of its own, as the first
 * thing in its head, before the browser has parsed anything else: no
 * script of any kind runs, no plugin loads, nothing comes from elsewhere.
 * No element is taken out of the document, so the positions that
 * highlights and progress are kept by (CFIs count elements) stay what
 * they were. Where a policy has nowhere to go — a document that does not
 * begin with a head, an SVG shown as a page — only the elements and
 * addresses known to be harmless are kept; an empty element stands where
 * another was, for the same count.
 *
 * What a file is, is decided here and nowhere else: a type that is not
 * known is handed on as mere bytes, and a document that cannot be read
 * is never handed on as it came.
 */
import { isOutside, withoutOutsideUrls } from "#lib/outside.ts";

const XHTML = "application/xhtml+xml";
const HTML = "text/html";
const BYTES = "application/octet-stream";
const XHTML_NS = "http://www.w3.org/1999/xhtml";
const SVG_NS = "http://www.w3.org/2000/svg";
const MATHML_NS = "http://www.w3.org/1998/Math/MathML";

/** The XML types a DOMParser takes; any other XML is read, and handed
 *  on, as the plain one. */
const XML_TYPES = [XHTML, "image/svg+xml", "application/xml", "text/xml"];

export type BookFile =
  | { kind: "script" }
  | { kind: "html"; type: typeof HTML }
  | { kind: "xml"; type: string }
  | { kind: "data"; type: string };

/** What a file of the given media type may be treated as. The type is the
 *  book's word: in any case, with parameters, or none at all. */
export function bookFile(mediaType: string): BookFile {
  const type = mediaType.split(";")[0].trim().toLowerCase();
  if (/(java|ecma|j|live)script/.test(type)) return { kind: "script" };
  if (type === HTML) return { kind: "html", type };
  if (/[/+]xml$/.test(type) || type === "text/xsl")
    return {
      kind: "xml",
      type: XML_TYPES.includes(type) ? type : "application/xml",
    };
  if (
    /^(image|audio|video|font)\/[\w.+-]+$/.test(type) ||
    /^application\/([\w.-]*font[\w.-]*|vnd\.ms-opentype)$/.test(type) ||
    /^text\/(css|plain|vtt)$/.test(type)
  )
    return { kind: "data", type };
  return { kind: "data", type: BYTES };
}

/** The app's own address is named: `'self'` in a blob's document is not
 *  the same thing in every browser. */
function policy(): string {
  const own = window.location.origin;
  return `default-src ${own} blob: data: 'unsafe-inline'; script-src 'none'; object-src 'none'; frame-src blob:`;
}

const outside = (url: string) => isOutside(url, window.location.href);

/** What a policy does not reach. */
function keepHere(doc: Document) {
  for (const node of Array.from(doc.childNodes))
    if (node.nodeType === Node.PROCESSING_INSTRUCTION_NODE) {
      // (Read as the browser reads it: as the attributes of an element.)
      const read = new DOMParser().parseFromString(
        `<said ${node.nodeValue ?? ""}/>`,
        "text/xml",
      ).documentElement;
      const said = (name: string) => read.getAttribute(name);
      const href = said("href");
      // (A stylesheet that is not CSS is XSLT: a program that writes
      // another document in this one's place.)
      if (
        read.localName !== "said" ||
        read.firstChild || // The parser's word that it could not be read.
        (href && outside(href)) ||
        !/^(text\/css)?$/i.test(said("type") ?? "")
      )
        node.remove();
    }
  // (A connection made ahead of time is not a load, and no policy's.)
  for (const link of Array.from(doc.querySelectorAll("link[href]")))
    if (outside(link.getAttribute("href") ?? "")) link.removeAttribute("href");
  for (const meta of Array.from(doc.querySelectorAll("meta[http-equiv]")))
    if (/^\s*refresh\s*$/i.test(meta.getAttribute("http-equiv") ?? ""))
      meta.removeAttribute("http-equiv");
}

function withoutHandlers(el: Element) {
  for (const attr of Array.from(el.attributes))
    if (/^on/i.test(attr.localName)) el.removeAttributeNode(attr);
}

const words = (text: string) => new Set(text.trim().split(/\s+/));

/** The elements that stay in a document without a policy, by namespace.
 *  (One of a namespace no browser knows does nothing, and stays.) */
const HARMLESS: Record<string, Set<string>> = {
  [XHTML_NS]: words(`
    html head title meta link style body
    address article aside footer header h1 h2 h3 h4 h5 h6 hgroup main nav
    section search blockquote cite dd div dl dt figcaption figure hr li ol
    p pre ul menu a abbr b bdi bdo big br center code data dfn em font i
    kbd mark q rb rp rt rtc ruby s samp small span strike strong sub sup
    time tt u var wbr del ins caption col colgroup table tbody td tfoot th
    thead tr img picture source audio video track map area details summary`),
  [SVG_NS]: words(`
    svg g defs symbol use title desc metadata style switch view a
    circle ellipse line path polygon polyline rect image
    text tspan textPath marker pattern mask clipPath
    linearGradient radialGradient stop filter foreignObject
    feBlend feColorMatrix feComponentTransfer feComposite feConvolveMatrix
    feDiffuseLighting feDisplacementMap feDistantLight feDropShadow
    feFlood feFuncA feFuncB feFuncG feFuncR feGaussianBlur feImage feMerge
    feMergeNode feMorphology feOffset fePointLight feSpecularLighting
    feSpotLight feTile feTurbulence`),
  [MATHML_NS]: words(`
    math maction menclose merror mfenced mfrac mi mmultiscripts mn mo
    mover mpadded mphantom mprescripts mroot mrow ms mspace msqrt mstyle
    msub msubsup msup mtable mtd mtext mtr mlabeledtr munder munderover
    none semantics annotation annotation-xml`),
};

/** An address an element may name: read as the browser reads it, which
 *  takes `java\nscript:` for what it spells. */
function harmlessAddress(el: Element, url: string): boolean {
  const here = window.location;
  let target: URL;
  try {
    target = new URL(url, here.href);
  } catch {
    return false;
  }
  // Within the document, or beside it. (The app's own address need not be
  // http: on iOS it is capacitor:.)
  if (target.origin === here.origin && target.protocol === here.protocol)
    return true;
  // (A link is followed only when it is tapped.)
  if (/^(a|area)$/.test(el.localName))
    return /^(https?|mailto|tel|blob):$/.test(target.protocol);
  if (target.protocol === "data:")
    return /^(image|audio|video|font)\//i.test(target.pathname);
  return target.protocol === "blob:";
}

/** Leaves only what is known to be harmless. False when that is nothing. */
function keepHarmless(doc: Document): boolean {
  const harmless = (el: Element) =>
    HARMLESS[el.namespaceURI ?? ""]?.has(el.localName) ??
    !Object.hasOwn(HARMLESS, el.namespaceURI ?? "");
  if (!harmless(doc.documentElement)) return false;
  for (const el of Array.from(doc.querySelectorAll("*"))) {
    if (!harmless(el)) {
      // (Counted as before. What was inside it is out of the document,
      // and cleaned to no effect.)
      el.replaceWith(doc.createElementNS(null, "removed"));
      continue;
    }
    withoutHandlers(el);
    for (const attr of Array.from(el.attributes)) {
      const name = attr.localName.toLowerCase();
      if (/^(href|src|poster|data|action|formaction|background)$/.test(name)) {
        if (!harmlessAddress(el, attr.value)) el.removeAttributeNode(attr);
      } else if (name === "srcset") {
        if (/(^|[\s,])([a-z]+:)?[\\/]{2}/i.test(attr.value))
          el.removeAttributeNode(attr);
      } else if (name === "srcdoc") el.removeAttributeNode(attr);
      else if (/url\(/i.test(attr.value))
        attr.value = withoutOutsideUrls(attr.value, window.location.href);
    }
    if (el.localName === "style")
      el.textContent = withoutOutsideUrls(
        el.textContent ?? "",
        window.location.href,
      );
  }
  return true;
}

/** The head a policy can go in: one the browser takes for a head, with
 *  nothing before it that could run first. */
function headOf(doc: Document): Element | null {
  const root = doc.documentElement;
  const first = root.firstElementChild;
  const is = (el: Element | null, name: string) =>
    el?.namespaceURI === XHTML_NS && el.localName === name;
  return is(root, "html") && is(first, "head") ? first : null;
}

/** One of the book's documents made inert, and the type it is now. */
export function inert(
  text: string,
  file: Extract<BookFile, { kind: "html" | "xml" }>,
): { data: string; type: string } {
  const { type } = file;
  const doc = new DOMParser().parseFromString(
    text,
    type as DOMParserSupportedType,
  );
  // XML that cannot be read — or that says so itself, which looks the
  // same. As HTML anything can be; an SVG has no such second reading.
  if (file.kind === "xml" && doc.querySelector("parsererror"))
    return type === XHTML
      ? inert(text, { kind: "html", type: HTML })
      : { data: "", type };
  keepHere(doc);
  const head = headOf(doc);
  if (head) {
    // (These two are read before the policy is.)
    withoutHandlers(doc.documentElement);
    withoutHandlers(head);
    const meta = doc.createElementNS(XHTML_NS, "meta");
    meta.setAttribute("http-equiv", "Content-Security-Policy");
    meta.setAttribute("content", policy());
    head.insertBefore(meta, head.firstChild);
  } else if (!keepHarmless(doc)) return { data: "", type };
  const made =
    file.kind === "html"
      ? `<!DOCTYPE html>${doc.documentElement.outerHTML}`
      : new XMLSerializer().serializeToString(doc);
  // It is UTF-8, which the mark in front says over anything the document
  // says of itself: read in another encoding, the policy may not be there.
  return { data: `\uFEFF${made}`, type };
}

interface TransformDetail {
  data: string | Blob | Promise<string | Blob>;
  type: string | Promise<string>;
}

/** Every file the book hands to the page passes through here. */
export function keepInert(transformTarget: EventTarget | undefined) {
  transformTarget?.addEventListener("data", (event) => {
    const detail = (event as CustomEvent<TransformDetail>).detail;
    const { data, type } = detail;
    const made = (async () => {
      const file = bookFile((await type) ?? "");
      const content = await data;
      if (file.kind === "script") return { data: "", type: BYTES };
      if (file.kind === "data") return { data: content, type: file.type };
      // (A document that refers back to itself arrives unread, as a blob.)
      return inert(
        typeof content === "string" ? content : await content.text(),
        file,
      );
    })();
    detail.data = made.then((it) => it.data);
    // (A file that could not be loaded is reported once, by its data.)
    detail.type = made.then(
      (it) => it.type,
      () => BYTES,
    );
  });
}
