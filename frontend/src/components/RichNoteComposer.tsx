import {
  type ClipboardEvent,
  type ComponentType,
  type KeyboardEvent,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import {
  AlertTriangle,
  AlignLeft,
  ArrowDown,
  ArrowRight,
  ArrowUp,
  Bold,
  CheckCircle2,
  FileText,
  Heading1,
  Heading2,
  Heading3,
  Italic,
  LayoutGrid,
  Lightbulb,
  List,
  ListOrdered,
  Plus,
  Table,
  Trash2,
  Type,
  X,
} from "lucide-react";

type BlockType = "text" | "h1" | "h2" | "h3" | "bullet" | "number" | "callout" | "columns" | "table" | "flow";
type CalloutTone = "yellow_background" | "red_background" | "green_background" | "blue_background";
type ColColor = "blue" | "purple" | "green" | "red" | "gray";

interface DraftBlock {
  id: string;
  type: BlockType;
  text: string;
  indent?: number;
  title?: string;
  tone?: CalloutTone;
  colLeftTitle?: string;
  colLeftText?: string;
  colLeftColor?: ColColor;
  colRightTitle?: string;
  colRightText?: string;
  colRightColor?: ColColor;
  headers?: string[];
  rows?: string[][];
  steps?: string[];
}

interface SlashCommand {
  id: string;
  type: BlockType;
  label: string;
  desc: string;
  keywords: string[];
  icon: ComponentType<{ className?: string }>;
  preset?: Partial<DraftBlock>;
}

const CALLOUT_TONES: Record<CalloutTone, { label: string; icon: string; cls: string }> = {
  yellow_background: { label: "Regra de ouro", icon: "💡", cls: "border-[#F2E2B1] bg-[#FBF3DB]" },
  red_background: { label: "Contraindicação", icon: "🚫", cls: "border-[#F6D0D2] bg-[#FDEBEC]" },
  green_background: { label: "Conduta", icon: "✅", cls: "border-[#D3E3D1] bg-[#EDF3EC]" },
  blue_background: { label: "Conceito", icon: "📌", cls: "border-[#CBE3EE] bg-[#E7F3F8]" },
};

const COL_COLORS: Record<ColColor, { label: string; cls: string; titleCls: string }> = {
  blue: { label: "Azul", cls: "border-[#CCE2EC] bg-[#F1F7FA]", titleCls: "text-[#0F5C8C]" },
  purple: { label: "Roxo", cls: "border-[#E1D7EB] bg-[#F7F4FA]", titleCls: "text-[#5B3587]" },
  green: { label: "Verde", cls: "border-[#D3E3D1] bg-[#F3F8F2]", titleCls: "text-[#1E6B3A]" },
  red: { label: "Vermelho", cls: "border-[#F4D0D2] bg-[#FDF3F4]", titleCls: "text-[#A6262F]" },
  gray: { label: "Cinza", cls: "border-[#E2E2DF] bg-[#F6F6F5]", titleCls: "text-slate-700" },
};

const SLASH_COMMANDS: SlashCommand[] = [
  { id: "h1", type: "h1", label: "Título grande (H1)", desc: "Novo grande bloco da aula", keywords: ["h1", "titulo", "bloco", "secao"], icon: Heading1 },
  { id: "h2", type: "h2", label: "Subtítulo (H2)", desc: "Subseção em azul clínico", keywords: ["h2", "subtitulo", "subsecao"], icon: Heading2 },
  { id: "h3", type: "h3", label: "Subtópico (H3)", desc: "Divisão interna pontual", keywords: ["h3", "subtopico"], icon: Heading3 },
  { id: "bullet", type: "bullet", label: "Lista com marcadores", desc: "Tab / Shift+Tab muda o nível", keywords: ["lista", "bullet", "topico", "item"], icon: List },
  { id: "number", type: "number", label: "Lista numerada", desc: "Passos ou ordem sequencial", keywords: ["numero", "numerada", "ordem", "passos"], icon: ListOrdered },
  { id: "table", type: "table", label: "Tabela editável", desc: "Classificações, drogas e critérios", keywords: ["tabela", "table", "escore", "quadro", "grid"], icon: Table },
  { id: "columns", type: "columns", label: "Comparação em 2 colunas", desc: "Lado a lado com cor semântica", keywords: ["colunas", "2col", "comparar", "vs", "diferencial"], icon: LayoutGrid },
  {
    id: "callout_red",
    type: "callout",
    label: "Alerta / Contraindicação",
    desc: "Bloco vermelho pastel (🚫)",
    keywords: ["alerta", "contra", "ci", "pegadinha", "vermelho", "proibido", "callout"],
    icon: AlertTriangle,
    preset: { tone: "red_background", title: "Contraindicações" },
  },
  {
    id: "callout_yellow",
    type: "callout",
    label: "Regra de ouro / Macete",
    desc: "Bloco amarelo pastel (💡)",
    keywords: ["ouro", "macete", "dica", "amarelo", "bizu", "callout"],
    icon: Lightbulb,
    preset: { tone: "yellow_background", title: "Regra de ouro" },
  },
  {
    id: "callout_green",
    type: "callout",
    label: "Conduta / 1ª escolha",
    desc: "Bloco verde pastel (✅)",
    keywords: ["conduta", "tratamento", "escolha", "verde", "callout"],
    icon: CheckCircle2,
    preset: { tone: "green_background", title: "Conduta inicial" },
  },
  { id: "flow", type: "flow", label: "Fluxograma →", desc: "Sequência causal ou algoritmo", keywords: ["fluxo", "fluxograma", "algoritmo", "seta", "cascata"], icon: ArrowRight },
  { id: "text", type: "text", label: "Texto simples", desc: "Parágrafo ou definição curta", keywords: ["texto", "paragrafo", "definicao"], icon: Type },
];

const CLINICAL_SYMBOLS = ["→", "≥", "≤", "±", "β", "α", "↑", "↓"];

function uid(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) return crypto.randomUUID();
  return `${Date.now().toString(36)}_${Math.random().toString(36).slice(2, 9)}`;
}

function makeBlock(type: BlockType, overrides: Partial<DraftBlock> = {}): DraftBlock {
  const base: DraftBlock = { id: uid(), type, text: "" };
  if (type === "bullet" || type === "number") base.indent = 0;
  if (type === "callout") {
    base.tone = "yellow_background";
    base.title = "Destaque";
  }
  if (type === "columns") {
    base.colLeftTitle = "Lado A";
    base.colLeftText = "";
    base.colLeftColor = "blue";
    base.colRightTitle = "Lado B";
    base.colRightText = "";
    base.colRightColor = "purple";
  }
  if (type === "table") {
    base.headers = ["Critério", "Detalhe"];
    base.rows = [["", ""], ["", ""]];
  }
  if (type === "flow") {
    base.title = "";
    base.steps = ["", "", ""];
  }
  return { ...base, ...overrides, id: overrides.id || base.id };
}

function cleanCell(raw: string): string {
  return String(raw || "")
    .trim()
    .replace(/\|/g, "/")
    .replace(/\r?\n/g, " \\n ");
}

function serializeBlocks(blocks: DraftBlock[]): string {
  const out: string[] = [];
  let numSeq = 0;

  for (const b of blocks) {
    if (b.type === "number") {
      numSeq += 1;
    } else {
      numSeq = 0;
    }

    if (b.type === "text") {
      if (b.text.trim()) out.push(b.text.trim());
    } else if (b.type === "h1") {
      if (b.text.trim()) out.push(`# ${b.text.trim()}`);
    } else if (b.type === "h2") {
      if (b.text.trim()) out.push(`## ${b.text.trim()}`);
    } else if (b.type === "h3") {
      if (b.text.trim()) out.push(`### ${b.text.trim()}`);
    } else if (b.type === "bullet") {
      if (b.text.trim()) out.push(`${"  ".repeat(b.indent || 0)}- ${b.text.trim()}`);
    } else if (b.type === "number") {
      if (b.text.trim()) out.push(`${"  ".repeat(b.indent || 0)}${numSeq}. ${b.text.trim()}`);
    } else if (b.type === "callout") {
      const tone = b.tone || "yellow_background";
      const meta = CALLOUT_TONES[tone];
      const title = (b.title || "").trim();
      const body = b.text.trim();
      if (title || body) {
        out.push(`[BLOCO CALLOUT cor=${tone} icone=${meta.icon}${title ? ` titulo="${title}"` : ""}]\n${body}\n[/CALLOUT]`);
      }
    } else if (b.type === "columns") {
      const lt = (b.colLeftTitle || "").trim();
      const lb = (b.colLeftText || "").trim();
      const rt = (b.colRightTitle || "").trim();
      const rb = (b.colRightText || "").trim();
      if (lt || lb || rt || rb) {
        out.push(
          `[BLOCO 2 COLUNAS]\n` +
            `[COLUNA_ESQUERDA cor=${b.colLeftColor || "blue"} titulo="${lt || "Coluna A"}"]\n${lb}\n[/COLUNA_ESQUERDA]\n` +
            `[COLUNA_DIREITA cor=${b.colRightColor || "purple"} titulo="${rt || "Coluna B"}"]\n${rb}\n[/COLUNA_DIREITA]\n` +
            `[/2 COLUNAS]`
        );
      }
    } else if (b.type === "table") {
      const headers = b.headers || [];
      const rows = (b.rows || []).filter((r) => r.some((c) => c.trim()));
      const hasHeader = headers.some((h) => h.trim());
      if (hasHeader && rows.length) {
        const w = headers.length;
        const headLine = `| ${headers.map((h) => cleanCell(h) || "-").join(" | ")} |`;
        const sepLine = `| ${Array(w).fill("---").join(" | ")} |`;
        const bodyLines = rows.map(
          (r) => `| ${Array.from({ length: w }, (_, i) => cleanCell(r[i] || "")).join(" | ")} |`
        );
        out.push(`[BLOCO TABELA]\n${headLine}\n${sepLine}\n${bodyLines.join("\n")}\n[/TABELA]`);
      }
    } else if (b.type === "flow") {
      const steps = (b.steps || []).map((s) => s.trim()).filter(Boolean);
      const title = (b.title || "").trim();
      if (steps.length) {
        out.push(`[BLOCO FLUXOGRAMA${title ? ` titulo="${title}"` : ""}]\n${steps.join(" → ")}\n[/FLUXOGRAMA]`);
      }
    }
  }

  return out.join("\n\n").trim();
}

function parseTextToBlocks(raw: string): DraftBlock[] {
  const lines = raw.replace(/\r\n/g, "\n").split("\n");
  const result: DraftBlock[] = [];
  let i = 0;

  while (i < lines.length) {
    const line = lines[i];
    const trimmed = line.trim();
    if (!trimmed) {
      i += 1;
      continue;
    }

    if (trimmed.includes("|") && i + 1 < lines.length && lines[i + 1].trim().includes("|")) {
      const tableLines: string[] = [];
      while (i < lines.length && lines[i].trim().includes("|")) {
        tableLines.push(lines[i].trim());
        i += 1;
      }
      const parsedRows = tableLines
        .filter((l) => !/^\|?[\s:-]+(\|[\s:-]+)+\|?$/.test(l))
        .map((l) =>
          l
            .replace(/^\|/, "")
            .replace(/\|$/, "")
            .split("|")
            .map((c) => c.trim())
        );
      if (parsedRows.length >= 2 && parsedRows[0].length >= 2) {
        const width = parsedRows[0].length;
        result.push(
          makeBlock("table", {
            headers: parsedRows[0],
            rows: parsedRows.slice(1).map((r) => Array.from({ length: width }, (_, ci) => r[ci] || "")),
          })
        );
        continue;
      }
    }

    if (trimmed.startsWith("### ")) {
      result.push(makeBlock("h3", { text: trimmed.slice(4) }));
    } else if (trimmed.startsWith("## ")) {
      result.push(makeBlock("h2", { text: trimmed.slice(3) }));
    } else if (trimmed.startsWith("# ")) {
      result.push(makeBlock("h1", { text: trimmed.slice(2) }));
    } else if (/^[-*•]\s+/.test(trimmed)) {
      const spaces = line.length - line.trimStart().length;
      const indent = Math.min(2, Math.floor(spaces / 2));
      result.push(makeBlock("bullet", { text: trimmed.replace(/^[-*•]\s+/, ""), indent }));
    } else if (/^\d+[.)]\s+/.test(trimmed)) {
      const spaces = line.length - line.trimStart().length;
      const indent = Math.min(2, Math.floor(spaces / 2));
      result.push(makeBlock("number", { text: trimmed.replace(/^\d+[.)]\s+/, ""), indent }));
    } else if (trimmed.startsWith("> ")) {
      result.push(makeBlock("callout", { tone: "yellow_background", title: "Destaque", text: trimmed.slice(2) }));
    } else {
      result.push(makeBlock("text", { text: trimmed }));
    }
    i += 1;
  }

  return result.length ? result : [makeBlock("text")];
}

interface AutoTextareaProps {
  value: string;
  onChange: (val: string) => void;
  onKeyDown?: (e: KeyboardEvent<HTMLTextAreaElement>) => void;
  onFocus?: (el: HTMLTextAreaElement) => void;
  onPaste?: (e: ClipboardEvent<HTMLTextAreaElement>) => void;
  placeholder?: string;
  className?: string;
  inputRef?: (el: HTMLTextAreaElement | null) => void;
  minHeight?: number;
}

function AutoTextarea({
  value,
  onChange,
  onKeyDown,
  onFocus,
  onPaste,
  placeholder,
  className = "",
  inputRef,
  minHeight = 26,
}: AutoTextareaProps) {
  const localRef = useRef<HTMLTextAreaElement | null>(null);

  useLayoutEffect(() => {
    const el = localRef.current;
    if (!el) return;
    el.style.height = "0px";
    el.style.height = `${Math.max(minHeight, el.scrollHeight)}px`;
  }, [value, minHeight]);

  return (
    <textarea
      ref={(el) => {
        localRef.current = el;
        inputRef?.(el);
      }}
      rows={1}
      value={value}
      onChange={(e) => onChange(e.target.value)}
      onKeyDown={onKeyDown}
      onFocus={(e) => onFocus?.(e.currentTarget)}
      onPaste={onPaste}
      placeholder={placeholder}
      className={`w-full resize-none overflow-hidden bg-transparent focus:outline-none ${className}`}
    />
  );
}

interface Props {
  resetSignal: number;
  storageKey?: string;
  onChange: (serialized: string, hasContent: boolean) => void;
  onSubmit: (serialized: string) => void;
  onPasteImage?: (file: File) => void;
}

export function RichNoteComposer({ resetSignal, storageKey, onChange, onSubmit, onPasteImage }: Props) {
  const [blocks, setBlocks] = useState<DraftBlock[]>(() => {
    if (storageKey) {
      try {
        const saved = localStorage.getItem(storageKey);
        if (saved) {
          const parsed = JSON.parse(saved);
          if (Array.isArray(parsed) && parsed.length > 0) return parsed as DraftBlock[];
        }
      } catch {
        // ignora storage invalido
      }
    }
    return [makeBlock("text")];
  });

  const [rawMode, setRawMode] = useState(false);
  const [rawText, setRawText] = useState("");
  const [activeId, setActiveId] = useState<string>(blocks[0]?.id || "");
  const [slashBlockId, setSlashBlockId] = useState<string | null>(null);
  const [slashIndex, setSlashIndex] = useState(0);

  const refsMap = useRef(new Map<string, HTMLTextAreaElement | HTMLInputElement | null>());
  const lastFocusedElRef = useRef<HTMLTextAreaElement | HTMLInputElement | null>(null);
  const rawRef = useRef<HTMLTextAreaElement | null>(null);
  const onChangeRef = useRef(onChange);
  const didMountRef = useRef(false);
  onChangeRef.current = onChange;

  const serialized = useMemo(() => (rawMode ? rawText.trim() : serializeBlocks(blocks)), [rawMode, rawText, blocks]);

  useEffect(() => {
    onChangeRef.current(serialized, serialized.length > 0);
    if (storageKey && !rawMode) {
      try {
        localStorage.setItem(storageKey, JSON.stringify(blocks));
      } catch {
        // ignora quota excedida
      }
    }
  }, [serialized, blocks, rawMode, storageKey]);

  useEffect(() => {
    if (!didMountRef.current) {
      didMountRef.current = true;
      return;
    }
    const fresh = makeBlock("text");
    setBlocks([fresh]);
    setRawText("");
    setActiveId(fresh.id);
    setSlashBlockId(null);
    if (storageKey) {
      try {
        localStorage.removeItem(storageKey);
      } catch {
        // ignora
      }
    }
    requestAnimationFrame(() => {
      if (rawMode) rawRef.current?.focus();
      else refsMap.current.get(fresh.id)?.focus();
    });
  }, [resetSignal, rawMode, storageKey]);

  const focusField = (key: string, atEnd = true) => {
    requestAnimationFrame(() => {
      const el = refsMap.current.get(key);
      if (!el) return;
      el.focus();
      if (atEnd && "setSelectionRange" in el) {
        const len = el.value.length;
        el.setSelectionRange(len, len);
      }
    });
  };

  const updateBlock = (id: string, patch: Partial<DraftBlock>) => {
    setBlocks((prev) => prev.map((b) => (b.id === id ? { ...b, ...patch } : b)));
  };

  const insertAfter = (afterId: string | null, next: DraftBlock, focusKey?: string) => {
    setBlocks((prev) => {
      if (!afterId) return [...prev, next];
      const idx = prev.findIndex((b) => b.id === afterId);
      if (idx === -1) return [...prev, next];
      const copy = [...prev];
      copy.splice(idx + 1, 0, next);
      return copy;
    });
    setActiveId(next.id);
    focusField(focusKey || next.id);
  };

  const removeBlock = (id: string) => {
    setBlocks((prev) => {
      if (prev.length <= 1) {
        const fresh = makeBlock("text");
        setActiveId(fresh.id);
        focusField(fresh.id);
        return [fresh];
      }
      const idx = prev.findIndex((b) => b.id === id);
      const nextList = prev.filter((b) => b.id !== id);
      const focusTarget = nextList[Math.max(0, idx - 1)];
      if (focusTarget) {
        setActiveId(focusTarget.id);
        focusField(focusTarget.id);
      }
      return nextList;
    });
    if (slashBlockId === id) setSlashBlockId(null);
  };

  const moveBlock = (id: string, dir: -1 | 1) => {
    setBlocks((prev) => {
      const idx = prev.findIndex((b) => b.id === id);
      const target = idx + dir;
      if (idx === -1 || target < 0 || target >= prev.length) return prev;
      const copy = [...prev];
      const [item] = copy.splice(idx, 1);
      copy.splice(target, 0, item);
      return copy;
    });
    focusField(id);
  };

  const slashBlock = blocks.find((b) => b.id === slashBlockId) || null;
  const slashQuery = slashBlock && slashBlock.text.startsWith("/") ? slashBlock.text.slice(1).toLowerCase().trim() : "";
  const filteredCommands = useMemo(() => {
    if (!slashBlockId) return [];
    if (!slashQuery) return SLASH_COMMANDS;
    return SLASH_COMMANDS.filter(
      (c) =>
        c.label.toLowerCase().includes(slashQuery) ||
        c.desc.toLowerCase().includes(slashQuery) ||
        c.keywords.some((k) => k.includes(slashQuery))
    );
  }, [slashBlockId, slashQuery]);

  const applySlashCommand = (blockId: string, cmd: SlashCommand) => {
    const converted = makeBlock(cmd.type, { ...(cmd.preset || {}), id: blockId, text: "" });
    setBlocks((prev) => prev.map((b) => (b.id === blockId ? converted : b)));
    setSlashBlockId(null);
    setSlashIndex(0);
    if (cmd.type === "table") focusField(`${blockId}_h_0`);
    else if (cmd.type === "columns") focusField(`${blockId}_lt`);
    else if (cmd.type === "flow") focusField(`${blockId}_s_0`);
    else focusField(blockId);
  };

  const addQuickBlock = (cmd: SlashCommand) => {
    if (rawMode) {
      const converted = parseTextToBlocks(rawText);
      const next = makeBlock(cmd.type, cmd.preset || {});
      setBlocks([...converted, next]);
      setRawMode(false);
      setActiveId(next.id);
      focusField(cmd.type === "table" ? `${next.id}_h_0` : cmd.type === "columns" ? `${next.id}_lt` : cmd.type === "flow" ? `${next.id}_s_0` : next.id);
      return;
    }
    const current = blocks.find((b) => b.id === activeId);
    if (current && current.type === "text" && !current.text.trim()) {
      applySlashCommand(current.id, cmd);
      return;
    }
    const next = makeBlock(cmd.type, cmd.preset || {});
    insertAfter(
      activeId || blocks[blocks.length - 1]?.id || null,
      next,
      cmd.type === "table" ? `${next.id}_h_0` : cmd.type === "columns" ? `${next.id}_lt` : cmd.type === "flow" ? `${next.id}_s_0` : next.id
    );
  };

  const insertInlineIntoFocused = (prefix: string, suffix = "", fallback = "") => {
    const el = lastFocusedElRef.current;
    if (!el) return;
    const start = el.selectionStart ?? el.value.length;
    const end = el.selectionEnd ?? el.value.length;
    const selected = el.value.slice(start, end) || fallback;
    const nextVal = el.value.slice(0, start) + prefix + selected + suffix + el.value.slice(end);
    const nativeSetter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(el), "value")?.set;
    if (nativeSetter) {
      nativeSetter.call(el, nextVal);
      el.dispatchEvent(new Event("input", { bubbles: true }));
    }
    requestAnimationFrame(() => {
      el.focus();
      const pos = start + prefix.length + selected.length + suffix.length;
      el.setSelectionRange(pos, pos);
    });
  };

  const handleGlobalShortcut = (e: KeyboardEvent<HTMLTextAreaElement | HTMLInputElement>) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      if (serialized) onSubmit(serialized);
      return true;
    }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "b") {
      e.preventDefault();
      lastFocusedElRef.current = e.currentTarget;
      insertInlineIntoFocused("**", "**", "termo");
      return true;
    }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "i") {
      e.preventDefault();
      lastFocusedElRef.current = e.currentTarget;
      insertInlineIntoFocused("*", "*", "ênfase");
      return true;
    }
    if (e.key === "Tab" && !e.shiftKey) {
      e.preventDefault();
      lastFocusedElRef.current = e.currentTarget;
      insertInlineIntoFocused("  ");
      return true;
    }
    return false;
  };

  const handleTextChange = (b: DraftBlock, val: string) => {
    // Atalhos Markdown ao digitar espaço no início da linha
    if (b.type === "text") {
      if (val === "# ") return updateBlock(b.id, { type: "h1", text: "" });
      if (val === "## ") return updateBlock(b.id, { type: "h2", text: "" });
      if (val === "### ") return updateBlock(b.id, { type: "h3", text: "" });
      if (val === "- " || val === "* ") return updateBlock(b.id, { type: "bullet", indent: 0, text: "" });
      if (val === "1. ") return updateBlock(b.id, { type: "number", indent: 0, text: "" });
      if (val === "> ") return updateBlock(b.id, { type: "callout", tone: "yellow_background", title: "Regra de ouro", text: "" });
      if (val === "! ") return updateBlock(b.id, { type: "callout", tone: "red_background", title: "Contraindicação", text: "" });
    }
    if (val.startsWith("/") && !val.includes("\n") && !val.includes(" ")) {
      setSlashBlockId(b.id);
      setSlashIndex(0);
    } else if (slashBlockId === b.id) {
      setSlashBlockId(null);
    }
    updateBlock(b.id, { text: val });
  };

  const handleTextKeyDown = (b: DraftBlock, e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (handleGlobalShortcut(e)) return;

    if (slashBlockId === b.id && filteredCommands.length > 0) {
      if (e.key === "ArrowDown") {
        e.preventDefault();
        setSlashIndex((i) => (i + 1) % filteredCommands.length);
        return;
      }
      if (e.key === "ArrowUp") {
        e.preventDefault();
        setSlashIndex((i) => (i - 1 + filteredCommands.length) % filteredCommands.length);
        return;
      }
      if (e.key === "Enter") {
        e.preventDefault();
        applySlashCommand(b.id, filteredCommands[slashIndex] || filteredCommands[0]);
        return;
      }
      if (e.key === "Escape") {
        e.preventDefault();
        setSlashBlockId(null);
        return;
      }
    }

    if (e.altKey && e.key === "ArrowUp") {
      e.preventDefault();
      moveBlock(b.id, -1);
      return;
    }
    if (e.altKey && e.key === "ArrowDown") {
      e.preventDefault();
      moveBlock(b.id, 1);
      return;
    }

    if (e.key === "Tab") {
      e.preventDefault();
      if (b.type === "text") {
        if (!e.shiftKey) {
          updateBlock(b.id, { type: "bullet", indent: 1 });
        }
        return;
      }
      if (b.type === "bullet" || b.type === "number") {
        const cur = b.indent || 0;
        if (e.shiftKey) {
          if (cur <= 0) updateBlock(b.id, { type: "text", indent: 0 });
          else updateBlock(b.id, { indent: cur - 1 });
        } else {
          updateBlock(b.id, { indent: Math.min(3, cur + 1) });
        }
      }
      return;
    }

    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      if (b.type === "bullet" || b.type === "number") {
        if (!b.text.trim()) {
          if ((b.indent || 0) > 0) updateBlock(b.id, { indent: (b.indent || 0) - 1 });
          else updateBlock(b.id, { type: "text", indent: 0 });
          return;
        }
        insertAfter(b.id, makeBlock(b.type, { indent: b.indent || 0 }));
        return;
      }
      insertAfter(b.id, makeBlock("text"));
      return;
    }

    if (e.key === "Backspace" && !b.text) {
      if (b.type !== "text") {
        e.preventDefault();
        updateBlock(b.id, { type: "text", indent: 0 });
        return;
      }
      if (blocks.length > 1) {
        e.preventDefault();
        removeBlock(b.id);
      }
    }
  };

  const checkImagePaste = (e: ClipboardEvent<HTMLTextAreaElement | HTMLInputElement>): boolean => {
    if (!onPasteImage) return false;
    const files = Array.from(e.clipboardData?.files || []);
    const img = files.find((f) => f.type.startsWith("image/"));
    if (img) {
      e.preventDefault();
      onPasteImage(img);
      return true;
    }
    return false;
  };

  const handleTextPaste = (b: DraftBlock, e: ClipboardEvent<HTMLTextAreaElement>) => {
    if (checkImagePaste(e)) return;
    if (b.type === "text" && !b.text.trim()) {
      const clip = e.clipboardData?.getData("text/plain") || "";
      if (clip.includes("\n")) {
        const parsed = parseTextToBlocks(clip);
        if (parsed.length > 1) {
          e.preventDefault();
          setBlocks((prev) => {
            const idx = prev.findIndex((x) => x.id === b.id);
            if (idx === -1) return prev;
            const copy = [...prev];
            copy.splice(idx, 1, ...parsed);
            return copy;
          });
          const last = parsed[parsed.length - 1];
          setActiveId(last.id);
          focusField(last.id);
        }
      }
    }
  };

  const quickBarIds = ["h1", "h2", "bullet", "table", "columns", "callout_red", "callout_yellow", "flow"];
  const quickCommands = quickBarIds.map((id) => SLASH_COMMANDS.find((c) => c.id === id)!);

  let numCounter = 0;

  return (
    <div className="overflow-visible rounded-xl border border-slate-200 bg-white shadow-2xs focus-within:border-sky-600 focus-within:ring-2 focus-within:ring-sky-100">
      {/* Cabeçalho compacto com inserção rápida de blocos e alternância Blocos / Texto */}
      <div className="flex flex-wrap items-center justify-between gap-1.5 border-b border-slate-100 bg-slate-50/80 px-2.5 py-1.5 rounded-t-xl">
        <div className="flex flex-wrap items-center gap-1">
          {quickCommands.map((cmd) => {
            const Icon = cmd.icon;
            const short =
              cmd.id === "h1"
                ? "H1"
                : cmd.id === "h2"
                  ? "H2"
                  : cmd.id === "bullet"
                    ? "Lista"
                    : cmd.id === "table"
                      ? "Tabela"
                      : cmd.id === "columns"
                        ? "2 Cols"
                        : cmd.id === "callout_red"
                          ? "Alerta"
                          : cmd.id === "callout_yellow"
                            ? "Bizu"
                            : "Fluxo";
            return (
              <button
                key={cmd.id}
                type="button"
                title={cmd.label}
                onClick={() => addQuickBlock(cmd)}
                className="inline-flex items-center gap-1 rounded-md border border-slate-200/90 bg-white px-2 py-1 text-[11px] font-medium text-slate-700 transition hover:border-sky-300 hover:bg-sky-50 hover:text-sky-900"
              >
                <Icon className="h-3 w-3 text-slate-500" />
                <span>{short}</span>
              </button>
            );
          })}
        </div>

        <button
          type="button"
          onClick={() => {
            if (!rawMode) {
              setRawText(serializeBlocks(blocks));
              setRawMode(true);
              setSlashBlockId(null);
            } else {
              const parsed = parseTextToBlocks(rawText);
              setBlocks(parsed);
              setActiveId(parsed[0].id);
              setRawMode(false);
            }
          }}
          className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] font-semibold text-slate-500 hover:bg-slate-200/60 hover:text-slate-800"
          title="Alternar entre editor visual em blocos e texto livre"
        >
          {rawMode ? <FileText className="h-3 w-3" /> : <AlignLeft className="h-3 w-3" />}
          <span>{rawMode ? "Blocos" : "Texto"}</span>
        </button>
      </div>

      {/* Área principal de edição */}
      {rawMode ? (
        <textarea
          ref={(el) => {
            rawRef.current = el;
            lastFocusedElRef.current = el;
          }}
          rows={9}
          value={rawText}
          onChange={(e) => setRawText(e.target.value)}
          onFocus={(e) => {
            lastFocusedElRef.current = e.currentTarget;
          }}
          onKeyDown={handleGlobalShortcut}
          onPaste={(e) => checkImagePaste(e)}
          placeholder="Modo texto livre. Cole anotações brutas, use Markdown (#, ##, -, **negrito**) ou aperte Ctrl + Enter para enviar."
          className="w-full min-h-[210px] resize-y rounded-none border-0 bg-white px-3.5 py-3 text-sm leading-relaxed text-slate-900 placeholder:text-slate-400 focus:outline-none"
        />
      ) : (
        <div className="min-h-[210px] space-y-1.5 px-3 py-3">
          {blocks.map((b, bIdx) => {
            if (b.type === "number") numCounter += 1;
            else numCounter = 0;
            const currentNum = numCounter;
            const isActive = activeId === b.id;

            return (
              <div
                key={b.id}
                className={`group relative rounded-lg px-1.5 py-1 transition-colors ${
                  isActive ? "bg-slate-50/80" : "hover:bg-slate-50/50"
                }`}
              >
                {/* Controles discretos do bloco no hover */}
                <div className="absolute -top-2.5 right-1 z-10 flex items-center gap-0.5 rounded-md border border-slate-200 bg-white px-0.5 py-0.5 opacity-0 shadow-2xs transition group-hover:opacity-100">
                  <button
                    type="button"
                    disabled={bIdx === 0}
                    onClick={() => moveBlock(b.id, -1)}
                    className="rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700 disabled:opacity-30"
                    title="Subir bloco (Alt + ↑)"
                  >
                    <ArrowUp className="h-3 w-3" />
                  </button>
                  <button
                    type="button"
                    disabled={bIdx === blocks.length - 1}
                    onClick={() => moveBlock(b.id, 1)}
                    className="rounded p-0.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700 disabled:opacity-30"
                    title="Descer bloco (Alt + ↓)"
                  >
                    <ArrowDown className="h-3 w-3" />
                  </button>
                  <button
                    type="button"
                    onClick={() => removeBlock(b.id)}
                    className="rounded p-0.5 text-slate-400 hover:bg-red-50 hover:text-red-600"
                    title="Remover bloco"
                  >
                    <Trash2 className="h-3 w-3" />
                  </button>
                </div>

                {/* Renderização de cada tipo de bloco */}
                {(b.type === "text" || b.type === "h1" || b.type === "h2" || b.type === "h3") && (
                  <AutoTextarea
                    inputRef={(el) => refsMap.current.set(b.id, el)}
                    value={b.text}
                    onChange={(v) => handleTextChange(b, v)}
                    onKeyDown={(e) => handleTextKeyDown(b, e)}
                    onFocus={(el) => {
                      setActiveId(b.id);
                      lastFocusedElRef.current = el;
                    }}
                    onPaste={(e) => handleTextPaste(b, e)}
                    minHeight={b.type === "h1" ? 32 : 24}
                    placeholder={
                      b.type === "h1"
                        ? "Grande bloco da aula (H1)..."
                        : b.type === "h2"
                          ? "Subseção (H2)..."
                          : b.type === "h3"
                            ? "Subtópico (H3)..."
                            : bIdx === 0
                              ? 'Escreva livremente ou digite "/" para tabela, 2 colunas, alerta, fluxo...'
                              : 'Digite "/" para comandos...'
                    }
                    className={
                      b.type === "h1"
                        ? "border-b border-slate-200 pb-0.5 text-lg font-extrabold tracking-tight text-slate-950 placeholder:text-slate-300"
                        : b.type === "h2"
                          ? "text-[15.5px] font-bold text-[#0F5C8C] placeholder:text-sky-300"
                          : b.type === "h3"
                            ? "text-sm font-bold text-slate-800 placeholder:text-slate-300"
                            : "text-sm leading-relaxed text-slate-900 placeholder:text-slate-400"
                    }
                  />
                )}

                {(b.type === "bullet" || b.type === "number") && (
                  <div className="flex items-start gap-2" style={{ paddingLeft: `${(b.indent || 0) * 18}px` }}>
                    <span className="mt-0.5 w-4 shrink-0 text-right text-sm font-bold text-slate-500 select-none">
                      {b.type === "bullet" ? ((b.indent || 0) === 0 ? "•" : (b.indent || 0) === 1 ? "◦" : "▪") : `${currentNum}.`}
                    </span>
                    <AutoTextarea
                      inputRef={(el) => refsMap.current.set(b.id, el)}
                      value={b.text}
                      onChange={(v) => handleTextChange(b, v)}
                      onKeyDown={(e) => handleTextKeyDown(b, e)}
                      onFocus={(el) => {
                        setActiveId(b.id);
                        lastFocusedElRef.current = el;
                      }}
                      onPaste={(e) => handleTextPaste(b, e)}
                      placeholder="Tópico (Tab indenta · Enter continua)..."
                      className="text-sm leading-relaxed text-slate-900 placeholder:text-slate-400"
                    />
                  </div>
                )}

                {b.type === "callout" && (
                  <div className={`rounded-lg border p-3 ${CALLOUT_TONES[b.tone || "yellow_background"].cls}`}>
                    <div className="mb-1.5 flex flex-wrap items-center justify-between gap-1.5">
                      <div className="flex flex-1 items-center gap-1.5">
                        <span className="text-base">{CALLOUT_TONES[b.tone || "yellow_background"].icon}</span>
                        <input
                          value={b.title || ""}
                          onChange={(e) => updateBlock(b.id, { title: e.target.value })}
                          onFocus={(e) => {
                            setActiveId(b.id);
                            lastFocusedElRef.current = e.currentTarget;
                          }}
                          onKeyDown={handleGlobalShortcut}
                          placeholder="Título do quadro..."
                          className="w-full bg-transparent text-xs font-bold text-slate-950 placeholder:text-slate-400 focus:outline-none"
                        />
                      </div>
                      <div className="flex items-center gap-1">
                        {(Object.keys(CALLOUT_TONES) as CalloutTone[]).map((toneKey) => (
                          <button
                            key={toneKey}
                            type="button"
                            title={CALLOUT_TONES[toneKey].label}
                            onClick={() => updateBlock(b.id, { tone: toneKey })}
                            className={`rounded px-1.5 py-0.5 text-[11px] transition ${
                              b.tone === toneKey ? "bg-white shadow-2xs ring-1 ring-slate-300" : "opacity-60 hover:opacity-100"
                            }`}
                          >
                            {CALLOUT_TONES[toneKey].icon}
                          </button>
                        ))}
                      </div>
                    </div>
                    <AutoTextarea
                      inputRef={(el) => refsMap.current.set(b.id, el)}
                      value={b.text}
                      onChange={(v) => updateBlock(b.id, { text: v })}
                      onFocus={(el) => {
                        setActiveId(b.id);
                        lastFocusedElRef.current = el;
                      }}
                      onKeyDown={handleGlobalShortcut}
                      onPaste={(e) => checkImagePaste(e)}
                      minHeight={42}
                      placeholder="Macete, critérios ou itens (uma linha por tópico)..."
                      className="text-xs leading-relaxed text-slate-900 placeholder:text-slate-500"
                    />
                  </div>
                )}

                {b.type === "columns" && (
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                    {(["left", "right"] as const).map((side) => {
                      const color = (side === "left" ? b.colLeftColor : b.colRightColor) || (side === "left" ? "blue" : "purple");
                      const title = (side === "left" ? b.colLeftTitle : b.colRightTitle) || "";
                      const text = (side === "left" ? b.colLeftText : b.colRightText) || "";
                      const theme = COL_COLORS[color];
                      return (
                        <div key={side} className={`rounded-lg border p-2.5 ${theme.cls}`}>
                          <div className="mb-1.5 flex items-center gap-1 border-b border-black/10 pb-1">
                            <input
                              ref={(el) => {
                                refsMap.current.set(`${b.id}_${side === "left" ? "lt" : "rt"}`, el);
                              }}
                              value={title}
                              onChange={(e) =>
                                updateBlock(b.id, side === "left" ? { colLeftTitle: e.target.value } : { colRightTitle: e.target.value })
                              }
                              onFocus={(e) => {
                                setActiveId(b.id);
                                lastFocusedElRef.current = e.currentTarget;
                              }}
                              onKeyDown={handleGlobalShortcut}
                              placeholder={side === "left" ? "Título esquerda..." : "Título direita..."}
                              className={`w-full bg-transparent text-xs font-bold focus:outline-none ${theme.titleCls}`}
                            />
                            <select
                              value={color}
                              onChange={(e) =>
                                updateBlock(
                                  b.id,
                                  side === "left"
                                    ? { colLeftColor: e.target.value as ColColor }
                                    : { colRightColor: e.target.value as ColColor }
                                )
                              }
                              className="rounded border border-black/10 bg-white/80 px-1 py-0.5 text-[10px] text-slate-700"
                              title="Cor da coluna"
                            >
                              {(Object.keys(COL_COLORS) as ColColor[]).map((c) => (
                                <option key={c} value={c}>
                                  {COL_COLORS[c].label}
                                </option>
                              ))}
                            </select>
                          </div>
                          <AutoTextarea
                            value={text}
                            onChange={(v) =>
                              updateBlock(b.id, side === "left" ? { colLeftText: v } : { colRightText: v })
                            }
                            onFocus={(el) => {
                              setActiveId(b.id);
                              lastFocusedElRef.current = el;
                            }}
                            onKeyDown={handleGlobalShortcut}
                            onPaste={(e) => checkImagePaste(e)}
                            minHeight={58}
                            placeholder="Pontos desta coluna (1 por linha)..."
                            className="text-xs leading-relaxed text-slate-800 placeholder:text-slate-400"
                          />
                        </div>
                      );
                    })}
                  </div>
                )}

                {b.type === "table" && (
                  <div className="rounded-lg border border-slate-200 bg-white p-2">
                    <div className="overflow-x-auto">
                      <table className="w-full border-collapse text-xs">
                        <thead>
                          <tr className="bg-[#F1F1EF]">
                            {(b.headers || []).map((h, ci) => (
                              <th key={ci} className="border border-slate-200 p-1">
                                <div className="flex items-center gap-1">
                                  <input
                                    ref={(el) => {
                                      refsMap.current.set(`${b.id}_h_${ci}`, el);
                                    }}
                                    value={h}
                                    onChange={(e) => {
                                      const nextH = [...(b.headers || [])];
                                      nextH[ci] = e.target.value;
                                      updateBlock(b.id, { headers: nextH });
                                    }}
                                    onFocus={(e) => {
                                      setActiveId(b.id);
                                      lastFocusedElRef.current = e.currentTarget;
                                    }}
                                    onKeyDown={handleGlobalShortcut}
                                    placeholder={`Coluna ${ci + 1}`}
                                    className="w-full bg-transparent px-1 py-0.5 font-bold text-slate-900 focus:outline-none"
                                  />
                                  {(b.headers || []).length > 2 && (
                                    <button
                                      type="button"
                                      onClick={() =>
                                        updateBlock(b.id, {
                                          headers: (b.headers || []).filter((_, i) => i !== ci),
                                          rows: (b.rows || []).map((r) => r.filter((_, i) => i !== ci)),
                                        })
                                      }
                                      className="text-slate-400 hover:text-red-600"
                                      title="Remover coluna"
                                    >
                                      <X className="h-3 w-3" />
                                    </button>
                                  )}
                                </div>
                              </th>
                            ))}
                            <th className="w-6 border-0" />
                          </tr>
                        </thead>
                        <tbody>
                          {(b.rows || []).map((row, ri) => (
                            <tr key={ri}>
                              {(b.headers || []).map((_, ci) => (
                                <td key={ci} className="border border-slate-200 p-1 align-top">
                                  <AutoTextarea
                                    inputRef={(el) => {
                                      refsMap.current.set(`${b.id}_r_${ri}_c_${ci}`, el);
                                    }}
                                    value={row[ci] || ""}
                                    onChange={(v) => {
                                      const nextR = (b.rows || []).map((r, rIdx) =>
                                        rIdx === ri ? r.map((c, cIdx) => (cIdx === ci ? v : c)) : r
                                      );
                                      updateBlock(b.id, { rows: nextR });
                                    }}
                                    onFocus={(el) => {
                                      setActiveId(b.id);
                                      lastFocusedElRef.current = el;
                                    }}
                                    onKeyDown={(e) => {
                                      if (e.key === "Tab") {
                                        e.preventDefault();
                                        const colsCount = (b.headers || []).length;
                                        const rowsCount = (b.rows || []).length;
                                        if (e.shiftKey) {
                                          if (ci > 0) focusField(`${b.id}_r_${ri}_c_${ci - 1}`);
                                          else if (ri > 0) focusField(`${b.id}_r_${ri - 1}_c_${colsCount - 1}`);
                                          else focusField(`${b.id}_h_${colsCount - 1}`);
                                        } else if (ci + 1 < colsCount) {
                                          focusField(`${b.id}_r_${ri}_c_${ci + 1}`);
                                        } else if (ri + 1 < rowsCount) {
                                          focusField(`${b.id}_r_${ri + 1}_c_0`);
                                        } else {
                                          updateBlock(b.id, { rows: [...(b.rows || []), Array(colsCount).fill("")] });
                                          focusField(`${b.id}_r_${rowsCount}_c_0`);
                                        }
                                        return;
                                      }
                                      handleGlobalShortcut(e);
                                    }}
                                    minHeight={22}
                                    placeholder="..."
                                    className="px-1 py-0.5 text-xs text-slate-800"
                                  />
                                </td>
                              ))}
                              <td className="pl-1 align-middle">
                                {(b.rows || []).length > 1 && (
                                  <button
                                    type="button"
                                    onClick={() => updateBlock(b.id, { rows: (b.rows || []).filter((_, i) => i !== ri) })}
                                    className="text-slate-300 hover:text-red-600"
                                    title="Remover linha"
                                  >
                                    <X className="h-3 w-3" />
                                  </button>
                                )}
                              </td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                    <div className="mt-1.5 flex gap-1.5">
                      <button
                        type="button"
                        onClick={() =>
                          updateBlock(b.id, { rows: [...(b.rows || []), Array((b.headers || []).length).fill("")] })
                        }
                        className="inline-flex items-center gap-0.5 rounded border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] font-medium text-slate-600 hover:bg-slate-100"
                      >
                        <Plus className="h-3 w-3" /> Linha
                      </button>
                      <button
                        type="button"
                        onClick={() =>
                          updateBlock(b.id, {
                            headers: [...(b.headers || []), `Col ${(b.headers || []).length + 1}`],
                            rows: (b.rows || []).map((r) => [...r, ""]),
                          })
                        }
                        className="inline-flex items-center gap-0.5 rounded border border-slate-200 bg-slate-50 px-2 py-0.5 text-[11px] font-medium text-slate-600 hover:bg-slate-100"
                      >
                        <Plus className="h-3 w-3" /> Coluna
                      </button>
                    </div>
                  </div>
                )}

                {b.type === "flow" && (
                  <div className="rounded-lg border border-sky-200 bg-sky-50/45 p-2.5">
                    <input
                      value={b.title || ""}
                      onChange={(e) => updateBlock(b.id, { title: e.target.value })}
                      onFocus={(e) => {
                        setActiveId(b.id);
                        lastFocusedElRef.current = e.currentTarget;
                      }}
                      onKeyDown={handleGlobalShortcut}
                      placeholder="Título do fluxograma (opcional)..."
                      className="mb-2 w-full bg-transparent text-xs font-bold text-[#0F5C8C] placeholder:text-sky-400 focus:outline-none"
                    />
                    <div className="flex flex-wrap items-center gap-1.5">
                      {(b.steps || []).map((step, si) => (
                        <div key={si} className="flex items-center gap-1">
                          <div className="flex items-center gap-1 rounded-lg border border-sky-200 bg-white px-2 py-1 shadow-2xs">
                            <input
                              ref={(el) => {
                                refsMap.current.set(`${b.id}_s_${si}`, el);
                              }}
                              value={step}
                              onChange={(e) => {
                                const nextS = [...(b.steps || [])];
                                nextS[si] = e.target.value;
                                updateBlock(b.id, { steps: nextS });
                              }}
                              onFocus={(e) => {
                                setActiveId(b.id);
                                lastFocusedElRef.current = e.currentTarget;
                              }}
                              onKeyDown={(e) => {
                                if (handleGlobalShortcut(e)) return;
                                if (e.key === "Enter") {
                                  e.preventDefault();
                                  const nextS = [...(b.steps || [])];
                                  nextS.splice(si + 1, 0, "");
                                  updateBlock(b.id, { steps: nextS });
                                  focusField(`${b.id}_s_${si + 1}`);
                                }
                              }}
                              placeholder={`Etapa ${si + 1}`}
                              style={{ width: `${Math.max(10, Math.min(26, step.length + 2))}ch` }}
                              className="bg-transparent text-xs text-slate-900 placeholder:text-slate-400 focus:outline-none"
                            />
                            {(b.steps || []).length > 2 && (
                              <button
                                type="button"
                                onClick={() => updateBlock(b.id, { steps: (b.steps || []).filter((_, i) => i !== si) })}
                                className="text-slate-300 hover:text-red-600"
                              >
                                <X className="h-3 w-3" />
                              </button>
                            )}
                          </div>
                          {si < (b.steps || []).length - 1 && <ArrowRight className="h-3.5 w-3.5 shrink-0 text-sky-600" />}
                        </div>
                      ))}
                      <button
                        type="button"
                        onClick={() => {
                          const idx = (b.steps || []).length;
                          updateBlock(b.id, { steps: [...(b.steps || []), ""] });
                          focusField(`${b.id}_s_${idx}`);
                        }}
                        className="inline-flex items-center gap-0.5 rounded-lg border border-dashed border-sky-300 px-2 py-1 text-[11px] font-semibold text-sky-700 hover:bg-sky-100/60"
                      >
                        <Plus className="h-3 w-3" /> Etapa
                      </button>
                    </div>
                  </div>
                )}

                {/* Menu flutuante de /comandos */}
                {slashBlockId === b.id && filteredCommands.length > 0 && (
                  <div className="absolute left-2 z-40 mt-1 max-h-64 w-72 overflow-y-auto rounded-xl border border-slate-200 bg-white p-1.5 shadow-xl">
                    <div className="px-2 py-1 text-[10px] font-bold uppercase tracking-wider text-slate-400">
                      Inserir bloco
                    </div>
                    {filteredCommands.map((cmd, ci) => {
                      const Icon = cmd.icon;
                      const selected = ci === slashIndex;
                      return (
                        <button
                          key={cmd.id}
                          type="button"
                          onMouseDown={(e) => {
                            e.preventDefault();
                            applySlashCommand(b.id, cmd);
                          }}
                          className={`flex w-full items-center gap-2.5 rounded-lg px-2 py-1.5 text-left transition ${
                            selected ? "bg-sky-50 text-sky-950" : "text-slate-700 hover:bg-slate-50"
                          }`}
                        >
                          <div className="flex h-7 w-7 shrink-0 items-center justify-center rounded-md border border-slate-200 bg-white">
                            <Icon className="h-3.5 w-3.5 text-sky-700" />
                          </div>
                          <div className="min-w-0">
                            <div className="truncate text-xs font-semibold">{cmd.label}</div>
                            <div className="truncate text-[11px] text-slate-500">{cmd.desc}</div>
                          </div>
                        </button>
                      );
                    })}
                  </div>
                )}
              </div>
            );
          })}

          <button
            type="button"
            onClick={() => insertAfter(blocks[blocks.length - 1]?.id || null, makeBlock("text"))}
            className="mt-1 inline-flex items-center gap-1 rounded-md px-2 py-1 text-[11px] font-medium text-slate-400 hover:bg-slate-100 hover:text-slate-600"
          >
            <Plus className="h-3 w-3" /> Nova linha (ou digite /)
          </button>
        </div>
      )}

      {/* Rodapé com formatação inline, símbolos clínicos e atalhos */}
      <div className="flex flex-wrap items-center justify-between gap-2 rounded-b-xl border-t border-slate-100 bg-slate-50/70 px-2.5 py-1.5">
        <div className="flex flex-wrap items-center gap-0.5">
          <button
            type="button"
            title="Negrito (Ctrl + B)"
            onMouseDown={(e) => {
              e.preventDefault();
              insertInlineIntoFocused("**", "**", "termo");
            }}
            className="rounded p-1 text-slate-600 hover:bg-slate-200/70"
          >
            <Bold className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            title="Itálico (Ctrl + I)"
            onMouseDown={(e) => {
              e.preventDefault();
              insertInlineIntoFocused("*", "*", "ênfase");
            }}
            className="rounded p-1 text-slate-600 hover:bg-slate-200/70"
          >
            <Italic className="h-3.5 w-3.5" />
          </button>
          <span className="mx-1 h-3.5 w-px bg-slate-200" />
          {CLINICAL_SYMBOLS.map((sym) => (
            <button
              key={sym}
              type="button"
              onMouseDown={(e) => {
                e.preventDefault();
                insertInlineIntoFocused(sym === "β" || sym === "α" ? sym : ` ${sym} `);
              }}
              className="rounded px-1.5 py-0.5 text-xs font-medium text-slate-600 hover:bg-slate-200/70 hover:text-slate-900"
            >
              {sym}
            </button>
          ))}
        </div>
        <span className="text-[10.5px] text-slate-400">
          {!rawMode && `${blocks.length} bloco(s) · `}
          {serialized.length} chars · Ctrl+V cola print · Ctrl+Enter envia
        </span>
      </div>
    </div>
  );
}
