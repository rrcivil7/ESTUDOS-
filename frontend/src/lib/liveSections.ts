export interface LiveMarkdownSection {
  index: number;
  heading: string;
  body: string;
  raw: string;
  contentHash: string;
  isClosed: boolean;
}

/**
 * Deterministic fast hash (FNV-1a 32-bit) over normalized section content.
 */
export function hashLiveSection(raw: string): string {
  const input = raw.trim();
  let hash = 0x811c9dc5;
  for (let i = 0; i < input.length; i += 1) {
    hash ^= input.charCodeAt(i);
    hash = Math.imul(hash, 0x01000193);
  }
  return (hash >>> 0).toString(16).padStart(8, "0");
}

/**
 * Splits Markdown into sections whenever a top-level heading (`# ` or `## `)
 * appears at the start of a line.
 */
export function splitLiveMarkdownSections(markdown: string): LiveMarkdownSection[] {
  if (!markdown || !markdown.trim()) return [];

  const lines = markdown.split(/\r?\n/);
  const rawSections: Array<{ heading: string; bodyLines: string[]; rawLines: string[] }> = [];
  let current: { heading: string; bodyLines: string[]; rawLines: string[] } | null = null;

  for (const line of lines) {
    const match = line.match(/^#{1,2}\s+(.+)$/);
    if (match) {
      if (current) {
        rawSections.push(current);
      }
      current = {
        heading: match[1].trim(),
        bodyLines: [],
        rawLines: [line],
      };
    } else if (current) {
      current.bodyLines.push(line);
      current.rawLines.push(line);
    }
  }

  if (current) {
    rawSections.push(current);
  }

  const total = rawSections.length;
  return rawSections.map((sec, index) => {
    const raw = sec.rawLines.join("\n");
    const body = sec.bodyLines.join("\n");
    return {
      index,
      heading: sec.heading,
      body,
      raw,
      contentHash: hashLiveSection(raw),
      isClosed: index < total - 1,
    };
  });
}

/**
 * Returns closed sections with substantive content whose hash has changed
 * since the last time they were structured.
 */
export function getEligibleAutoSections(
  sections: LiveMarkdownSection[],
  structuredHashes: Record<number, string>,
  minBodyLength = 120,
): LiveMarkdownSection[] {
  return sections.filter(
    (sec) =>
      sec.isClosed &&
      sec.body.trim().length >= minBodyLength &&
      structuredHashes[sec.index] !== sec.contentHash,
  );
}
