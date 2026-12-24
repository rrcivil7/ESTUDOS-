import React, {
  forwardRef,
  useCallback,
  useEffect,
  useImperativeHandle,
  useRef,
  useState,
} from "react";
import { useEditor, EditorContent, type JSONContent } from "@tiptap/react";
import StarterKit from "@tiptap/starter-kit";
import Placeholder from "@tiptap/extension-placeholder";
import Image from "@tiptap/extension-image";

const CustomImage = Image.extend({
  addAttributes() {
    return {
      ...this.parent?.(),
      layout: {
        default: "stacked",
        parseHTML: (el) => el.getAttribute("data-layout") || "stacked",
        renderHTML: (attrs) =>
          attrs.layout && attrs.layout !== "stacked"
            ? { "data-layout": attrs.layout }
            : {},
      },
    };
  },
});
import { Table, TableRow, TableCell, TableHeader } from "@tiptap/extension-table";
import {
  AlertTriangle,
  Bold,
  Camera,
  GitBranch,
  Heading1,
  Heading2,
  Image as ImageIcon,
  Italic,
  Lightbulb,
  List,
  Minus,
  Table as TableIcon,
} from "lucide-react";
import { api } from "../lib/api";

export interface NotionLiveEditorHandle {
  clear: () => void;
  getMarkdown: () => string;
  setMarkdown: (md: string) => void;
  focus: () => void;
}

export interface NotionLiveEditorProps {
  dark?: boolean;
  resetSignal?: number;
  storageKey?: string;
  initialMarkdown?: string;
  initialHtml?: string;
  placeholder?: string;
  onChange?: (markdown: string, hasContent: boolean, html?: string) => void;
  onSubmit?: (markdown: string) => void;
  onPasteImage?: (file: File) => void;
}

const CLINICAL_SYMBOLS = ["→", "≥", "≤", "±", "β", "α", "↑", "↓"] as const;

interface SlashItem {
  id: string;
  label: string;
  hint: string;
  icon: React.ReactNode;
  run: (editor: NonNullable<ReturnType<typeof useEditor>>) => void;
}

function escapeHtml(str: string): string {
  return str
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;");
}

function inlineMdToHtml(text: string): string {
  let out = escapeHtml(text);
  out = out.replace(/`([^`]+)`/g, "<code>$1</code>");
  out = out.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>");
  out = out.replace(/\*([^*]+)\*/g, "<em>$1</em>");
  return out;
}

export function markdownToHtml(md: string): string {
  if (!md || !md.trim()) return "";
  const lines = md.replace(/\r\n/g, "\n").split("\n");
  const html: string[] = [];
  const listStack: Array<{ type: "ul" | "ol"; indent: number }> = [];
  let i = 0;

  const closeAllLists = () => {
    while (listStack.length > 0) {
      const top = listStack.pop()!;
      html.push(`</li></${top.type}>`);
    }
  };

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();

    if (!trimmed) {
      i++;
      continue;
    }

    const listMatch = line.match(/^(\s*)([-*]|\d+\.)\s+(.*)$/);
    if (listMatch) {
      const rawIndent = listMatch[1].replace(/\t/g, "  ").length;
      const type: "ul" | "ol" = /^\d+\./.test(listMatch[2]) ? "ol" : "ul";
      const content = inlineMdToHtml(listMatch[3]);

      if (listStack.length === 0) {
        html.push(`<${type}><li><p>${content}</p>`);
        listStack.push({ type, indent: rawIndent });
      } else {
        const top = listStack[listStack.length - 1];
        if (rawIndent > top.indent) {
          html.push(`<${type}><li><p>${content}</p>`);
          listStack.push({ type, indent: rawIndent });
        } else {
          while (listStack.length > 0 && listStack[listStack.length - 1].indent > rawIndent) {
            const popped = listStack.pop()!;
            html.push(`</li></${popped.type}>`);
          }
          const currentTop = listStack[listStack.length - 1];
          if (!currentTop) {
            html.push(`<${type}><li><p>${content}</p>`);
            listStack.push({ type, indent: rawIndent });
          } else if (currentTop.type !== type) {
            const popped = listStack.pop()!;
            html.push(`</li></${popped.type}>`);
            html.push(`<${type}><li><p>${content}</p>`);
            listStack.push({ type, indent: rawIndent });
          } else {
            html.push(`</li><li><p>${content}</p>`);
          }
        }
      }
      i++;
      continue;
    }

    closeAllLists();

    if (trimmed === "---" || trimmed === "***") {
      html.push("<hr />");
      i++;
      continue;
    }

    const imgMatch = trimmed.match(/^!\[([^\]]*)\]\(([^)]+)\)$/);
    if (imgMatch) {
      const rawAlt = imgMatch[1] || "imagem";
      let layout = "stacked";
      let cleanAlt = rawAlt;
      if (/\|side:right$/i.test(rawAlt)) {
        layout = "side:right";
        cleanAlt = rawAlt.replace(/\|side:right$/i, "").trim() || "imagem";
      } else if (/\|side:left$/i.test(rawAlt)) {
        layout = "side:left";
        cleanAlt = rawAlt.replace(/\|side:left$/i, "").trim() || "imagem";
      }
      const alt = escapeHtml(cleanAlt);
      const src = escapeHtml(imgMatch[2].trim());
      const layoutAttr = layout !== "stacked" ? ` data-layout="${layout}"` : "";
      html.push(`<img src="${src}" alt="${alt}"${layoutAttr} />`);
      i++;
      continue;
    }

    if (trimmed.startsWith("### ")) {
      html.push(`<h3>${inlineMdToHtml(trimmed.slice(4))}</h3>`);
      i++;
      continue;
    }
    if (trimmed.startsWith("## ")) {
      html.push(`<h2>${inlineMdToHtml(trimmed.slice(3))}</h2>`);
      i++;
      continue;
    }
    if (trimmed.startsWith("# ")) {
      html.push(`<h1>${inlineMdToHtml(trimmed.slice(2))}</h1>`);
      i++;
      continue;
    }

    if (trimmed.startsWith("> ")) {
      const quoteLines: string[] = [];
      while (i < lines.length && lines[i].trim().startsWith("> ")) {
        quoteLines.push(`<p>${inlineMdToHtml(lines[i].trim().slice(2))}</p>`);
        i++;
      }
      html.push(`<blockquote>${quoteLines.join("")}</blockquote>`);
      continue;
    }

    if (trimmed.startsWith("|") && i + 1 < lines.length && /^\|?[\s:-]+\|/.test(lines[i + 1].trim())) {
      const parseRow = (row: string) =>
        row
          .trim()
          .replace(/^\|/, "")
          .replace(/\|$/, "")
          .split("|")
          .map((c) => c.trim());

      const headers = parseRow(lines[i]);
      i += 2; // skip header & separator
      const bodyRows: string[][] = [];
      while (i < lines.length && lines[i].trim().startsWith("|")) {
        bodyRows.push(parseRow(lines[i]));
        i++;
      }
      const ths = headers.map((h) => `<th><p>${inlineMdToHtml(h)}</p></th>`).join("");
      const trs = bodyRows
        .map((r) => `<tr>${r.map((c) => `<td><p>${inlineMdToHtml(c)}</p></td>`).join("")}</tr>`)
        .join("");
      html.push(`<table><thead><tr>${ths}</tr></thead><tbody>${trs}</tbody></table>`);
      continue;
    }

    html.push(`<p>${inlineMdToHtml(line)}</p>`);
    i++;
  }

  closeAllLists();
  return html.join("");
}

function serializeInline(nodes?: JSONContent[]): string {
  if (!nodes || !nodes.length) return "";
  return nodes
    .map((node) => {
      if (node.type === "hardBreak") return "\n";
      if (node.type === "image") {
        const src = (node.attrs?.src as string) || "";
        const rawAlt = (node.attrs?.alt as string) || "imagem";
        const cleanAlt = rawAlt.replace(/\|side:(right|left)$/i, "").trim() || "imagem";
        const layout = (node.attrs?.layout as string) || "stacked";
        const suffix = layout === "side:right" || layout === "side:left" ? `|${layout}` : "";
        return `![${cleanAlt}${suffix}](${src})`;
      }
      if (node.type === "text") {
        let text = node.text || "";
        const marks = node.marks || [];
        const hasCode = marks.some((m) => m.type === "code");
        const hasBold = marks.some((m) => m.type === "bold");
        const hasItalic = marks.some((m) => m.type === "italic");
        if (hasCode) text = `\`${text}\``;
        if (hasBold) text = `**${text}**`;
        if (hasItalic) text = `*${text}*`;
        return text;
      }
      return serializeInline(node.content);
    })
    .join("");
}

function serializeList(node: JSONContent, ordered: boolean, depth: number): string {
  const indent = "  ".repeat(depth);
  const items = node.content || [];
  return items
    .map((item, idx) => {
      const prefix = ordered ? `${idx + 1}. ` : "- ";
      const children = item.content || [];
      const lines: string[] = [];
      children.forEach((child, cIdx) => {
        if (child.type === "bulletList") {
          lines.push(serializeList(child, false, depth + 1));
        } else if (child.type === "orderedList") {
          lines.push(serializeList(child, true, depth + 1));
        } else {
          const txt = serializeInline(child.content);
          if (cIdx === 0) {
            lines.push(`${indent}${prefix}${txt}`);
          } else {
            lines.push(`${indent}  ${txt}`);
          }
        }
      });
      return lines.join("\n");
    })
    .join("\n");
}

function serializeTable(node: JSONContent): string {
  const rows = node.content || [];
  if (!rows.length) return "";
  const matrix = rows.map((row) =>
    (row.content || []).map((cell) => {
      const cellText = (cell.content || [])
        .map((p) => serializeInline(p.content))
        .join(" ")
        .replace(/\|/g, "\\|")
        .trim();
      return cellText || " ";
    })
  );
  const colCount = Math.max(...matrix.map((r) => r.length), 1);
  const normalize = (r: string[]) =>
    Array.from({ length: colCount }, (_, i) => r[i] ?? " ");

  const header = `| ${normalize(matrix[0]).join(" | ")} |`;
  const sep = `| ${Array.from({ length: colCount }, () => "---").join(" | ")} |`;
  const body = matrix
    .slice(1)
    .map((r) => `| ${normalize(r).join(" | ")} |`);
  return [header, sep, ...body].join("\n");
}

export function editorToMarkdown(doc: JSONContent): string {
  const blocks = doc.content || [];
  const parts: string[] = [];

  for (const node of blocks) {
    switch (node.type) {
      case "heading": {
        const level = Math.min(Math.max(Number(node.attrs?.level || 1), 1), 3);
        const hashes = "#".repeat(level);
        parts.push(`${hashes} ${serializeInline(node.content)}`);
        break;
      }
      case "paragraph": {
        parts.push(serializeInline(node.content));
        break;
      }
      case "bulletList": {
        parts.push(serializeList(node, false, 0));
        break;
      }
      case "orderedList": {
        parts.push(serializeList(node, true, 0));
        break;
      }
      case "blockquote": {
        const inner = (node.content || [])
          .map((child) => serializeInline(child.content))
          .join("\n")
          .split("\n")
          .map((l) => `> ${l}`)
          .join("\n");
        parts.push(inner);
        break;
      }
      case "table": {
        parts.push(serializeTable(node));
        break;
      }
      case "horizontalRule": {
        parts.push("---");
        break;
      }
      case "image": {
        const src = (node.attrs?.src as string) || "";
        const rawAlt = (node.attrs?.alt as string) || "imagem";
        const cleanAlt = rawAlt.replace(/\|side:(right|left)$/i, "").trim() || "imagem";
        const layout = (node.attrs?.layout as string) || "stacked";
        const suffix = layout === "side:right" || layout === "side:left" ? `|${layout}` : "";
        parts.push(`![${cleanAlt}${suffix}](${src})`);
        break;
      }
      default: {
        const txt = serializeInline(node.content);
        if (txt) parts.push(txt);
      }
    }
  }

  return parts.join("\n\n").replace(/\n{3,}/g, "\n\n").trim();
}

export const NotionLiveEditor = forwardRef<NotionLiveEditorHandle, NotionLiveEditorProps>(
  function NotionLiveEditor(
    {
      dark = false,
      resetSignal,
      storageKey,
      initialMarkdown = "",
      initialHtml: initialHtmlProp = "",
      placeholder = "Escreva ou digite /",
      onChange,
      onSubmit,
      onPasteImage,
    },
    ref
  ) {
    const containerRef = useRef<HTMLDivElement>(null);
    const [slashOpen, setSlashOpen] = useState(false);
    const [slashIndex, setSlashIndex] = useState(0);
    const [slashPos, setSlashPos] = useState<{ top: number; left: number }>({ top: 48, left: 16 });
    const [selectedImage, setSelectedImage] = useState<{
      pos: number;
      layout: string;
      top: number;
      left: number;
    } | null>(null);
    const pendingImageLayoutRef = useRef<"stacked" | "side:right" | "side:left">("stacked");

    const onChangeRef = useRef(onChange);
    const onSubmitRef = useRef(onSubmit);
    const onPasteImageRef = useRef(onPasteImage);
    onChangeRef.current = onChange;
    onSubmitRef.current = onSubmit;
    onPasteImageRef.current = onPasteImage;
    const imageInputRef = useRef<HTMLInputElement | null>(null);
    const cameraInputRef = useRef<HTMLInputElement | null>(null);
    const [uploadNotice, setUploadNotice] = useState<string | null>(null);
    const insertImageFileRef = useRef<(file: File) => void>(() => {});

    const initialHtml = (() => {
      if (initialHtmlProp && initialHtmlProp.trim()) return initialHtmlProp;
      if (storageKey && typeof window !== "undefined") {
        const savedHtml = window.localStorage.getItem(`${storageKey}__html`);
        const savedMd = window.localStorage.getItem(storageKey);
        if (savedHtml && (!initialMarkdown || savedMd === initialMarkdown)) {
          return savedHtml;
        }
      }
      if (initialMarkdown) return markdownToHtml(initialMarkdown);
      if (storageKey && typeof window !== "undefined") {
        const saved = window.localStorage.getItem(storageKey);
        if (saved) return markdownToHtml(saved);
      }
      return "";
    })();

    const slashItems: SlashItem[] = [
      {
        id: "h1",
        label: "Título H1",
        hint: "# ",
        icon: <Heading1 className="h-4 w-4 text-slate-600 dark:text-slate-300" />,
        run: (ed) => ed.chain().focus().toggleHeading({ level: 1 }).run(),
      },
      {
        id: "h2",
        label: "Subtítulo H2",
        hint: "## ",
        icon: <Heading2 className="h-4 w-4 text-blue-600 dark:text-blue-400" />,
        run: (ed) => ed.chain().focus().toggleHeading({ level: 2 }).run(),
      },
      {
        id: "list",
        label: "Lista",
        hint: "- ",
        icon: <List className="h-4 w-4 text-slate-600 dark:text-slate-300" />,
        run: (ed) => ed.chain().focus().toggleBulletList().run(),
      },
      {
        id: "table",
        label: "Tabela 2x3",
        hint: "| | |",
        icon: <TableIcon className="h-4 w-4 text-slate-600 dark:text-slate-300" />,
        run: (ed) => ed.chain().focus().insertTable({ rows: 2, cols: 3, withHeaderRow: true }).run(),
      },
      {
        id: "alerta",
        label: "Alerta",
        hint: "> ⚠️",
        icon: <AlertTriangle className="h-4 w-4 text-[#DC2626]" />,
        run: (ed) => ed.chain().focus().setBlockquote().insertContent("⚠️ Alerta: ").run(),
      },
      {
        id: "bizu",
        label: "Bizu",
        hint: "> 💡",
        icon: <Lightbulb className="h-4 w-4 text-[#D97706]" />,
        run: (ed) => ed.chain().focus().setBlockquote().insertContent("💡 Bizu: ").run(),
      },
      {
        id: "fluxo",
        label: "Fluxo",
        hint: "→",
        icon: <GitBranch className="h-4 w-4 text-[#059669]" />,
        run: (ed) => ed.chain().focus().insertContent("🔄 Fluxo: ").run(),
      },
      {
        id: "side-image",
        label: "Imagem ao lado do texto",
        hint: "2 col",
        icon: <ImageIcon className="h-4 w-4 text-[#0284C7]" />,
        run: () => {
          pendingImageLayoutRef.current = "side:right";
          imageInputRef.current?.click();
        },
      },
      {
        id: "divisor",
        label: "Divisor",
        hint: "---",
        icon: <Minus className="h-4 w-4 text-slate-500 dark:text-slate-400" />,
        run: (ed) => ed.chain().focus().setHorizontalRule().run(),
      },
    ];

    const slashOpenRef = useRef(slashOpen);
    const slashIndexRef = useRef(slashIndex);
    slashOpenRef.current = slashOpen;
    slashIndexRef.current = slashIndex;

    const executeSlashItem = useCallback(
      (ed: NonNullable<ReturnType<typeof useEditor>>, item: SlashItem) => {
        const { from } = ed.state.selection;
        const $from = ed.state.selection.$from;
        const startOfBlock = $from.start();
        const textBefore = ed.state.doc.textBetween(startOfBlock, from, "\n", "\0");
        if (textBefore === "/") {
          ed.chain().focus().deleteRange({ from: startOfBlock, to: from }).run();
        }
        item.run(ed);
        setSlashOpen(false);
        setSlashIndex(0);
      },
      []
    );

    const editor = useEditor({
      extensions: [
        StarterKit.configure({
          heading: { levels: [1, 2, 3] },
        }),
        Placeholder.configure({
          placeholder,
        }),
        CustomImage.configure({
          inline: false,
          allowBase64: true,
        }),
        Table.configure({
          resizable: false,
        }),
        TableRow,
        TableHeader,
        TableCell,
      ],
      content: initialHtml,
      editorProps: {
        attributes: {
          class: "ProseMirror flex-1 focus:outline-none",
        },
        handleKeyDown: (_view, event) => {
          if (slashOpenRef.current) {
            if (event.key === "ArrowDown") {
              event.preventDefault();
              setSlashIndex((prev) => (prev + 1) % slashItems.length);
              return true;
            }
            if (event.key === "ArrowUp") {
              event.preventDefault();
              setSlashIndex((prev) => (prev - 1 + slashItems.length) % slashItems.length);
              return true;
            }
            if (event.key === "Enter") {
              event.preventDefault();
              if (editor) {
                executeSlashItem(editor, slashItems[slashIndexRef.current]);
              }
              return true;
            }
            if (event.key === "Escape") {
              event.preventDefault();
              setSlashOpen(false);
              return true;
            }
          }

          if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
            event.preventDefault();
            if (editor) {
              const md = editorToMarkdown(editor.getJSON());
              onSubmitRef.current?.(md);
            }
            return true;
          }

          if (event.key === "Tab") {
            if (!editor) return false;
            if (editor.isActive("table")) {
              return false;
            }
            event.preventDefault();
            if (editor.isActive("listItem")) {
              if (event.shiftKey) {
                editor.chain().focus().liftListItem("listItem").run();
              } else {
                editor.chain().focus().sinkListItem("listItem").run();
              }
              return true;
            }
            if (!event.shiftKey) {
              editor.chain().focus().insertContent("\u00A0\u00A0\u00A0\u00A0").run();
            }
            return true;
          }

          return false;
        },
        handlePaste: (_view, event) => {
          const items = event.clipboardData?.items;
          if (!items) return false;
          for (let i = 0; i < items.length; i++) {
            const item = items[i];
            if (item.type.startsWith("image/")) {
              const file = item.getAsFile();
              if (file) {
                event.preventDefault();
                insertImageFileRef.current(file);
                onPasteImageRef.current?.(file);
                return true;
              }
            }
          }
          return false;
        },
        handleDrop: (view, event) => {
          const files = event.dataTransfer?.files;
          if (!files || files.length === 0) return false;
          const imageFile = Array.from(files).find((f) => f.type.startsWith("image/"));
          if (!imageFile) return false;
          event.preventDefault();
          const coords = view.posAtCoords({ left: event.clientX, top: event.clientY });
          if (coords) {
            const sel = view.state.selection.constructor as unknown as {
              near: (pos: ReturnType<typeof view.state.doc.resolve>) => typeof view.state.selection;
            };
            if (sel?.near) {
              view.dispatch(view.state.tr.setSelection(sel.near(view.state.doc.resolve(coords.pos))));
            }
          }
          insertImageFileRef.current(imageFile);
          return true;
        },
      },
      onSelectionUpdate: ({ editor: ed }) => {
        const sel = ed.state.selection as { node?: { type?: { name?: string }; attrs?: Record<string, unknown> }; from: number };
        if (sel.node?.type?.name === "image") {
          const dom = ed.view.nodeDOM(sel.from) as HTMLElement | null;
          const wrapRect = ed.view.dom.parentElement?.getBoundingClientRect();
          if (dom && wrapRect) {
            const rect = dom.getBoundingClientRect();
            setSelectedImage({
              pos: sel.from,
              layout: (sel.node.attrs?.layout as string) || "stacked",
              top: Math.max(8, rect.top - wrapRect.top - 38),
              left: Math.max(8, rect.left - wrapRect.left),
            });
            return;
          }
        }
        setSelectedImage(null);
      },
      onUpdate: ({ editor: ed }) => {
        const md = editorToMarkdown(ed.getJSON());
        const html = ed.getHTML();
        const hasContent = md.trim().length > 0;
        if (storageKey && typeof window !== "undefined") {
          if (hasContent) {
            window.localStorage.setItem(storageKey, md);
            window.localStorage.setItem(`${storageKey}__html`, html);
          } else {
            window.localStorage.removeItem(storageKey);
            window.localStorage.removeItem(`${storageKey}__html`);
          }
        }
        onChangeRef.current?.(md, hasContent, hasContent ? html : "");

        const { from } = ed.state.selection;
        const $from = ed.state.selection.$from;
        const textBefore = ed.state.doc.textBetween($from.start(), from, "\n", "\0");
        if (textBefore === "/" && $from.parent.textContent === "/") {
          const coords = ed.view.coordsAtPos(from);
          const rect = containerRef.current?.getBoundingClientRect();
          if (rect) {
            const estimatedMenuH = 310;
            const spaceBelow = window.innerHeight - coords.bottom;
            const openUp = spaceBelow < estimatedMenuH && coords.top > estimatedMenuH;
            const topPos = openUp
              ? Math.max(44, coords.top - rect.top - estimatedMenuH)
              : Math.max(44, coords.bottom - rect.top + 6);
            setSlashPos({
              top: topPos,
              left: Math.max(12, Math.min(coords.left - rect.left, rect.width - 220)),
            });
          }
          setSlashOpen(true);
          setSlashIndex(0);
        } else if (slashOpenRef.current) {
          setSlashOpen(false);
        }
      },
    });

    const replaceImageSrc = useCallback(
      (targetSrc: string, nextSrc: string) => {
        if (!editor) return;
        const { doc, tr } = editor.state;
        let updated = false;
        doc.descendants((node, pos) => {
          if (node.type.name === "image" && node.attrs?.src === targetSrc) {
            tr.setNodeMarkup(pos, undefined, { ...node.attrs, src: nextSrc });
            updated = true;
          }
        });
        if (updated) {
          editor.view.dispatch(tr);
        }
      },
      [editor]
    );

    const insertImageFile = useCallback(
      async (file: File) => {
        if (!editor) return;
        const tempUrl = URL.createObjectURL(file);
        const layout = pendingImageLayoutRef.current;
        pendingImageLayoutRef.current = "stacked";
        editor
          .chain()
          .focus()
          .setImage({ src: tempUrl, alt: file.name || "imagem" })
          .updateAttributes("image", { layout })
          .run();

        try {
          const res = await api.uploadLiveDraftImage(file);
          if (res?.url) {
            replaceImageSrc(tempUrl, res.url);
            URL.revokeObjectURL(tempUrl);
            return;
          }
          throw new Error("URL vazia");
        } catch {
          const reader = new FileReader();
          reader.onload = () => {
            if (typeof reader.result === "string") {
              replaceImageSrc(tempUrl, reader.result);
            }
            URL.revokeObjectURL(tempUrl);
          };
          reader.onerror = () => {
            URL.revokeObjectURL(tempUrl);
          };
          reader.readAsDataURL(file);
          setUploadNotice("Upload indisponível; imagem salva localmente.");
          window.setTimeout(() => setUploadNotice(null), 4000);
        }
      },
      [editor, replaceImageSrc]
    );

    insertImageFileRef.current = insertImageFile;

    useEffect(() => {
      if (resetSignal === undefined || resetSignal === 0 || !editor) return;
      editor.commands.clearContent(true);
      if (storageKey && typeof window !== "undefined") {
        window.localStorage.removeItem(storageKey);
        window.localStorage.removeItem(`${storageKey}__html`);
      }
      onChangeRef.current?.("", false, "");
    }, [resetSignal, editor, storageKey]);

    useImperativeHandle(
      ref,
      () => ({
        clear: () => {
          editor?.commands.clearContent(true);
          if (storageKey && typeof window !== "undefined") {
            window.localStorage.removeItem(storageKey);
            window.localStorage.removeItem(`${storageKey}__html`);
          }
          onChangeRef.current?.("", false, "");
        },
        getMarkdown: () => (editor ? editorToMarkdown(editor.getJSON()) : ""),
        setMarkdown: (md: string) => {
          if (!editor) return;
          const current = editorToMarkdown(editor.getJSON());
          if (current !== md) {
            editor.commands.setContent(markdownToHtml(md));
          }
          const serialized = editorToMarkdown(editor.getJSON());
          onChangeRef.current?.(serialized, serialized.trim().length > 0, editor.getHTML());
        },
        focus: () => editor?.commands.focus(),
      }),
      [editor, storageKey]
    );

    const btnClass = (active: boolean) =>
      `inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs font-medium transition-colors ${
        active
          ? "bg-[#DBEAFE] text-[#2563EB] dark:bg-[#1E3A8A] dark:text-[#93C5FD]"
          : "text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-800"
      }`;

    return (
      <div
        ref={containerRef}
        className={`notion-live-editor relative flex-1 flex flex-col rounded-xl border transition-shadow ${
          dark
            ? "dark border-[#334155] bg-[#0F172A] text-[#F1F5F9]"
            : "border-[#CBD5E1] bg-white text-[#0F172A]"
        }`}
      >
        {/* Barra única compacta */}
        <div
          className={`flex flex-wrap items-center gap-0.5 border-b px-2 py-1.5 ${
            dark ? "border-[#334155] bg-[#1E293B]/60" : "border-[#E2E8F0] bg-[#F8FAFC]"
          }`}
        >
          <button
            type="button"
            title="Título H1"
            onClick={() => editor?.chain().focus().toggleHeading({ level: 1 }).run()}
            className={btnClass(Boolean(editor?.isActive("heading", { level: 1 })))}
          >
            <Heading1 className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            title="Subtítulo H2"
            onClick={() => editor?.chain().focus().toggleHeading({ level: 2 }).run()}
            className={btnClass(Boolean(editor?.isActive("heading", { level: 2 })))}
          >
            <Heading2 className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            title="Negrito (Ctrl+B)"
            onClick={() => editor?.chain().focus().toggleBold().run()}
            className={btnClass(Boolean(editor?.isActive("bold")))}
          >
            <Bold className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            title="Itálico (Ctrl+I)"
            onClick={() => editor?.chain().focus().toggleItalic().run()}
            className={btnClass(Boolean(editor?.isActive("italic")))}
          >
            <Italic className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            title="Lista"
            onClick={() => editor?.chain().focus().toggleBulletList().run()}
            className={btnClass(Boolean(editor?.isActive("bulletList")))}
          >
            <List className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            title="Inserir imagem"
            onClick={() => imageInputRef.current?.click()}
            className={btnClass(false)}
          >
            <ImageIcon className="h-3.5 w-3.5" />
            <span>Imagem</span>
          </button>
          <input
            ref={imageInputRef}
            type="file"
            accept="image/png,image/jpeg,image/webp"
            className="hidden"
            onChange={(e) => {
              const f = e.target.files?.[0];
              if (f) void insertImageFile(f);
              e.target.value = "";
            }}
          />
          <button
            type="button"
            title="Câmera"
            onClick={() => cameraInputRef.current?.click()}
            className={btnClass(false)}
          >
            <Camera className="h-3.5 w-3.5" />
            <span>Câmera</span>
          </button>
          <input
            ref={cameraInputRef}
            type="file"
            accept="image/*"
            capture="environment"
            multiple
            className="hidden"
            onChange={(e) => {
              Array.from(e.target.files || []).forEach((file) => {
                void insertImageFile(file);
              });
              e.target.value = "";
            }}
          />
          {uploadNotice && (
            <span className="ml-1 text-[11px] text-amber-600 dark:text-amber-400">
              {uploadNotice}
            </span>
          )}
          <button
            type="button"
            title="Tabela 2x3"
            onClick={() =>
              editor?.chain().focus().insertTable({ rows: 2, cols: 3, withHeaderRow: true }).run()
            }
            className={btnClass(Boolean(editor?.isActive("table")))}
          >
            <TableIcon className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            title="Alerta"
            onClick={() =>
              editor?.chain().focus().setBlockquote().insertContent("⚠️ Alerta: ").run()
            }
            className={btnClass(false)}
          >
            <AlertTriangle className="h-3.5 w-3.5 text-[#DC2626]" />
            <span>Alerta</span>
          </button>
          <button
            type="button"
            title="Bizu"
            onClick={() =>
              editor?.chain().focus().setBlockquote().insertContent("💡 Bizu: ").run()
            }
            className={btnClass(false)}
          >
            <Lightbulb className="h-3.5 w-3.5 text-[#D97706]" />
            <span>Bizu</span>
          </button>
          <button
            type="button"
            title="Fluxo"
            onClick={() => editor?.chain().focus().insertContent("🔄 Fluxo: ").run()}
            className={btnClass(false)}
          >
            <GitBranch className="h-3.5 w-3.5 text-[#059669]" />
            <span>Fluxo</span>
          </button>

          <span className="mx-1 h-4 w-px bg-slate-300 dark:bg-slate-600" />

          {CLINICAL_SYMBOLS.map((sym) => (
            <button
              key={sym}
              type="button"
              title={`Inserir ${sym}`}
              onClick={() => editor?.chain().focus().insertContent(sym).run()}
              className="rounded px-1.5 py-0.5 font-mono text-xs font-semibold text-slate-700 hover:bg-slate-200/70 dark:text-slate-200 dark:hover:bg-slate-700"
            >
              {sym}
            </button>
          ))}
        </div>

        {/* Área do editor */}
        <EditorContent editor={editor} className="flex-1 flex flex-col" />

        {/* Mini-barra flutuante ao clicar/selecionar imagem */}
        {selectedImage && editor && (
          <div
            style={{ top: selectedImage.top, left: selectedImage.left }}
            className="absolute z-40 flex items-center gap-1 rounded-lg border border-slate-200 bg-white/95 px-1.5 py-1 text-[11px] font-medium shadow-lg backdrop-blur dark:border-slate-700 dark:bg-[#1E293B]/95"
            onMouseDown={(e) => e.preventDefault()}
          >
            {(
              [
                { id: "stacked", label: "Empilhada" },
                { id: "side:right", label: "Ao lado (Dir)" },
                { id: "side:left", label: "Ao lado (Esq)" },
              ] as const
            ).map((opt) => (
              <button
                key={opt.id}
                type="button"
                onClick={() => {
                  editor.chain().focus().updateAttributes("image", { layout: opt.id }).run();
                  setSelectedImage((prev) => (prev ? { ...prev, layout: opt.id } : null));
                }}
                className={`rounded px-2 py-0.5 transition-colors ${
                  selectedImage.layout === opt.id
                    ? "bg-[#2563EB] text-white"
                    : "text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-800"
                }`}
              >
                {opt.label}
              </button>
            ))}
            <span className="mx-0.5 h-3.5 w-px bg-slate-300 dark:bg-slate-600" />
            <button
              type="button"
              onClick={() => {
                editor.chain().focus().deleteSelection().run();
                setSelectedImage(null);
              }}
              className="rounded px-2 py-0.5 text-rose-600 hover:bg-rose-50 dark:text-rose-400 dark:hover:bg-rose-950/40"
            >
              Remover
            </button>
          </div>
        )}

        {/* Menu / leve em React puro */}
        {slashOpen && editor && (
          <div
            style={{ top: slashPos.top, left: slashPos.left }}
            className="absolute z-50 w-52 rounded-lg border border-slate-200 bg-white p-1 shadow-xl dark:border-slate-700 dark:bg-[#1E293B]"
          >
            {slashItems.map((item, idx) => (
              <button
                key={item.id}
                type="button"
                onMouseDown={(e) => {
                  e.preventDefault();
                  executeSlashItem(editor, item);
                }}
                className={`flex w-full items-center justify-between rounded-md px-2.5 py-1.5 text-left text-xs font-medium transition-colors ${
                  idx === slashIndex
                    ? "bg-[#DBEAFE] text-[#2563EB] dark:bg-[#1E3A8A] dark:text-[#93C5FD]"
                    : "text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-800"
                }`}
              >
                <span className="flex items-center gap-2">
                  {item.icon}
                  <span>{item.label}</span>
                </span>
                <span className="font-mono text-[10px] text-slate-400">{item.hint}</span>
              </button>
            ))}
          </div>
        )}
      </div>
    );
  }
);
