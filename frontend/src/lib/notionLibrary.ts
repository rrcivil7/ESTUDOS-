import type { NotionPageSummary } from "./types";

export const RECENT_NOTION_PAGES_KEY = "estudos_v2_notion_recent_pages";
export const FORMATTED_NOTION_PAGES_KEY = "estudos_v2_notion_formatted_ids";

export interface LibraryStorageLike {
  getItem(key: string): string | null;
  setItem(key: string, value: string): void;
}

export type NotionSpecialtyId =
  | "Cardiologia"
  | "Gastro"
  | "Reumato"
  | "Endócrino"
  | "Pediatria"
  | "Ortopedia"
  | "Dermatologia"
  | "Pneumo"
  | "Nefro"
  | "Neuro"
  | "GO"
  | "Cirurgia"
  | "Infecto"
  | "Hemato"
  | "Preventiva"
  | "Outros";

export interface SpecialtyVisual {
  id: NotionSpecialtyId;
  label: string;
  accentBar: string;
  dotColor: string;
  iconBg: string;
  iconText: string;
  badgeClass: string;
  chipActive: string;
  fallbackEmoji: string;
}

export interface EnrichedNotionPage extends NotionPageSummary {
  normalizedId: string;
  shortId: string;
  normalizedParentId: string;
  resolvedParentTitle: string;
  specialty: NotionSpecialtyId;
  visual: SpecialtyVisual;
  moduleBadge: string | null;
  isFormatted: boolean;
  isFolder: boolean;
  isDuplicateTitle: boolean;
}

export interface RecentNotionPage extends NotionPageSummary {
  opened_at: string;
}

export interface SpecialtyChip {
  id: "Todas" | NotionSpecialtyId;
  label: string;
  count: number;
  dotColor: string;
  chipActive: string;
}

export interface NotionTreeNode extends EnrichedNotionPage {
  depth: number;
  parentNodeId: string | null;
  directChildren: NotionTreeNode[];
  directChildrenCount: number;
  descendantCount: number;
  ancestorIds: string[];
  ancestorTitles: string[];
  pathLabel: string;
}

export interface NotionFolderChip {
  id: string;
  title: string;
  icon: string;
  count: number;
  depth: number;
  pathLabel: string;
}

export interface NotionBreadcrumbItem {
  id: string | null;
  title: string;
}

export interface NotionTree {
  nodes: NotionTreeNode[];
  byId: Map<string, NotionTreeNode>;
  roots: NotionTreeNode[];
  folderChips: NotionFolderChip[];
}

const SPECIALTY_ORDER: NotionSpecialtyId[] = [
  "Cardiologia",
  "Gastro",
  "Reumato",
  "Endócrino",
  "Pediatria",
  "Ortopedia",
  "Dermatologia",
  "Pneumo",
  "Nefro",
  "Neuro",
  "GO",
  "Cirurgia",
  "Infecto",
  "Hemato",
  "Preventiva",
  "Outros",
];

export const SPECIALTY_VISUALS: Record<NotionSpecialtyId, SpecialtyVisual> = {
  Cardiologia: {
    id: "Cardiologia",
    label: "Cardiologia",
    accentBar: "bg-rose-500",
    dotColor: "bg-rose-500",
    iconBg: "bg-rose-500/12 dark:bg-rose-500/20",
    iconText: "text-rose-700 dark:text-rose-300",
    badgeClass: "border-rose-300/80 bg-rose-50 text-rose-700 dark:border-rose-500/40 dark:bg-rose-500/15 dark:text-rose-300",
    chipActive: "border-rose-600 bg-rose-600 text-white dark:border-rose-500 dark:bg-rose-600 dark:text-white",
    fallbackEmoji: "🫀",
  },
  Gastro: {
    id: "Gastro",
    label: "Gastro",
    accentBar: "bg-amber-500",
    dotColor: "bg-amber-500",
    iconBg: "bg-amber-500/12 dark:bg-amber-500/20",
    iconText: "text-amber-700 dark:text-amber-300",
    badgeClass: "border-amber-300/80 bg-amber-50 text-amber-800 dark:border-amber-500/40 dark:bg-amber-500/15 dark:text-amber-300",
    chipActive: "border-amber-600 bg-amber-600 text-white dark:border-amber-500 dark:bg-amber-600 dark:text-white",
    fallbackEmoji: "🩺",
  },
  Reumato: {
    id: "Reumato",
    label: "Reumato",
    accentBar: "bg-violet-500",
    dotColor: "bg-violet-500",
    iconBg: "bg-violet-500/12 dark:bg-violet-500/20",
    iconText: "text-violet-700 dark:text-violet-300",
    badgeClass: "border-violet-300/80 bg-violet-50 text-violet-700 dark:border-violet-500/40 dark:bg-violet-500/15 dark:text-violet-300",
    chipActive: "border-violet-600 bg-violet-600 text-white dark:border-violet-500 dark:bg-violet-600 dark:text-white",
    fallbackEmoji: "🦴",
  },
  Endócrino: {
    id: "Endócrino",
    label: "Endócrino",
    accentBar: "bg-teal-500",
    dotColor: "bg-teal-500",
    iconBg: "bg-teal-500/12 dark:bg-teal-500/20",
    iconText: "text-teal-700 dark:text-teal-300",
    badgeClass: "border-teal-300/80 bg-teal-50 text-teal-700 dark:border-teal-500/40 dark:bg-teal-500/15 dark:text-teal-300",
    chipActive: "border-teal-600 bg-teal-600 text-white dark:border-teal-500 dark:bg-teal-600 dark:text-white",
    fallbackEmoji: "🦋",
  },
  Pediatria: {
    id: "Pediatria",
    label: "Pediatria",
    accentBar: "bg-emerald-500",
    dotColor: "bg-emerald-500",
    iconBg: "bg-emerald-500/12 dark:bg-emerald-500/20",
    iconText: "text-emerald-700 dark:text-emerald-300",
    badgeClass: "border-emerald-300/80 bg-emerald-50 text-emerald-700 dark:border-emerald-500/40 dark:bg-emerald-500/15 dark:text-emerald-300",
    chipActive: "border-emerald-600 bg-emerald-600 text-white dark:border-emerald-500 dark:bg-emerald-600 dark:text-white",
    fallbackEmoji: "🧸",
  },
  Ortopedia: {
    id: "Ortopedia",
    label: "Ortopedia",
    accentBar: "bg-orange-500",
    dotColor: "bg-orange-500",
    iconBg: "bg-orange-500/12 dark:bg-orange-500/20",
    iconText: "text-orange-700 dark:text-orange-300",
    badgeClass: "border-orange-300/80 bg-orange-50 text-orange-800 dark:border-orange-500/40 dark:bg-orange-500/15 dark:text-orange-300",
    chipActive: "border-orange-600 bg-orange-600 text-white dark:border-orange-500 dark:bg-orange-600 dark:text-white",
    fallbackEmoji: "🩻",
  },
  Dermatologia: {
    id: "Dermatologia",
    label: "Dermatologia",
    accentBar: "bg-pink-500",
    dotColor: "bg-pink-500",
    iconBg: "bg-pink-500/12 dark:bg-pink-500/20",
    iconText: "text-pink-700 dark:text-pink-300",
    badgeClass: "border-pink-300/80 bg-pink-50 text-pink-700 dark:border-pink-500/40 dark:bg-pink-500/15 dark:text-pink-300",
    chipActive: "border-pink-600 bg-pink-600 text-white dark:border-pink-500 dark:bg-pink-600 dark:text-white",
    fallbackEmoji: "🔬",
  },
  Pneumo: {
    id: "Pneumo",
    label: "Pneumo",
    accentBar: "bg-sky-500",
    dotColor: "bg-sky-500",
    iconBg: "bg-sky-500/12 dark:bg-sky-500/20",
    iconText: "text-sky-700 dark:text-sky-300",
    badgeClass: "border-sky-300/80 bg-sky-50 text-sky-700 dark:border-sky-500/40 dark:bg-sky-500/15 dark:text-sky-300",
    chipActive: "border-sky-600 bg-sky-600 text-white dark:border-sky-500 dark:bg-sky-600 dark:text-white",
    fallbackEmoji: "🫁",
  },
  Nefro: {
    id: "Nefro",
    label: "Nefro",
    accentBar: "bg-cyan-500",
    dotColor: "bg-cyan-500",
    iconBg: "bg-cyan-500/12 dark:bg-cyan-500/20",
    iconText: "text-cyan-700 dark:text-cyan-300",
    badgeClass: "border-cyan-300/80 bg-cyan-50 text-cyan-700 dark:border-cyan-500/40 dark:bg-cyan-500/15 dark:text-cyan-300",
    chipActive: "border-cyan-600 bg-cyan-600 text-white dark:border-cyan-500 dark:bg-cyan-600 dark:text-white",
    fallbackEmoji: "💧",
  },
  Neuro: {
    id: "Neuro",
    label: "Neuro",
    accentBar: "bg-indigo-500",
    dotColor: "bg-indigo-500",
    iconBg: "bg-indigo-500/12 dark:bg-indigo-500/20",
    iconText: "text-indigo-700 dark:text-indigo-300",
    badgeClass: "border-indigo-300/80 bg-indigo-50 text-indigo-700 dark:border-indigo-500/40 dark:bg-indigo-500/15 dark:text-indigo-300",
    chipActive: "border-indigo-600 bg-indigo-600 text-white dark:border-indigo-500 dark:bg-indigo-600 dark:text-white",
    fallbackEmoji: "🧠",
  },
  GO: {
    id: "GO",
    label: "GO",
    accentBar: "bg-fuchsia-500",
    dotColor: "bg-fuchsia-500",
    iconBg: "bg-fuchsia-500/12 dark:bg-fuchsia-500/20",
    iconText: "text-fuchsia-700 dark:text-fuchsia-300",
    badgeClass: "border-fuchsia-300/80 bg-fuchsia-50 text-fuchsia-700 dark:border-fuchsia-500/40 dark:bg-fuchsia-500/15 dark:text-fuchsia-300",
    chipActive: "border-fuchsia-600 bg-fuchsia-600 text-white dark:border-fuchsia-500 dark:bg-fuchsia-600 dark:text-white",
    fallbackEmoji: "🤰",
  },
  Cirurgia: {
    id: "Cirurgia",
    label: "Cirurgia",
    accentBar: "bg-red-500",
    dotColor: "bg-red-500",
    iconBg: "bg-red-500/12 dark:bg-red-500/20",
    iconText: "text-red-700 dark:text-red-300",
    badgeClass: "border-red-300/80 bg-red-50 text-red-700 dark:border-red-500/40 dark:bg-red-500/15 dark:text-red-300",
    chipActive: "border-red-600 bg-red-600 text-white dark:border-red-500 dark:bg-red-600 dark:text-white",
    fallbackEmoji: "🔪",
  },
  Infecto: {
    id: "Infecto",
    label: "Infecto",
    accentBar: "bg-lime-500",
    dotColor: "bg-lime-500",
    iconBg: "bg-lime-500/12 dark:bg-lime-500/20",
    iconText: "text-lime-700 dark:text-lime-300",
    badgeClass: "border-lime-300/80 bg-lime-50 text-lime-800 dark:border-lime-500/40 dark:bg-lime-500/15 dark:text-lime-300",
    chipActive: "border-lime-600 bg-lime-600 text-white dark:border-lime-500 dark:bg-lime-600 dark:text-white",
    fallbackEmoji: "🦠",
  },
  Hemato: {
    id: "Hemato",
    label: "Hemato",
    accentBar: "bg-purple-500",
    dotColor: "bg-purple-500",
    iconBg: "bg-purple-500/12 dark:bg-purple-500/20",
    iconText: "text-purple-700 dark:text-purple-300",
    badgeClass: "border-purple-300/80 bg-purple-50 text-purple-700 dark:border-purple-500/40 dark:bg-purple-500/15 dark:text-purple-300",
    chipActive: "border-purple-600 bg-purple-600 text-white dark:border-purple-500 dark:bg-purple-600 dark:text-white",
    fallbackEmoji: "🩸",
  },
  Preventiva: {
    id: "Preventiva",
    label: "Preventiva",
    accentBar: "bg-blue-500",
    dotColor: "bg-blue-500",
    iconBg: "bg-blue-500/12 dark:bg-blue-500/20",
    iconText: "text-blue-700 dark:text-blue-300",
    badgeClass: "border-blue-300/80 bg-blue-50 text-blue-700 dark:border-blue-500/40 dark:bg-blue-500/15 dark:text-blue-300",
    chipActive: "border-blue-600 bg-blue-600 text-white dark:border-blue-500 dark:bg-blue-600 dark:text-white",
    fallbackEmoji: "📊",
  },
  Outros: {
    id: "Outros",
    label: "Outros",
    accentBar: "bg-slate-400 dark:bg-slate-500",
    dotColor: "bg-slate-400",
    iconBg: "bg-slate-500/10 dark:bg-slate-500/20",
    iconText: "text-slate-600 dark:text-slate-300",
    badgeClass: "border-slate-300/80 bg-slate-100 text-slate-700 dark:border-slate-600/50 dark:bg-slate-700/40 dark:text-slate-300",
    chipActive: "border-slate-800 bg-slate-900 text-white dark:border-sky-500 dark:bg-sky-600 dark:text-white",
    fallbackEmoji: "📄",
  },
};

export function normalizeSearchText(raw: string): string {
  return String(raw || "")
    .normalize("NFD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .trim();
}

export function normalizeNotionId(raw: string): string {
  const hex = String(raw || "").replace(/[^0-9a-fA-F]/g, "").toLowerCase();
  if (hex.length >= 32) {
    return hex.slice(-32);
  }
  return String(raw || "").trim().toLowerCase();
}

export function shortNotionId(raw: string): string {
  const norm = normalizeNotionId(raw);
  if (/^[0-9a-f]{32}$/.test(norm)) {
    return norm.slice(0, 6);
  }
  return norm.slice(0, 6);
}

const MODULE_PREFIX_RULES: Array<{ re: RegExp; specialty: NotionSpecialtyId }> = [
  { re: /^(?:\[)?(CAR|CARDIO)\b/i, specialty: "Cardiologia" },
  { re: /^(?:\[)?(GAS|GASTRO|HEP)\b/i, specialty: "Gastro" },
  { re: /^(?:\[)?(REU|REUMATO)\b/i, specialty: "Reumato" },
  { re: /^(?:\[)?(END|ENDO|ENDOCRINO)\b/i, specialty: "Endócrino" },
  { re: /^(?:\[)?(PED|NEO)\b/i, specialty: "Pediatria" },
  { re: /^(?:\[)?(ORT|ORTO)\b/i, specialty: "Ortopedia" },
  { re: /^(?:\[)?(DER|DERM|DERMATO)\b/i, specialty: "Dermatologia" },
  { re: /^(?:\[)?(PNE|PNEUMO)\b/i, specialty: "Pneumo" },
  { re: /^(?:\[)?(NEF|NEFRO)\b/i, specialty: "Nefro" },
  { re: /^(?:\[)?(NEU|NEURO)\b/i, specialty: "Neuro" },
  { re: /^(?:\[)?(GO|GIN|OBS)\b/i, specialty: "GO" },
  { re: /^(?:\[)?(CIR)\b/i, specialty: "Cirurgia" },
  { re: /^(?:\[)?(INF|INFECTO)\b/i, specialty: "Infecto" },
  { re: /^(?:\[)?(HEM|HEMATO)\b/i, specialty: "Hemato" },
  { re: /^(?:\[)?(PRE|PREV|MFC|SUS)\b/i, specialty: "Preventiva" },
];

const SPECIALTY_KEYWORD_RULES: Array<{ specialty: NotionSpecialtyId; patterns: RegExp[] }> = [
  {
    specialty: "Cardiologia",
    patterns: [
      /\bcardiolog/i,
      /\bcar\s*\d+\b/i,
      /\bcoronarian/i,
      /\bsindrome coronariana/i,
      /\barritmia/i,
      /\bfibrilacao atrial/i,
      /\binsuficiencia cardiaca/i,
      /\bhipertensao arterial/i,
      /\biam\b/i,
      /\bsca\b/i,
      /\becg\b/i,
      /\bendocardite/i,
      /\bvalvopatia/i,
      /\bmiocard/i,
      /\bpericard/i,
    ],
  },
  {
    specialty: "Gastro",
    patterns: [
      /\bgastro/i,
      /\bhepatolog/i,
      /\bgas\s*\d+\b/i,
      /\bhep\s*\d+\b/i,
      /\besofag/i,
      /\bdrge\b/i,
      /\bulcera peptica/i,
      /\bcirrose/i,
      /\bhepatite/i,
      /\bpancreatite/i,
      /\bcolecist/i,
      /\bhemorragia digestiva/i,
      /\bdoenca inflamatoria intestinal/i,
      /\bcrohn\b/i,
      /\bretocolite/i,
    ],
  },
  {
    specialty: "Reumato",
    patterns: [
      /\breumato/i,
      /\breu\s*\d+\b/i,
      /\bartrite/i,
      /\blupus\b/i,
      /\bvasculite/i,
      /\bespondil/i,
      /\bgota\b/i,
      /\besclerodermia/i,
      /\bsjogren/i,
      /\bfibromialgia/i,
      /\bmiopatia/i,
    ],
  },
  {
    specialty: "Endócrino",
    patterns: [
      /\bendocrino/i,
      /\bend\s*\d+\b/i,
      /\bdiabetes\b/i,
      /\bcetoacidose/i,
      /\btireoid/i,
      /\bcushing\b/i,
      /\badrenal\b/i,
      /\baddison\b/i,
      /\bfeocromocitoma/i,
      /\bhipofise/i,
      /\bosteoporose/i,
      /\bdislipidemia/i,
    ],
  },
  {
    specialty: "Pediatria",
    patterns: [
      /\bpediatria/i,
      /\bneonatolog/i,
      /\bped\s*\d+\b/i,
      /\bpuericultura/i,
      /\baleitamento/i,
      /\bbronquiolite/i,
      /\bcoqueluche/i,
      /\bexantema/i,
      /\bimunizacao/i,
      /\bcalendario vacinal/i,
      /\bictericia neonatal/i,
    ],
  },
  {
    specialty: "Ortopedia",
    patterns: [
      /\bortoped/i,
      /\bort\s*\d+\b/i,
      /\bfratura/i,
      /\bluxacao/i,
      /\bescoliose/i,
      /\bepifisiolise/i,
      /\bperthes\b/i,
      /\bdisplasia do quadril/i,
      /\bosteomielite/i,
    ],
  },
  {
    specialty: "Dermatologia",
    patterns: [
      /\bdermato/i,
      /\bder\s*\d+\b/i,
      /\bdermatite/i,
      /\bpsoriase/i,
      /\bmelanoma/i,
      /\bhanseniase/i,
      /\bpenfigo/i,
      /\burticaria/i,
      /\bescabiose/i,
      /\bmicoses?\b/i,
    ],
  },
  {
    specialty: "Pneumo",
    patterns: [/\bpneumo/i, /\bpne\s*\d+\b/i, /\basma\b/i, /\bdpoc\b/i, /\bpneumonia/i, /\bderrame pleural/i, /\btuberculose/i, /\btep\b/i],
  },
  {
    specialty: "Nefro",
    patterns: [/\bnefro/i, /\bnef\s*\d+\b/i, /\bglomerul/i, /\bsindrome nefrotica/i, /\bsindrome nefritica/i, /\bdoenca renal/i, /\bdisturbio hidroeletrolitico/i],
  },
  {
    specialty: "Neuro",
    patterns: [/\bneuro/i, /\bneu\s*\d+\b/i, /\bavc\b/i, /\bave\b/i, /\bepilepsia/i, /\bcefaleia/i, /\bmeningite/i, /\bguillain/i, /\bhemorragia subaracnoidea/i],
  },
  {
    specialty: "GO",
    patterns: [/\bginecolog/i, /\bobstetric/i, /\bgo\s*\d+\b/i, /\bpre-natal/i, /\bpre-eclampsia/i, /\beclampsia/i, /\bendometriose/i, /\bmioma/i, /\bpuerper/i],
  },
  {
    specialty: "Cirurgia",
    patterns: [/\bcirurgia/i, /\bcir\s*\d+\b/i, /\babdome agudo/i, /\bapendicite/i, /\batls\b/i, /\bhernia/i, /\btrauma/i, /\bqueimadura/i],
  },
  {
    specialty: "Infecto",
    patterns: [/\binfecto/i, /\binf\s*\d+\b/i, /\bdengue/i, /\bhiv\b/i, /\bsepse\b/i, /\bsifilis/i, /\bmalaria/i, /\barbovirose/i],
  },
  {
    specialty: "Hemato",
    patterns: [/\bhemato/i, /\bhem\s*\d+\b/i, /\banemia/i, /\bleucemia/i, /\blinfoma/i, /\bmieloma/i, /\bcoagulopatia/i, /\bplaquetopenia/i],
  },
  {
    specialty: "Preventiva",
    patterns: [/\bpreventiva/i, /\bmfc\b/i, /\bpre\s*\d+\b/i, /\bepidemiologia/i, /\bbioestatistica/i, /\bsus\b/i, /\bvigilancia/i],
  },
];

function matchSpecialtyInText(raw: string): NotionSpecialtyId | null {
  const norm = normalizeSearchText(raw);
  if (!norm) return null;

  for (const rule of MODULE_PREFIX_RULES) {
    if (rule.re.test(norm)) return rule.specialty;
  }
  for (const rule of SPECIALTY_KEYWORD_RULES) {
    if (rule.patterns.some((p) => p.test(norm))) return rule.specialty;
  }
  return null;
}

export function detectNotionSpecialty(title: string, parentTitle = ""): NotionSpecialtyId {
  // 1) Prefixo explícito no título (ex: "CAR 3 - SCA")
  const normTitle = normalizeSearchText(title);
  for (const rule of MODULE_PREFIX_RULES) {
    if (rule.re.test(normTitle)) return rule.specialty;
  }
  // 2) Página-pai explícita (ex: parent "PEDIATRIA" ou "CARDIOLOGIA")
  const fromParent = matchSpecialtyInText(parentTitle);
  if (fromParent) return fromParent;
  // 3) Palavras-chave no título
  const fromTitle = matchSpecialtyInText(title);
  if (fromTitle) return fromTitle;
  return "Outros";
}

const MODULE_BADGE_RE =
  /\b(CAR|CARDIO|GAS|HEP|REU|END|PED|NEO|ORT|DER|PNE|NEF|NEU|GIN|OBS|GO|CIR|INF|HEM|PRE|MFC)\s*[-–:]?\s*(\d{1,2})\b/i;

export function extractModuleBadge(title: string): string | null {
  const clean = normalizeSearchText(title).toUpperCase();
  const match = clean.match(MODULE_BADGE_RE);
  if (match) {
    return `${match[1]} ${match[2]}`;
  }
  for (const rule of MODULE_PREFIX_RULES) {
    const m = clean.match(rule.re);
    if (m && m[1]) {
      return m[1].toUpperCase();
    }
  }
  return null;
}

export function isFormattedNotionPage(page: NotionPageSummary, formattedIds: Set<string>): boolean {
  const nid = normalizeNotionId(page.id);
  if (nid && formattedIds.has(nid)) return true;
  const titleNorm = normalizeSearchText(page.title);
  if (
    /\bformatad[ao]\b/.test(titleNorm) ||
    /\botimizad[ao]\b/.test(titleNorm) ||
    /\bpadrao car 3\b/.test(titleNorm) ||
    /\brevisad[ao]\b/.test(titleNorm) ||
    (page.title || "").includes("✅")
  ) {
    return true;
  }
  return false;
}

const KNOWN_FOLDER_TITLES = new Set([
  "medgrupo",
  "medcurso",
  "med",
  "residencia",
  "residencia medica",
  "resumos",
  "notion",
  "estudos",
  "banco de resumos",
  "clinica medica",
  "cirurgia",
  "cirurgia geral",
  "ginecologia",
  "obstetricia",
  "ginecologia e obstetricia",
  "go",
  "pediatria",
  "neonatologia",
  "preventiva",
  "medicina preventiva",
  "cardiologia",
  "cardio",
  "gastroenterologia",
  "gastro",
  "hepatologia",
  "reumatologia",
  "reumato",
  "endocrinologia",
  "endocrino",
  "ortopedia",
  "dermatologia",
  "dermato",
  "pneumologia",
  "pneumo",
  "nefrologia",
  "nefro",
  "neurologia",
  "neuro",
  "infectologia",
  "infecto",
  "hematologia",
  "hemato",
  "psiquiatria",
  "oftalmologia",
  "otorrinolaringologia",
  "urologia",
  "sem titulo",
]);

function looksLikeSpecificSummary(title: string): boolean {
  const clean = String(title || "").trim();
  if (!clean) return false;
  if (MODULE_BADGE_RE.test(normalizeSearchText(clean))) return true;
  if (/[:\-–•|]/.test(clean) && clean.length > 8) return true;
  return false;
}

export function isFolderNotionPage(page: NotionPageSummary, parentIdSet: Set<string>): boolean {
  const titleNorm = normalizeSearchText(page.title);
  if (!titleNorm || KNOWN_FOLDER_TITLES.has(titleNorm)) {
    return true;
  }
  const nid = normalizeNotionId(page.id);
  if (nid && parentIdSet.has(nid) && !looksLikeSpecificSummary(page.title)) {
    return true;
  }
  const icon = String(page.icon || "").trim();
  if ((icon === "📁" || icon === "📂" || icon === "🗂️") && !looksLikeSpecificSummary(page.title)) {
    return true;
  }
  return false;
}

export function enrichNotionPages(
  pages: NotionPageSummary[],
  formattedIds: Set<string> = new Set()
): EnrichedNotionPage[] {
  const titleById = new Map<string, string>();
  const parentIdSet = new Set<string>();
  const titleCounts = new Map<string, number>();

  for (const p of pages) {
    const nid = normalizeNotionId(p.id);
    if (nid && p.title) titleById.set(nid, p.title);
    const pid = normalizeNotionId(p.parent_id || "");
    if (pid) parentIdSet.add(pid);
    const tkey = normalizeSearchText(p.title);
    if (tkey) titleCounts.set(tkey, (titleCounts.get(tkey) || 0) + 1);
  }

  return pages.map((p) => {
    const normalizedId = normalizeNotionId(p.id);
    const normalizedParentId = normalizeNotionId(p.parent_id || "");
    const resolvedParentTitle =
      String(p.parent_title || "").trim() ||
      (normalizedParentId ? titleById.get(normalizedParentId) || "" : "");
    const specialty = detectNotionSpecialty(p.title, resolvedParentTitle);
    const visual = SPECIALTY_VISUALS[specialty];
    const moduleBadge = extractModuleBadge(p.title);
    const isFormatted = isFormattedNotionPage(p, formattedIds);
    const isFolder = isFolderNotionPage(p, parentIdSet);
    const tkey = normalizeSearchText(p.title);
    const isDuplicateTitle = (titleCounts.get(tkey) || 0) > 1;

    return {
      ...p,
      normalizedId,
      shortId: shortNotionId(p.id),
      normalizedParentId,
      resolvedParentTitle,
      specialty,
      visual,
      moduleBadge,
      isFormatted,
      isFolder,
      isDuplicateTitle,
    };
  });
}

export function buildSpecialtyChips(
  pages: EnrichedNotionPage[],
  showFolders: boolean
): SpecialtyChip[] {
  const visiblePool = showFolders ? pages : pages.filter((p) => !p.isFolder);
  const counts = new Map<NotionSpecialtyId, number>();
  for (const p of visiblePool) {
    counts.set(p.specialty, (counts.get(p.specialty) || 0) + 1);
  }

  const chips: SpecialtyChip[] = [
    {
      id: "Todas",
      label: "Todas",
      count: visiblePool.length,
      dotColor: "bg-sky-500",
      chipActive: "border-slate-900 bg-slate-900 text-white dark:border-sky-500 dark:bg-sky-600 dark:text-white",
    },
  ];

  for (const spec of SPECIALTY_ORDER) {
    const count = counts.get(spec) || 0;
    if (count > 0) {
      const vis = SPECIALTY_VISUALS[spec];
      chips.push({
        id: spec,
        label: vis.label,
        count,
        dotColor: vis.dotColor,
        chipActive: vis.chipActive,
      });
    }
  }

  return chips;
}

export function filterAndSortNotionPages(
  pages: EnrichedNotionPage[],
  opts: {
    query?: string;
    specialty?: "Todas" | NotionSpecialtyId;
    showFolders?: boolean;
    sortBy?: "recent" | "title";
  } = {}
): EnrichedNotionPage[] {
  const qNorm = normalizeSearchText(opts.query || "");
  const spec = opts.specialty || "Todas";
  const showFolders = opts.showFolders ?? false;
  const sortBy = opts.sortBy || "recent";

  const filtered = pages.filter((p) => {
    if (!showFolders && p.isFolder) return false;
    if (spec !== "Todas" && p.specialty !== spec) return false;
    if (qNorm) {
      const hay = normalizeSearchText(
        `${p.title} ${p.moduleBadge || ""} ${p.specialty} ${p.resolvedParentTitle} ${p.shortId}`
      );
      const tokens = qNorm.split(/\s+/).filter(Boolean);
      if (!tokens.every((t) => hay.includes(t))) return false;
    }
    return true;
  });

  return [...filtered].sort((a, b) => {
    if (sortBy === "title") {
      return a.title.localeCompare(b.title, "pt-BR", { sensitivity: "base" });
    }
    const ta = Date.parse(a.last_edited_time || "") || 0;
    const tb = Date.parse(b.last_edited_time || "") || 0;
    if (tb !== ta) return tb - ta;
    return a.title.localeCompare(b.title, "pt-BR", { sensitivity: "base" });
  });
}

function sortTreeNodes(list: NotionTreeNode[], sortBy: "recent" | "title"): NotionTreeNode[] {
  return [...list].sort((a, b) => {
    if (a.isFolder !== b.isFolder) {
      return a.isFolder ? -1 : 1;
    }
    if (sortBy === "title") {
      return a.title.localeCompare(b.title, "pt-BR", { sensitivity: "base" });
    }
    const ta = Date.parse(a.last_edited_time || "") || 0;
    const tb = Date.parse(b.last_edited_time || "") || 0;
    if (tb !== ta) return tb - ta;
    return a.title.localeCompare(b.title, "pt-BR", { sensitivity: "base" });
  });
}

function isFolderTreeNode(node: NotionTreeNode): boolean {
  const titleNorm = normalizeSearchText(node.title);
  if (!titleNorm || KNOWN_FOLDER_TITLES.has(titleNorm)) {
    return true;
  }
  const looksSummary = looksLikeSpecificSummary(node.title);
  const icon = String(node.icon || "").trim();
  if ((icon === "📁" || icon === "📂" || icon === "🗂️") && !looksSummary) {
    return true;
  }
  if (node.directChildren.length === 0) {
    return false;
  }
  if (looksSummary) {
    return false;
  }
  if (node.depth <= 1) {
    return true;
  }
  return node.directChildren.some(
    (c) =>
      KNOWN_FOLDER_TITLES.has(normalizeSearchText(c.title)) ||
      (c.directChildren.length > 0 && !looksLikeSpecificSummary(c.title))
  );
}

export function buildNotionTree(
  pages: NotionPageSummary[],
  formattedIds: Set<string> = new Set()
): NotionTree {
  // Deduplica por normalizedId preservando a ordem mais recente
  const deduped: NotionPageSummary[] = [];
  const seenIds = new Set<string>();
  for (const p of pages) {
    const nid = normalizeNotionId(p.id);
    if (!nid || seenIds.has(nid)) continue;
    seenIds.add(nid);
    deduped.push(p);
  }

  const enriched = enrichNotionPages(deduped, formattedIds);
  const byId = new Map<string, NotionTreeNode>();
  const nodes: NotionTreeNode[] = enriched.map((e) => {
    const node: NotionTreeNode = {
      ...e,
      depth: 0,
      parentNodeId: null,
      directChildren: [],
      directChildrenCount: 0,
      descendantCount: 0,
      ancestorIds: [],
      ancestorTitles: [],
      pathLabel: e.resolvedParentTitle || "",
    };
    byId.set(node.normalizedId, node);
    return node;
  });

  const roots: NotionTreeNode[] = [];
  for (const node of nodes) {
    const pid = node.normalizedParentId;
    if (pid && pid !== node.normalizedId && byId.has(pid)) {
      node.parentNodeId = pid;
      byId.get(pid)!.directChildren.push(node);
    } else {
      node.parentNodeId = null;
      roots.push(node);
    }
  }

  // Calcula profundidade e caminho de ancestrais com proteção contra ciclos
  for (const node of nodes) {
    const ancestorIds: string[] = [];
    const ancestorTitles: string[] = [];
    const visited = new Set<string>([node.normalizedId]);
    let curParentId = node.parentNodeId;
    while (curParentId && !visited.has(curParentId)) {
      visited.add(curParentId);
      const pNode = byId.get(curParentId);
      if (!pNode) break;
      ancestorIds.unshift(pNode.normalizedId);
      ancestorTitles.unshift(pNode.title);
      curParentId = pNode.parentNodeId;
    }
    node.ancestorIds = ancestorIds;
    node.ancestorTitles = ancestorTitles;
    node.depth = ancestorIds.length;
    if (ancestorTitles.length > 0) {
      node.pathLabel = ancestorTitles.join(" › ");
    } else if (node.resolvedParentTitle) {
      node.pathLabel = node.resolvedParentTitle;
    } else {
      node.pathLabel = "";
    }
  }

  // Calcula contagem de descendentes de baixo para cima (com proteção de ciclo)
  const computeDescendants = (node: NotionTreeNode, stack: Set<string>): number => {
    let total = 0;
    for (const child of node.directChildren) {
      if (stack.has(child.normalizedId)) continue;
      stack.add(child.normalizedId);
      total += 1 + computeDescendants(child, stack);
      stack.delete(child.normalizedId);
    }
    node.directChildrenCount = node.directChildren.length;
    node.descendantCount = total;
    return total;
  };
  for (const root of roots) {
    computeDescendants(root, new Set([root.normalizedId]));
  }
  for (const node of nodes) {
    if (node.directChildrenCount !== node.directChildren.length) {
      node.directChildrenCount = node.directChildren.length;
    }
  }

  // Classifica pastas reais vs resumos com sub-resumos
  for (const node of nodes) {
    node.isFolder = isFolderTreeNode(node);
  }

  // Chips do topo: derivados diretamente dos nós que possuem filhos e atuam como pastas reais
  const folderChips: NotionFolderChip[] = nodes
    .filter((n) => n.isFolder && n.directChildrenCount > 0)
    .map((n) => ({
      id: n.normalizedId,
      title: n.title,
      icon: String(n.icon || "").trim(),
      count: n.directChildrenCount,
      depth: n.depth,
      pathLabel: n.pathLabel,
    }))
    .sort((a, b) => {
      if (a.depth !== b.depth) return a.depth - b.depth;
      return a.title.localeCompare(b.title, "pt-BR", { sensitivity: "base" });
    });

  return { nodes, byId, roots, folderChips };
}

export function getNotionBreadcrumb(
  tree: NotionTree,
  currentFolderId: string | null | undefined
): NotionBreadcrumbItem[] {
  const base: NotionBreadcrumbItem[] = [{ id: null, title: "Todas as Áreas" }];
  if (!currentFolderId) return base;
  const norm = normalizeNotionId(currentFolderId);
  const target = tree.byId.get(norm);
  if (!target) return base;
  for (let i = 0; i < target.ancestorIds.length; i++) {
    base.push({
      id: target.ancestorIds[i],
      title: target.ancestorTitles[i] || "Pasta",
    });
  }
  base.push({ id: target.normalizedId, title: target.title });
  return base;
}

export function getVisibleNotionNodes(
  tree: NotionTree,
  opts: {
    currentFolderId?: string | null;
    query?: string;
    sortBy?: "recent" | "title";
  } = {}
): NotionTreeNode[] {
  const qNorm = normalizeSearchText(opts.query || "");
  const sortBy = opts.sortBy || "recent";

  if (qNorm) {
    const tokens = qNorm.split(/\s+/).filter(Boolean);
    const matches = tree.nodes.filter((n) => {
      const hay = normalizeSearchText(
        `${n.title} ${n.moduleBadge || ""} ${n.pathLabel} ${n.resolvedParentTitle} ${n.shortId}`
      );
      return tokens.every((t) => hay.includes(t));
    });
    return sortTreeNodes(matches, sortBy);
  }

  const normFolder = opts.currentFolderId ? normalizeNotionId(opts.currentFolderId) : "";
  if (normFolder && tree.byId.has(normFolder)) {
    return sortTreeNodes(tree.byId.get(normFolder)!.directChildren, sortBy);
  }

  return sortTreeNodes(tree.roots, sortBy);
}

function getSafeStorage(storage?: LibraryStorageLike | null): LibraryStorageLike | null {
  if (storage !== undefined) return storage;
  try {
    if (typeof globalThis !== "undefined" && "localStorage" in globalThis && globalThis.localStorage) {
      return globalThis.localStorage;
    }
  } catch {
    // storage indisponivel
  }
  return null;
}

export function loadRecentNotionPages(storage?: LibraryStorageLike | null): RecentNotionPage[] {
  const st = getSafeStorage(storage);
  if (!st) return [];
  try {
    const raw = st.getItem(RECENT_NOTION_PAGES_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return [];
    return parsed
      .filter((x) => x && typeof x.id === "string" && typeof x.title === "string")
      .slice(0, 4);
  } catch {
    return [];
  }
}

export function recordRecentNotionPage(
  page: NotionPageSummary,
  storage?: LibraryStorageLike | null,
  maxItems = 4,
  nowIso = new Date().toISOString()
): RecentNotionPage[] {
  const st = getSafeStorage(storage);
  const current = loadRecentNotionPages(st);
  const normId = normalizeNotionId(page.id);
  const nextItem: RecentNotionPage = {
    id: page.id,
    title: page.title || "Sem título",
    url: page.url || "",
    last_edited_time: page.last_edited_time || nowIso,
    icon: page.icon || "",
    parent_id: page.parent_id || "",
    parent_type: page.parent_type || "",
    parent_title: page.parent_title || "",
    opened_at: nowIso,
  };
  const deduped = current.filter((item) => normalizeNotionId(item.id) !== normId);
  const updated = [nextItem, ...deduped].slice(0, Math.max(1, maxItems));
  if (st) {
    try {
      st.setItem(RECENT_NOTION_PAGES_KEY, JSON.stringify(updated));
    } catch {
      // ignora quota
    }
  }
  return updated;
}

export function loadFormattedNotionIds(storage?: LibraryStorageLike | null): Set<string> {
  const st = getSafeStorage(storage);
  if (!st) return new Set();
  try {
    const raw = st.getItem(FORMATTED_NOTION_PAGES_KEY);
    if (!raw) return new Set();
    const parsed = JSON.parse(raw);
    if (!Array.isArray(parsed)) return new Set();
    return new Set(parsed.map((id) => normalizeNotionId(String(id))).filter(Boolean));
  } catch {
    return new Set();
  }
}

export function markNotionPageFormatted(
  pageId: string,
  storage?: LibraryStorageLike | null
): Set<string> {
  const st = getSafeStorage(storage);
  const set = loadFormattedNotionIds(st);
  const norm = normalizeNotionId(pageId);
  if (norm) {
    set.add(norm);
    if (st) {
      try {
        st.setItem(FORMATTED_NOTION_PAGES_KEY, JSON.stringify(Array.from(set).slice(-200)));
      } catch {
        // ignora quota
      }
    }
  }
  return set;
}

export function formatNotionEditedTime(isoString: string, now: Date = new Date()): string {
  const ts = Date.parse(isoString || "");
  if (!ts || Number.isNaN(ts)) return "Sem data";
  const d = new Date(ts);
  const pad = (n: number) => String(n).padStart(2, "0");
  const hhmm = `${pad(d.getHours())}:${pad(d.getMinutes())}`;

  const sameDay = (a: Date, b: Date) =>
    a.getFullYear() === b.getFullYear() && a.getMonth() === b.getMonth() && a.getDate() === b.getDate();

  if (sameDay(d, now)) {
    return `Hoje · ${hhmm}`;
  }
  const yesterday = new Date(now);
  yesterday.setDate(now.getDate() - 1);
  if (sameDay(d, yesterday)) {
    return `Ontem · ${hhmm}`;
  }
  return `${pad(d.getDate())}/${pad(d.getMonth() + 1)}/${d.getFullYear()} · ${hhmm}`;
}
