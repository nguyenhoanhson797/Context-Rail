/* Per-node presentation: preset icons and semantic color accents come from
   surface.yaml through the snapshot, never from pack logic or store HTML. */
import type { ComponentType, SVGProps } from 'react';
import { cn } from '../ui';
import {
  AlertCircle,
  Ban,
  BookOpen,
  Check,
  Circle,
  CircleCheck,
  CircleDashed,
  CircleDot,
  CircleHelp,
  CircleX,
  ClipboardCheck,
  File,
  Files,
  FileText,
  Flag,
  Folders,
  GitBranch,
  GitMerge,
  History,
  House,
  Layers,
  ListChecks,
  Lock,
  MapIcon,
  Monitor,
  Route,
  Search,
  Settings,
  ShieldAlert,
  ShieldCheck,
  SquareKanban,
  Target,
  Terminal,
  TriangleAlert,
  Users,
} from '../icons';

type GlyphIcon = ComponentType<SVGProps<SVGSVGElement> & { size?: number; strokeWidth?: number }>;

const ICONS: Record<string, GlyphIcon> = {
  'alert-circle': AlertCircle,
  ban: Ban,
  'book-open': BookOpen,
  check: Check,
  circle: Circle,
  'circle-check': CircleCheck,
  'circle-dashed': CircleDashed,
  'circle-dot': CircleDot,
  'circle-help': CircleHelp,
  'circle-x': CircleX,
  'clipboard-check': ClipboardCheck,
  file: File,
  files: Files,
  'file-text': FileText,
  flag: Flag,
  folders: Folders,
  'git-branch': GitBranch,
  'git-merge': GitMerge,
  history: History,
  house: House,
  layers: Layers,
  'list-checks': ListChecks,
  lock: Lock,
  map: MapIcon,
  monitor: Monitor,
  route: Route,
  search: Search,
  settings: Settings,
  'shield-alert': ShieldAlert,
  'shield-check': ShieldCheck,
  'square-kanban': SquareKanban,
  target: Target,
  terminal: Terminal,
  'triangle-alert': TriangleAlert,
  users: Users,
};

const COLORS = new Set([
  'gray',
  'blue',
  'green',
  'amber',
  'red',
  'violet',
  'teal',
  'rose',
  'orange',
  'accent',
]);

export function nodeColorClass(color: string | undefined): string {
  return color && COLORS.has(color) ? `node-color-${color}` : '';
}

export function NodeGlyph({
  icon,
  color,
  size = 14,
}: {
  icon: string | undefined;
  color: string | undefined;
  size?: number;
}) {
  const Icon = icon ? ICONS[icon] : undefined;
  if (!Icon) return null;
  return (
    <span className={cn('node-glyph', nodeColorClass(color))} aria-hidden="true">
      <Icon size={size} />
    </span>
  );
}
