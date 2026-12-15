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
  ArrowRight,
  Bold,
  CheckCircle2,
  Heading1,
  Heading2,
  Heading3,
  Italic,
  LayoutGrid,
  Lightbulb,
  List,
  ListOrdered,
  Table,
} from "lucide-react";

interface SlashCommand {
  id: string;
  short: string;
  label: string;
  desc: string;
  keywords: string[];
  icon: ComponentType<{ className?: string }>;
  snippet: string;
  cursorOffset?: number;
}

const SLASH_COMMANDS: SlashCommand[] = [
  {
    id: "h1",
    short: "H1",
    label: "Título grande (H1)",
    desc: "Novo grande bloco da aula",
    keywords: ["h1", "titulo", "bloco", "secao"],
    icon: Heading1,
    snippet: "# ",
  },
  {
    id: "h2",
    short: "H2",
    label: "Subtítulo (H2)",
    desc: "Subseção em azul clínico",
    keywords: ["h2", "subtitulo", "subsecao"],
    icon: Heading2,
    snippet: "## ",
  },
  {
    id: "h3",
    short: "H3",
    label: "Subtópico (H3)",
    desc: "Divisão interna pontual",
    keywords: ["h3", "subtopico"],
    icon: Heading3,
    snippet: "### ",
  },
  {
    id: "bullet",
    short: "Lista",
    label: "Lista com marcadores",
    desc: "Enter continua · Tab indenta",
    keywords: ["lista", "bullet", "topico", "item"],
    icon: List,
    snippet: "- ",
  },
  {
    id: "number",
    short: "1. Lista",
    label: "Lista numerada",
    desc: "Passos sequenciais",
    keywords: ["numero", "numerada", "ordem", "passos"],
    icon: ListOrdered,
    snippet: "1. ",
  },
  {
    id: "table",
    short: "Tabela",
    label: "Tabela comparativa",
    desc: "Classificações, drogas e critérios",
    keywords: ["tabela", "table", "escore", "quadro"],
    icon: Table,
    snippet: "[BLOCO TABELA]\n| Critério | Detalhe |\n| --- | --- |\n|  |  |\n[/TABELA]\n",
    cursorOffset: 17,
  },
  {
    id: "columns",
    short: "2 Cols",
    label: "Comparação em 2 colunas",
    desc: "Lado a lado (azul vs roxo)",
    keywords: ["colunas", "2col", "comparar", "vs", "diferencial"],
    icon: LayoutGrid,
    snippet:
      '[BLOCO 2 COLUNAS]\n[COLUNA_ESQUERDA cor=blue titulo="Lado A"]\n- \n[/COLUNA_ESQUERDA]\n[COLUNA_DIREITA cor=purple titulo="Lado B"]\n- \n[/COLUNA_DIREITA]\n[/2 COLUNAS]\n',
    cursorOffset: 54,
  },
  {
    id: "callout_red",
    short: "Alerta",
    label: "Alerta / Contraindicação",
    desc: "Quadro vermelho pastel (🚫)",
    keywords: ["alerta", "contra", "ci", "pegadinha", "vermelho", "proibido"],
    icon: AlertTriangle,
    snippet: '[BLOCO CALLOUT cor=red_background icone=🚫 titulo="Contraindicações"]\n- \n[/CALLOUT]\n',
    cursorOffset: 51,
  },
  {
    id: "callout_yellow",
    short: "Bizu",
    label: "Regra de ouro / Macete",
    desc: "Quadro amarelo pastel (💡)",
    keywords: ["ouro", "macete", "dica", "amarelo", "bizu"],
    icon: Lightbulb,
    snippet: '[BLOCO CALLOUT cor=yellow_background icone=💡 titulo="Regra de ouro"]\n- \n[/CALLOUT]\n',
    cursorOffset: 54,
  },
  {
    id: "callout_green",
    short: "Conduta",
    label: "Conduta / 1ª escolha",
    desc: "Quadro verde pastel (✅)",
    keywords: ["conduta", "tratamento", "escolha", "verde"],
    icon: CheckCircle2,
    snippet: '[BLOCO CALLOUT cor=green_background icone=✅ titulo="Conduta inicial"]\n- \n[/CALLOUT]\n',
    cursorOffset: 53,
  },
  {
    id: "flow",
    short: "Fluxo",
    label: "Fluxograma →",
    desc: "Sequência causal ou algoritmo",
    keywords: ["fluxo", "fluxograma", "algoritmo", "seta", "cascata"],
    icon: ArrowRight,
    snippet: '[BLOCO FLUXOGRAMA titulo="Fluxo"]\nEtapa 1 → Etapa 2 → Etapa 3\n[/FLUXOGRAMA]\n',
    cursorOffset: 35,
  },
];

const QUICK_BAR_IDS = ["h1", "h2", "bullet", "table", "columns", "callout_red", "callout_yellow", "flow"];
const CLINICAL_SYMBOLS = ["→", "≥", "≤", "±", "β", "α", "↑", "↓"];

interface Props {
  resetSignal: number;
  storageKey?: string;
  dark?: boolean;
  onChange: (serialized: string, hasContent: boolean) => void;
  onSubmit: (serialized: string) => void;
  onPasteImage?: (file: File) => void;
}

export function RichNoteComposer({ resetSignal, storageKey, dark = false, onChange, onSubmit, onPasteImage }: Props) {
  const [text, setText] = useState<string>(() => {
    if (!storageKey) return "";
    try {
      const saved = localStorage.getItem(storageKey);
      if (!saved) return "";
      if (saved.startsWith("[")) {
        localStorage.removeItem(storageKey);
        return "";
      }
      return saved;
    } catch {
      return "";
    }
  });

  const [slashRange, setSlashRange] = useState<{ start: number; end: number; query: string } | null>(null);
  const [slashIndex, setSlashIndex] = useState(0);

  const taRef = useRef<HTMLTextAreaElement | null>(null);
  const onChangeRef = useRef(onChange);
  const didMountRef = useRef(false);
  onChangeRef.current = onChange;

  const trimmed = useMemo(() => text.trim(), [text]);
  const lineCount = useMemo(() => (text ? text.split("\n").length : 1), [text]);

  useEffect(() => {
    onChangeRef.current(trimmed, trimmed.length > 0);
    if (storageKey) {
      try {
        if (text) localStorage.setItem(storageKey, text);
        else localStorage.removeItem(storageKey);
      } catch {
        // ignora quota excedida
      }
    }
  }, [text, trimmed, storageKey]);

  useEffect(() => {
    if (!didMountRef.current) {
      didMountRef.current = true;
      return;
    }
    setText("");
    setSlashRange(null);
    if (storageKey) {
      try {
        localStorage.removeItem(storageKey);
      } catch {
        // ignora
      }
    }
    requestAnimationFrame(() => taRef.current?.focus());
  }, [resetSignal, storageKey]);

  useLayoutEffect(() => {
    const el = taRef.current;
    if (!el) return;
    el.style.height = "0px";
    el.style.height = `${Math.max(240, el.scrollHeight)}px`;
  }, [text]);

  const filteredCommands = useMemo(() => {
    if (!slashRange) return [];
    const q = slashRange.query.toLowerCase().trim();
    if (!q) return SLASH_COMMANDS;
    return SLASH_COMMANDS.filter(
      (c) =>
        c.label.toLowerCase().includes(q) ||
        c.desc.toLowerCase().includes(q) ||
        c.keywords.some((k) => k.includes(q))
    );
  }, [slashRange]);

  const updateSlashDetection = (val: string, cursor: number) => {
    const lineStart = val.lastIndexOf("\n", cursor - 1) + 1;
    const beforeCursor = val.slice(lineStart, cursor);
    const match = beforeCursor.match(/^\s*(\/[a-zA-Z0-9_-]*)$/);
    if (match) {
      const slashPos = lineStart + beforeCursor.indexOf("/");
      setSlashRange({ start: slashPos, end: cursor, query: match[1].slice(1) });
      setSlashIndex(0);
    } else {
      setSlashRange(null);
    }
  };

  const replaceSelection = (
    start: number,
    end: number,
    replacement: string,
    nextSelStart?: number,
    nextSelEnd?: number
  ) => {
    const nextVal = text.slice(0, start) + replacement + text.slice(end);
    setText(nextVal);
    setSlashRange(null);
    requestAnimationFrame(() => {
      const el = taRef.current;
      if (!el) return;
      el.focus();
      const s = nextSelStart ?? start + replacement.length;
      const e = nextSelEnd ?? s;
      el.setSelectionRange(s, e);
    });
  };

  const applySlashCommand = (cmd: SlashCommand) => {
    const el = taRef.current;
    const start = slashRange ? slashRange.start : (el?.selectionStart ?? text.length);
    const end = slashRange ? slashRange.end : (el?.selectionEnd ?? text.length);
    const needLeadingNewline = !slashRange && start > 0 && text[start - 1] !== "\n";
    const prefix = needLeadingNewline ? "\n" : "";
    const fullInsert = prefix + cmd.snippet;
    const cursorTarget =
      cmd.cursorOffset !== undefined
        ? start + prefix.length + cmd.cursorOffset
        : start + fullInsert.length;
    replaceSelection(start, end, fullInsert, cursorTarget, cursorTarget);
  };

  const wrapSelection = (prefix: string, suffix: string, fallback: string) => {
    const el = taRef.current;
    if (!el) return;
    const start = el.selectionStart ?? text.length;
    const end = el.selectionEnd ?? text.length;
    const selected = text.slice(start, end);
    if (selected) {
      replaceSelection(start, end, prefix + selected + suffix, start + prefix.length, end + prefix.length);
    } else {
      replaceSelection(
        start,
        end,
        prefix + fallback + suffix,
        start + prefix.length,
        start + prefix.length + fallback.length
      );
    }
  };

  const handleIndent = (unindent: boolean) => {
    const el = taRef.current;
    if (!el) return;
    const selStart = el.selectionStart ?? 0;
    const selEnd = el.selectionEnd ?? 0;

    const blockStart = text.lastIndexOf("\n", selStart - 1) + 1;
    const effectiveEnd = selEnd > selStart && text[selEnd - 1] === "\n" ? selEnd - 1 : selEnd;
    const nextNl = text.indexOf("\n", effectiveEnd);
    const blockEnd = nextNl === -1 ? text.length : nextNl;

    const slice = text.slice(blockStart, blockEnd);
    const lines = slice.split("\n");
    let firstLineDelta = 0;
    let totalDelta = 0;

    const updatedLines = lines.map((line, idx) => {
      if (unindent) {
        const m = line.match(/^( {1,2}|\t)/);
        if (!m) return line;
        const removed = m[0].length;
        if (idx === 0) firstLineDelta = -removed;
        totalDelta -= removed;
        return line.slice(removed);
      } else {
        if (idx === 0) firstLineDelta = 2;
        totalDelta += 2;
        return "  " + line;
      }
    });

    const newSlice = updatedLines.join("\n");
    const newStart = Math.max(blockStart, selStart + firstLineDelta);
    const newEnd = selStart === selEnd ? newStart : Math.max(newStart, selEnd + totalDelta);
    replaceSelection(blockStart, blockEnd, newSlice, newStart, newEnd);
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if ((e.ctrlKey || e.metaKey) && e.key === "Enter") {
      e.preventDefault();
      if (trimmed) onSubmit(trimmed);
      return;
    }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "b") {
      e.preventDefault();
      wrapSelection("**", "**", "termo");
      return;
    }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "i") {
      e.preventDefault();
      wrapSelection("*", "*", "ênfase");
      return;
    }

    if (slashRange && filteredCommands.length > 0) {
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
        applySlashCommand(filteredCommands[slashIndex] || filteredCommands[0]);
        return;
      }
      if (e.key === "Escape") {
        e.preventDefault();
        setSlashRange(null);
        return;
      }
    }

    if (e.key === "Tab") {
      e.preventDefault();
      handleIndent(e.shiftKey);
      return;
    }

    if (e.key === "Enter" && !e.shiftKey && !e.ctrlKey && !e.metaKey) {
      const el = e.currentTarget;
      const start = el.selectionStart ?? 0;
      const end = el.selectionEnd ?? 0;
      if (start !== end) return;

      const lineStart = text.lastIndexOf("\n", start - 1) + 1;
      const lineBeforeCursor = text.slice(lineStart, start);

      const bulletMatch = lineBeforeCursor.match(/^(\s*)([-*•])\s+(.*)$/);
      if (bulletMatch) {
        e.preventDefault();
        const [, indent, marker, content] = bulletMatch;
        if (!content.trim()) {
          replaceSelection(lineStart, start, "");
        } else {
          replaceSelection(start, end, `\n${indent}${marker} `);
        }
        return;
      }

      const numMatch = lineBeforeCursor.match(/^(\s*)(\d+)([.)])\s+(.*)$/);
      if (numMatch) {
        e.preventDefault();
        const [, indent, numStr, sep, content] = numMatch;
        if (!content.trim()) {
          replaceSelection(lineStart, start, "");
        } else {
          replaceSelection(start, end, `\n${indent}${Number(numStr) + 1}${sep} `);
        }
      }
    }
  };

  const handlePaste = (e: ClipboardEvent<HTMLTextAreaElement>) => {
    if (!onPasteImage) return;
    const files = Array.from(e.clipboardData?.files || []);
    const img = files.find((f) => f.type.startsWith("image/"));
    if (img) {
      e.preventDefault();
      onPasteImage(img);
    }
  };

  const quickCommands = QUICK_BAR_IDS.map((id) => SLASH_COMMANDS.find((c) => c.id === id)!);

  return (
    <div
      className={`relative overflow-visible rounded-xl border shadow-2xs focus-within:border-sky-500 focus-within:ring-2 ${
        dark
          ? "border-slate-700 bg-slate-900 focus-within:ring-sky-900/50"
          : "border-slate-200 bg-white focus-within:ring-sky-100"
      }`}
    >
      {/* Barra superior de blocos estruturados */}
      <div
        className={`flex flex-wrap items-center gap-1 rounded-t-xl border-b px-2.5 py-1.5 ${
          dark ? "border-slate-800 bg-slate-900/90" : "border-slate-100 bg-slate-50/80"
        }`}
      >
        {quickCommands.map((cmd) => {
          const Icon = cmd.icon;
          return (
            <button
              key={cmd.id}
              type="button"
              title={`${cmd.label} — ${cmd.desc}`}
              onMouseDown={(e) => {
                e.preventDefault();
                applySlashCommand(cmd);
              }}
              className={`inline-flex items-center gap-1 rounded-md border px-2 py-1 text-[11px] font-medium transition ${
                dark
                  ? "border-slate-700 bg-slate-800 text-slate-200 hover:border-sky-600 hover:bg-sky-950/60 hover:text-sky-200"
                  : "border-slate-200/90 bg-white text-slate-700 hover:border-sky-300 hover:bg-sky-50 hover:text-sky-900"
              }`}
            >
              <Icon className={`h-3 w-3 ${dark ? "text-slate-400" : "text-slate-500"}`} />
              <span>{cmd.short}</span>
            </button>
          );
        })}
      </div>

      {/* Campo contínuo único — seleção livre, Tab/Shift+Tab multi-linha e /comandos */}
      <textarea
        ref={taRef}
        value={text}
        onChange={(e) => {
          const val = e.target.value;
          setText(val);
          updateSlashDetection(val, e.target.selectionStart ?? val.length);
        }}
        onKeyDown={handleKeyDown}
        onPaste={handlePaste}
        onBlur={() => window.setTimeout(() => setSlashRange(null), 150)}
        placeholder={
          'Escreva livremente suas anotações, listas ou comparações...\n• Selecione várias linhas normalmente e use Tab / Shift + Tab para indentar\n• Digite "/" no início de uma linha para inserir Tabela, 2 Colunas, Alerta ou Fluxograma\n• Ctrl + V cola print direto · Ctrl + Enter envia'
        }
        className={`w-full min-h-[240px] resize-y border-0 px-3.5 py-3 text-sm leading-relaxed focus:outline-none ${
          dark ? "bg-slate-900 text-slate-100 placeholder:text-slate-500" : "bg-white text-slate-900 placeholder:text-slate-400"
        }`}
      />

      {/* Menu flutuante de /comandos */}
      {slashRange && filteredCommands.length > 0 && (
        <div
          className={`absolute left-3 z-40 mt-1 max-h-64 w-72 overflow-y-auto rounded-xl border p-1.5 shadow-xl ${
            dark ? "border-slate-700 bg-slate-900" : "border-slate-200 bg-white"
          }`}
        >
          <div className="px-2 py-1 text-[10px] font-bold uppercase tracking-wider text-slate-400">
            Inserir estrutura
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
                  applySlashCommand(cmd);
                }}
                className={`flex w-full items-center gap-2.5 rounded-lg px-2 py-1.5 text-left transition ${
                  selected
                    ? dark
                      ? "bg-sky-950/70 text-sky-100"
                      : "bg-sky-50 text-sky-950"
                    : dark
                    ? "text-slate-200 hover:bg-slate-800"
                    : "text-slate-700 hover:bg-slate-50"
                }`}
              >
                <div
                  className={`flex h-7 w-7 shrink-0 items-center justify-center rounded-md border ${
                    dark ? "border-slate-700 bg-slate-800" : "border-slate-200 bg-white"
                  }`}
                >
                  <Icon className={`h-3.5 w-3.5 ${dark ? "text-sky-400" : "text-sky-700"}`} />
                </div>
                <div className="min-w-0">
                  <div className="truncate text-xs font-semibold">{cmd.label}</div>
                  <div className={`truncate text-[11px] ${dark ? "text-slate-400" : "text-slate-500"}`}>{cmd.desc}</div>
                </div>
              </button>
            );
          })}
        </div>
      )}

      {/* Rodapé com formatação inline e símbolos clínicos */}
      <div
        className={`flex flex-wrap items-center justify-between gap-2 rounded-b-xl border-t px-2.5 py-1.5 ${
          dark ? "border-slate-800 bg-slate-900/80" : "border-slate-100 bg-slate-50/70"
        }`}
      >
        <div className="flex flex-wrap items-center gap-0.5">
          <button
            type="button"
            title="Negrito (Ctrl + B)"
            onMouseDown={(e) => {
              e.preventDefault();
              wrapSelection("**", "**", "termo");
            }}
            className={`rounded p-1 ${dark ? "text-slate-300 hover:bg-slate-800" : "text-slate-600 hover:bg-slate-200/70"}`}
          >
            <Bold className="h-3.5 w-3.5" />
          </button>
          <button
            type="button"
            title="Itálico (Ctrl + I)"
            onMouseDown={(e) => {
              e.preventDefault();
              wrapSelection("*", "*", "ênfase");
            }}
            className={`rounded p-1 ${dark ? "text-slate-300 hover:bg-slate-800" : "text-slate-600 hover:bg-slate-200/70"}`}
          >
            <Italic className="h-3.5 w-3.5" />
          </button>
          <span className={`mx-1 h-3.5 w-px ${dark ? "bg-slate-700" : "bg-slate-200"}`} />
          {CLINICAL_SYMBOLS.map((sym) => (
            <button
              key={sym}
              type="button"
              onMouseDown={(e) => {
                e.preventDefault();
                const el = taRef.current;
                const s = el?.selectionStart ?? text.length;
                const end = el?.selectionEnd ?? text.length;
                const ins = sym === "β" || sym === "α" ? sym : ` ${sym} `;
                replaceSelection(s, end, ins);
              }}
              className={`rounded px-1.5 py-0.5 text-xs font-medium ${
                dark ? "text-slate-300 hover:bg-slate-800 hover:text-white" : "text-slate-600 hover:bg-slate-200/70 hover:text-slate-900"
              }`}
            >
              {sym}
            </button>
          ))}
        </div>
        <span className={`text-[10.5px] ${dark ? "text-slate-500" : "text-slate-400"}`}>
          {lineCount} linha(s) · {trimmed.length} chars · Tab indenta · Ctrl+Enter envia
        </span>
      </div>
    </div>
  );
}
