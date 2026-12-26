/* The project map renders the engine's `map` read: the same resolver behind
   `rail read map`, so the screen and an agent see one tree. Placement, markers
   (focus, path, next, blocked) and the completion rollup all come from that
   read; the page only folds, filters and selects. The container hierarchy and
   the progress rule stay the pack's, through the compiled model. The canvas
   and the outline are two drawings of the same read. */
import { Suspense, lazy, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ChevronDown, Filter, History, ListChecks, MapIcon, RotateCcw, Search, Target, TriangleAlert, X } from '../icons';
import { object, rows, text, type Data, type PageProps } from '../contracts';
import { cn } from '../ui';
import { CATEGORY_LABEL, CATEGORY_ORDER, categoryOf } from '../capabilities';
import {
  canvasOf,
  colorsOf,
  hierarchyLevels,
  iconsOf,
  labelOf,
  parseGateRequirements,
  parseReferences,
  parseStaleness,
  progressOf,
  requirementText,
  titleCase,
  unitLabel,
  type GateRequirement,
  type ReferenceState,
  type Staleness,
} from './operating';
import { LoopApproval } from './loop-approval';
import { isWaiting, parseLanes, stepName, type LoopLane } from './loop-model';
import { NodeGlyph, nodeColorClass } from './node-glyph';

export { isWaiting, stepName, stepText } from './loop-model';

const MapCanvas = lazy(() => import('./map-canvas'));

export interface MapNode {
  slug: string;
  title: string;
  preset: string;
  label: string;
  status: string;
  category: string;
  parent: string | null;
  also: string[];
  depth: number;
  below: number;
  rollup: { complete: number; total: number } | null;
  markers: string[];
  attachments: number;
  loops: string[];
  loopsDone: string[];
  references: ReferenceState[];
  staleness: Staleness;
  gateRequirements: GateRequirement[];
  updated: string;
  etag: string;
}

export interface ReferenceEdge {
  src: string;
  dst: string;
  via: string;
  readable: boolean;
}

export type { LoopLane, LoopStep, LoopTask } from './loop-model';

interface MapRead {
  nodes: MapNode[];
  roots: string[];
  where: Data;
  needs: Map<string, string[]>;
  loops: Map<string, LoopLane>;
  doneLoops: Map<string, LoopLane>;
  referenceEdges: ReferenceEdge[];
}

export const MARKER_LABEL: Record<string, string> = {
  focus: 'Focus',
  path: 'Path',
  next: 'Next',
  blocked: 'Blocked',
  changed: 'Changed',
};

const VISIT_KEY = 'rail.map.visit.';
const VIEW_KEY = 'rail.map.view';
const MARKER_ORDER = ['focus', 'next', 'blocked', 'changed'];

type View = 'canvas' | 'outline';

interface Proposal {
  src: string;
  dst: string;
}

function parseMap(value: unknown): MapRead {
  const data = object(value);
  const nodes = rows(data.nodes).map((row): MapNode => {
    const rollup = object(row.rollup);
    return {
      slug: text(row.slug),
      title: text(row.title, text(row.slug)),
      preset: text(row.preset),
      label: text(row.label, titleCase(text(row.preset))),
      status: text(row.status),
      category: text(row.category, 'unknown'),
      parent: text(row.parent) || null,
      also: Array.isArray(row.also) ? row.also.map((slug) => text(slug)).filter(Boolean) : [],
      depth: Number(row.depth) || 0,
      below: Number(row.below) || 0,
      rollup: row.rollup ? { complete: Number(rollup.complete) || 0, total: Number(rollup.total) || 0 } : null,
      markers: Array.isArray(row.markers) ? row.markers.map((marker) => text(marker)) : [],
      attachments: Number(row.attachments) || 0,
      loops: Array.isArray(row.loops) ? row.loops.map((slug) => text(slug)).filter(Boolean) : [],
      loopsDone: Array.isArray(row.loops_done) ? row.loops_done.map((slug) => text(slug)).filter(Boolean) : [],
      references: parseReferences(row.references ?? row.reference_states),
      staleness: parseStaleness(row.staleness),
      gateRequirements: parseGateRequirements(row.gate_requirements),
      updated: text(row.updated),
      etag: text(row.etag),
    };
  });
  const loops = parseLanes(data.loops);
  const doneLoops = parseLanes(data.done_loops);
  const needs = new Map<string, string[]>();
  for (const pair of Array.isArray(data.depends_on) ? data.depends_on : []) {
    if (!Array.isArray(pair) || pair.length !== 2) continue;
    const [src, dst] = [text(pair[0]), text(pair[1])];
    needs.set(src, [...(needs.get(src) ?? []), dst]);
  }
  const roots = Array.isArray(data.roots) ? data.roots.map((slug) => text(slug)) : [];
  return {
    nodes,
    roots,
    where: object(data.where),
    needs,
    loops,
    doneLoops,
    referenceEdges: parseReferenceEdges(data.reference_edges ?? data.references),
  };
}

function parseReferenceEdges(value: unknown): ReferenceEdge[] {
  if (Array.isArray(value)) {
    return rows(value)
      .map((edge) => ({
        src: text(edge.src),
        dst: text(edge.dst),
        via: text(edge.via, 'self'),
        readable: edge.readable !== false,
      }))
      .filter((edge) => !!edge.src && !!edge.dst);
  }
  const edges: ReferenceEdge[] = [];
  for (const [src, entries] of Object.entries(object(value))) {
    for (const entry of rows(entries)) {
      const dst = text(entry.slug ?? entry.dst);
      if (!src || !dst) continue;
      edges.push({
        src,
        dst,
        via: text(entry.origin ?? entry.via, 'self'),
        readable: entry.readable !== false,
      });
    }
  }
  return edges;
}

function lastVisit(project: string): string {
  try {
    return window.localStorage.getItem(VISIT_KEY + project) ?? '';
  } catch {
    return '';
  }
}

function savedView(): View {
  try {
    return window.localStorage.getItem(VIEW_KEY) === 'outline' ? 'outline' : 'canvas';
  } catch {
    return 'canvas';
  }
}

function rememberView(view: View): void {
  try {
    window.localStorage.setItem(VIEW_KEY, view);
  } catch {
    /* without storage the canvas is simply the default every visit */
  }
}

function rememberVisit(project: string, stamp: string): void {
  try {
    window.localStorage.setItem(VISIT_KEY + project, stamp);
  } catch {
    /* storage is a convenience: without it the toggle simply has no baseline */
  }
}

export function MapPage({ snapshot, project, params, navigate, openDoc, read, mutate, busy, refresh, theme }: PageProps) {
  const canvas = canvasOf(snapshot);
  const [data, setData] = useState<MapRead | null>(null);
  const [error, setError] = useState('');
  const [open, setOpen] = useState<Set<string> | null>(null);
  const depth = canvas.defaultDepth;
  const [since] = useState(() => lastVisit(project));
  const [showChanged, setShowChanged] = useState(false);
  const [view, setView] = useState<View>(savedView);
  const [proposal, setProposal] = useState<Proposal | null>(null);
  const [reason, setReason] = useState('');
  const [moveError, setMoveError] = useState('');
  const [moving, setMoving] = useState(false);
  const [approval, setApproval] = useState<LoopLane | null>(null);
  const [filterOpen, setFilterOpen] = useState(false);
  const filterRef = useRef<HTMLDivElement>(null);

  const load = useCallback(async () => {
    try {
      const value = await read('map');
      if (text(object(value).status) === 'error') throw new Error(text(object(value).error, 'the map read failed'));
      setData(parseMap(value));
      setError('');
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : String(failure));
    }
  }, [read]);

  useEffect(() => {
    void load();
  }, [load, snapshot]);

  useEffect(() => {
    if (data) rememberVisit(project, new Date().toISOString().replace(/\.\d+Z$/, 'Z'));
  }, [data, project]);

  const progress = progressOf(snapshot);
  const levels = hierarchyLevels(snapshot);
  const icons = useMemo(() => iconsOf(snapshot), [snapshot]);
  const colors = useMemo(() => colorsOf(snapshot), [snapshot]);
  const query = params.get('q') ?? '';
  const itemParam = params.get('item') ?? '';
  const docParam = params.get('doc') ?? '';
  const expandedLoop = params.get('loop') ?? '';
  const needle = query.trim().toLowerCase();
  const typeParam = params.get('types') ?? '';
  const statusParam = params.get('status') ?? '';
  const markerParam = params.get('markers') ?? '';
  const chosenTypes = useMemo(() => typeParam.split(',').filter(Boolean), [typeParam]);
  const chosenStatuses = useMemo(() => statusParam.split(',').filter(Boolean), [statusParam]);
  const chosenMarkers = useMemo(() => markerParam.split(',').filter(Boolean), [markerParam]);
  const filtersOn = chosenTypes.length > 0 || chosenStatuses.length > 0 || chosenMarkers.length > 0;
  const activeFacets = chosenTypes.length + chosenStatuses.length + chosenMarkers.length;

  const bySlug = useMemo(() => new Map((data?.nodes ?? []).map((node) => [node.slug, node])), [data]);
  const selected = docParam && bySlug.has(docParam) ? docParam : itemParam;
  const kids = useMemo(() => {
    const map = new Map<string, MapNode[]>();
    for (const node of data?.nodes ?? []) {
      if (node.parent) map.set(node.parent, [...(map.get(node.parent) ?? []), node]);
    }
    return map;
  }, [data]);

  const changed = useMemo(() => {
    const found = new Set<string>();
    if (!since) return found;
    for (const node of data?.nodes ?? []) if (node.updated && node.updated >= since) found.add(node.slug);
    return found;
  }, [data, since]);

  const trail = useCallback(
    (slug: string): MapNode[] => {
      const chain: MapNode[] = [];
      const seen = new Set<string>();
      let current = bySlug.get(slug)?.parent ?? null;
      while (current && !seen.has(current)) {
        seen.add(current);
        const node = bySlug.get(current);
        if (!node) break;
        chain.unshift(node);
        current = node.parent;
      }
      return chain;
    },
    [bySlug],
  );

  /* A find, a changed filter or a facet keeps every hit with its ancestors, so
     a hit never arrives without the branch that explains it. A facet checks
     the node itself; the trail only keeps the branch reachable. */
  const visible = useMemo(() => {
    if (!needle && !showChanged && !filtersOn) return null;
    const words = needle.split(/\s+/).filter(Boolean);
    const types = new Set(chosenTypes);
    const statuses = new Set(chosenStatuses);
    const markers = new Set(chosenMarkers);
    const keep = new Set<string>();
    for (const node of data?.nodes ?? []) {
      const hay = `${node.title} ${node.slug}`.toLowerCase();
      const hit =
        words.every((word) => hay.includes(word)) &&
        (!showChanged || changed.has(node.slug)) &&
        (!types.size || types.has(node.preset)) &&
        (!statuses.size || statuses.has(node.status)) &&
        (!markers.size || [...markers].every((marker) => node.markers.includes(marker)));
      if (!hit) continue;
      keep.add(node.slug);
      for (const parent of trail(node.slug)) keep.add(parent.slug);
    }
    return keep;
  }, [data, needle, showChanged, changed, trail, filtersOn, chosenTypes, chosenStatuses, chosenMarkers]);

  const hits = useMemo(() => {
    const found = new Set<string>();
    if (!needle) return found;
    const words = needle.split(/\s+/).filter(Boolean);
    for (const node of data?.nodes ?? []) {
      if (words.every((word) => `${node.title} ${node.slug}`.toLowerCase().includes(word))) found.add(node.slug);
    }
    return found;
  }, [data, needle]);

  /* A branch never moves under itself: the engine refuses the cycle, and the
     choice list never offers one. */
  const descendants = useCallback(
    (slug: string): Set<string> => {
      const found = new Set<string>([slug]);
      const stack = [slug];
      while (stack.length) {
        for (const child of kids.get(stack.pop()!) ?? []) {
          if (found.has(child.slug)) continue;
          found.add(child.slug);
          stack.push(child.slug);
        }
      }
      return found;
    },
    [kids],
  );

  /* The default fold opens the requested depth and always the focus branch. */
  const defaultOpen = useMemo(() => {
    const next = new Set<string>();
    for (const node of data?.nodes ?? []) {
      if (node.depth < depth - 1 || node.markers.includes('path')) next.add(node.slug);
    }
    if (selected) for (const parent of trail(selected)) next.add(parent.slug);
    return next;
  }, [data, depth, selected, trail]);
  const opened = open ?? defaultOpen;
  const toggle = useCallback(
    (slug: string) => {
      setOpen((current) => {
        const next = new Set(current ?? defaultOpen);
        if (next.has(slug)) next.delete(slug);
        else next.add(slug);
        return next;
      });
    },
    [defaultOpen],
  );

  const where = object(data?.where);
  const whereProgress = object(where.progress);
  const total = Number(whereProgress.total ?? progress.total) || 0;
  const complete = Number(whereProgress.complete ?? progress.complete) || 0;
  const pct = total ? Math.round((complete / total) * 100) : 0;
  const focusTrail = [...rows(where.path), ...(where.focus ? [object(where.focus)] : [])];
  const nextUp = rows(where.next);

  const metricNodes = useMemo(() => data?.nodes ?? [], [data]);
  const gateEntries = useMemo(
    () => metricNodes.flatMap((node) => node.gateRequirements),
    [metricNodes],
  );
  const gatesTotal = gateEntries.length;
  const gatesSatisfied = gateEntries.filter((entry) => entry.satisfied).length;
  const gatesOpen = gatesTotal - gatesSatisfied;
  const staleNodes = metricNodes.filter((node) => node.staleness.stale);
  const staleChanges = staleNodes.reduce((sum, node) => sum + node.staleness.changes.length, 0);
  const liveLoops = data?.loops.size ?? 0;
  const blockedLoops = [...(data?.loops.values() ?? [])].filter((lane) => lane.blocked).length;
  const layerCounts = useMemo(
    () =>
      canvas.layers.map((layer) => ({
        ...layer,
        count: metricNodes.filter((node) => layer.presets.includes(node.preset)).length,
      })),
    [canvas.layers, metricNodes],
  );

  /* Only a human gate is "needs you": a work step is the agent's, and a review
     is owed by the reviewer. A blocked loop is the other thing that waits. */
  const needs = useMemo(() => {
    const found: { key: string; kind: string; title: string; why: string; slug: string; lane: LoopLane }[] = [];
    for (const lane of data?.loops.values() ?? []) {
      const slug = lane.tasks[0]?.slug ?? '';
      if (lane.blocked) {
        found.push({ key: `${lane.slug}:blocked`, kind: 'blocked', title: lane.title, why: 'the loop is blocked', slug, lane });
      } else if (isWaiting(lane)) {
        found.push({
          key: `${lane.slug}:${lane.step?.name}`,
          kind: 'approval',
          title: lane.title,
          why: lane.step?.missing[0] ?? `${stepName(lane)} needs your words`,
          slug,
          lane,
        });
      }
    }
    return found;
  }, [data]);

  const renderNode = (node: MapNode) => {
    if (visible && !visible.has(node.slug)) return null;
    const children = kids.get(node.slug) ?? [];
    const isOpen = !!visible || opened.has(node.slug);
    const markers = changed.has(node.slug) ? [...node.markers, 'changed'] : node.markers;
    const share = node.rollup?.total ? Math.round((node.rollup.complete / node.rollup.total) * 100) : 0;
    const container = children.length > 0 || node.rollup !== null;
    const openGates = node.gateRequirements.filter((entry) => !entry.satisfied);
    const referenceTitle = node.references
      .map(
        (reference) =>
          `${reference.slug} (${reference.preset || 'item'} ${reference.status}${reference.origin !== 'self' ? ` via ${reference.origin}` : ''}${reference.readable ? '' : ' - unreadable'})`,
      )
      .join('\n');
    const gateTitle = node.gateRequirements
      .map(
        (entry) =>
          `${entry.status}: ${entry.satisfied ? 'satisfied' : entry.reasons[0] ?? (entry.requirements.map(requirementText).join('; ') || 'waiting')}`,
      )
      .join('\n');
    const staleTitle = node.staleness.changes.map((change) => `${change.slug}: ${change.reason}`).join('\n');
    return (
      <li
        className={cn('rm-node', container && 'branch', markers.includes('focus') && 'focused', node.slug === selected && 'selected')}
        key={node.slug}
      >
        <div className={cn('rm-row', `cat-${node.category}`, nodeColorClass(colors[node.preset]))}>
          {children.length ? (
            <button
              type="button"
              className={cn('rm-twist', isOpen && 'on')}
              aria-expanded={isOpen}
              aria-label={`${isOpen ? 'Collapse' : 'Expand'} ${node.title}`}
              onClick={() => toggle(node.slug)}
            >
              <ChevronDown size={13} aria-hidden="true" />
            </button>
          ) : (
            <span className="rm-dot" aria-hidden="true" />
          )}
          <button type="button" className="rm-title" onClick={() => select(node.slug)}>
            <NodeGlyph icon={icons[node.preset]} color={colors[node.preset]} size={13} />
            <span className="trunc">{node.title}</span>
            {!isOpen && node.below ? <span className="rm-below">{`+${node.below}`}</span> : null}
          </button>
          <span className="rm-preset">{node.label}</span>
          <span className="rm-marks">
            {markers.filter((marker) => marker !== 'path').map((marker) => (
              <span className={cn('rm-mark', `mark-${marker}`)} key={marker}>
                {marker === 'focus' ? <Target size={10} aria-hidden="true" /> : null}
                {MARKER_LABEL[marker] ?? marker}
              </span>
            ))}
            {node.references.length ? (
              <span className="rm-mark mark-ref" title={referenceTitle}>
                {`Refs ${node.references.length}`}
              </span>
            ) : null}
            {node.gateRequirements.length ? (
              <span
                className={cn('rm-mark', 'mark-gate', openGates.length ? 'open' : 'ok')}
                title={gateTitle}
              >
                {openGates.length
                  ? `${openGates.length} gate${openGates.length === 1 ? '' : 's'} open`
                  : `${node.gateRequirements.length} gate${node.gateRequirements.length === 1 ? '' : 's'} ok`}
              </span>
            ) : null}
            {node.staleness.stale ? (
              <span className="rm-mark mark-stale" title={staleTitle}>
                {`Stale ${node.staleness.changes.length || ''}`.trim()}
              </span>
            ) : null}
            {canvas.showLoops
              ? node.loopsDone.map((name) => {
                  const lane = data?.doneLoops.get(name);
                  const steps = lane?.complete && lane.stepsTotal ? ` ${lane.stepsMet}/${lane.stepsTotal}` : '';
                  return (
                    <button
                      type="button"
                      className="rm-mark mark-loop"
                      key={name}
                      title={lane ? `${lane.title} - loop ${lane.state}. Open the loop.` : `Open loop ${name}`}
                      onClick={() => openDoc(name)}
                    >
                      {`Loop ${lane?.state ?? 'done'}${steps}`}
                    </button>
                  );
                })
              : null}
          </span>
          {node.status ? <span className={cn('rm-status', `cat-${node.category}`)}>{node.status}</span> : <span />}
          {node.rollup ? (
            <span className="rm-tally">
              <b>{node.rollup.complete}</b>/{node.rollup.total}
            </span>
          ) : (
            <span />
          )}
          {node.rollup?.total ? (
            <span className="rm-meter" role="img" aria-label={`${share}% complete`}>
              <i style={{ width: `${share}%` }} />
            </span>
          ) : (
            <span className="rm-meter empty" aria-hidden="true" />
          )}
        </div>
        {children.length && isOpen ? <ul className="rm-kids">{children.map(renderNode)}</ul> : null}
      </li>
    );
  };

  const roots = (data?.roots ?? []).map((slug) => bySlug.get(slug)).filter((node): node is MapNode => !!node);
  const shown = visible ? visible.size : data?.nodes.length ?? 0;

  /* The filter choices come from the read itself: a type, a status or a marker
     the store never uses is not offered. */
  const typeCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const node of data?.nodes ?? []) counts.set(node.preset, (counts.get(node.preset) ?? 0) + 1);
    return [...counts.entries()].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  }, [data]);
  const statusCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const node of data?.nodes ?? []) {
      if (node.status) counts.set(node.status, (counts.get(node.status) ?? 0) + 1);
    }
    const order = (name: string) => {
      const index = (CATEGORY_ORDER as readonly string[]).indexOf(categoryOf(snapshot, name));
      return index < 0 ? CATEGORY_ORDER.length : index;
    };
    return [...counts.entries()].sort((a, b) => order(a[0]) - order(b[0]) || a[0].localeCompare(b[0]));
  }, [data, snapshot]);
  const markerCounts = useMemo(() => {
    const counts = new Map<string, number>();
    for (const node of data?.nodes ?? []) {
      for (const marker of node.markers) counts.set(marker, (counts.get(marker) ?? 0) + 1);
    }
    return MARKER_ORDER.filter((marker) => counts.has(marker)).map(
      (marker): [string, number] => [marker, counts.get(marker) ?? 0],
    );
  }, [data]);

  const toggleFacet = (name: 'types' | 'status' | 'markers', current: string[], value: string) => {
    const next = current.includes(value) ? current.filter((entry) => entry !== value) : [...current, value];
    setParam(name, next.join(','));
  };

  const clearFacets = () => {
    const values: Record<string, string> = {};
    for (const [key, value] of params) {
      if (!['types', 'status', 'markers'].includes(key)) values[key] = value;
    }
    navigate('lens', values);
  };

  /* The filter menu closes on a click outside it or on Escape, the same way
     the app's other popovers do. */
  useEffect(() => {
    if (!filterOpen) return;
    const onPointer = (event: PointerEvent) => {
      if (!filterRef.current?.contains(event.target as globalThis.Node)) setFilterOpen(false);
    };
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setFilterOpen(false);
    };
    document.addEventListener('pointerdown', onPointer);
    document.addEventListener('keydown', onKey);
    return () => {
      document.removeEventListener('pointerdown', onPointer);
      document.removeEventListener('keydown', onKey);
    };
  }, [filterOpen]);

  return (
    <div className="rm-page">
      <header className="rm-head">
        <div>
          <div className="rf-kicker">{levels.map((level) => text(level.label, titleCase(text(level.preset)))).join(' > ') || 'Project'}</div>
          <h1>Project map</h1>
          <p className="rm-sub">The canvas is the general picture; the Now rail tracks the loop in process and what waits on you.</p>
          <nav className="rm-where" aria-label="Where we are">
            <span>Where we are</span>
            {focusTrail.length ? (
              focusTrail.map((step, index) => (
                <button type="button" key={text(step.slug)} className={cn('rm-crumb', index === focusTrail.length - 1 && 'on')} onClick={() => select(text(step.slug))}>
                  {text(step.title, text(step.slug))}
                </button>
              ))
            ) : (
              <em>{text(where.focus_state) === 'ambiguous' ? 'the focus is ambiguous' : 'no focus container: the whole project is in scope'}</em>
            )}
          </nav>
          {nextUp.length ? (
            <p className="rm-next">
              Next:{' '}
              {nextUp.map((step) => (
                <button type="button" key={text(step.slug)} className="rm-crumb" onClick={() => select(text(step.slug))}>
                  {text(step.title, text(step.slug))}
                </button>
              ))}
            </p>
          ) : null}
        </div>
        <div className="rm-head-side">
          <button type="button" className="rf-chip" disabled={busy} onClick={() => void (refresh ? refresh() : load())}>
            <RotateCcw size={13} aria-hidden="true" /> {busy ? 'Reading...' : 'Refresh'}
          </button>
        </div>
      </header>

      {canvas.metrics.length ? (
        <section className="rm-metrics" aria-label="Canvas metrics">
          {canvas.metrics.map((metric) => {
            if (metric === 'progress') {
              return (
                <div className="rm-metric metric-progress" key={metric}>
                  <span>Progress</span>
                  <b>{pct}%</b>
                  <small>{`${complete} of ${total} ${text(whereProgress.label) || unitLabel(snapshot, true)} complete`}</small>
                  <span className="rm-odometer-bar" role="img" aria-label={`${pct}% complete`}>
                    <i style={{ width: `${pct}%` }} />
                  </span>
                </div>
              );
            }
            if (metric === 'gates') {
              return (
                <div className={cn('rm-metric metric-gates', gatesOpen && 'warn')} key={metric}>
                  <span>Gates</span>
                  <b>{gatesOpen}</b>
                  <small>{`${gatesSatisfied} of ${gatesTotal} gate requirements satisfied`}</small>
                </div>
              );
            }
            if (metric === 'stale') {
              return (
                <div className={cn('rm-metric metric-stale', staleNodes.length && 'warn')} key={metric}>
                  <span>Stale</span>
                  <b>{staleNodes.length}</b>
                  <small>
                    {staleChanges
                      ? `${staleChanges} reference change${staleChanges === 1 ? '' : 's'}`
                      : 'references ready'}
                  </small>
                </div>
              );
            }
            if (metric === 'loops') {
              return (
                <div className={cn('rm-metric metric-loops', blockedLoops && 'warn')} key={metric}>
                  <span>Loops</span>
                  <b>{liveLoops}</b>
                  <small>{blockedLoops ? `${blockedLoops} blocked` : liveLoops === 1 ? 'live loop' : 'live loops'}</small>
                </div>
              );
            }
            return null;
          })}
        </section>
      ) : null}

      <div className="rm-legend">
        {Object.entries(object(progress.by_category)).map(([name, value]) => (
          <span className={cn('rm-leg', `cat-${name}`)} key={name}>
            <i aria-hidden="true" /> {text(CATEGORY_LABEL[name], titleCase(name))} <b>{Number(value) || 0}</b>
          </span>
        ))}
      </div>

      {layerCounts.length ? (
        <div className="rm-layers" aria-label="Canvas layers">
          {layerCounts.map((layer) => (
            <span className="rm-layer" key={layer.id} title={layer.presets.join(', ')}>
              <i aria-hidden="true" /> {layer.title} <b>{layer.count}</b>
            </span>
          ))}
        </div>
      ) : null}

      <div className="rm-toolbar">
        <div className="rm-depth" role="group" aria-label="Map view">
          <button
            type="button"
            className={cn('rm-depth-btn rm-view-btn', view === 'canvas' && 'on')}
            aria-pressed={view === 'canvas'}
            onClick={() => changeView('canvas')}
          >
            <MapIcon size={13} aria-hidden="true" /> Canvas
          </button>
          <button
            type="button"
            className={cn('rm-depth-btn rm-view-btn', view === 'outline' && 'on')}
            aria-pressed={view === 'outline'}
            onClick={() => changeView('outline')}
          >
            <ListChecks size={13} aria-hidden="true" /> Outline
          </button>
        </div>
        <label className="rm-search">
          <Search size={14} aria-hidden="true" />
          <input
            type="search"
            value={query}
            placeholder="Find in the map: every word must match a title or slug"
            aria-label="Find in the project map"
            onChange={(event) => setParam('q', event.target.value)}
          />
          {query ? (
            <button type="button" className="rm-clear" aria-label="Clear the find" onClick={() => setParam('q', '')}>
              <X size={12} aria-hidden="true" />
            </button>
          ) : null}
        </label>
        <button
          type="button"
          className={cn('rf-chip', showChanged && 'on')}
          aria-pressed={showChanged}
          disabled={!since}
          title={since ? `Changed since ${since}` : 'The first visit has no earlier baseline'}
          onClick={() => setShowChanged((value) => !value)}
        >
          <History size={13} aria-hidden="true" /> {`Since last visit${since ? ` (${changed.size})` : ''}`}
        </button>
        <button type="button" className="rf-chip" onClick={() => setOpen(new Set((data?.nodes ?? []).map((node) => node.slug)))}>Expand all</button>
        <button type="button" className="rf-chip" onClick={() => setOpen(new Set())}>Collapse all</button>
        <span className="ra-spacer" />
        <span className="rm-count">{`${shown} of ${data?.nodes.length ?? 0} items`}</span>
      </div>

      {data?.nodes.length ? (
        <div className="rm-filters" role="group" aria-label="Filter the map">
          <div className="rm-filter" ref={filterRef}>
            <button
              type="button"
              className={cn('rf-chip rm-filter-btn', filterOpen && 'open')}
              aria-haspopup="true"
              aria-expanded={filterOpen}
              aria-controls="rm-filter-menu"
              onClick={() => setFilterOpen((value) => !value)}
            >
              <Filter size={13} aria-hidden="true" />
              Filter
              {activeFacets ? <b className="rm-filter-badge">{activeFacets}</b> : null}
              <ChevronDown size={12} aria-hidden="true" className="rm-filter-caret" />
            </button>
            {filterOpen ? (
              <div className="rm-filter-menu" id="rm-filter-menu" role="group" aria-label="Filter by type, status or marker">
                {typeCounts.length > 1 ? (
                  <div className="rm-facet-group" role="group" aria-label="Type">
                    <span className="rm-facet-label">Type</span>
                    <div className="rm-facet-options">
                      {typeCounts.map(([name, count]) => (
                        <button
                          type="button"
                          key={name}
                          className={cn('rm-facet-chip', chosenTypes.includes(name) && 'on')}
                          aria-pressed={chosenTypes.includes(name)}
                          onClick={() => toggleFacet('types', chosenTypes, name)}
                        >
                          {labelOf(snapshot, name, true)} <b>{count}</b>
                        </button>
                      ))}
                    </div>
                  </div>
                ) : null}
                {statusCounts.length > 1 ? (
                  <div className="rm-facet-group" role="group" aria-label="Status">
                    <span className="rm-facet-label">Status</span>
                    <div className="rm-facet-options">
                      {statusCounts.map(([name, count]) => (
                        <button
                          type="button"
                          key={name}
                          className={cn('rm-facet-chip', `cat-${categoryOf(snapshot, name)}`, chosenStatuses.includes(name) && 'on')}
                          aria-pressed={chosenStatuses.includes(name)}
                          onClick={() => toggleFacet('status', chosenStatuses, name)}
                        >
                          <i aria-hidden="true" />
                          {labelOf(snapshot, name)} <b>{count}</b>
                        </button>
                      ))}
                    </div>
                  </div>
                ) : null}
                {markerCounts.length ? (
                  <div className="rm-facet-group" role="group" aria-label="Marker">
                    <span className="rm-facet-label">Marker</span>
                    <div className="rm-facet-options">
                      {markerCounts.map(([name, count]) => (
                        <button
                          type="button"
                          key={name}
                          className={cn('rm-facet-chip', `mark-${name}`, chosenMarkers.includes(name) && 'on')}
                          aria-pressed={chosenMarkers.includes(name)}
                          onClick={() => toggleFacet('markers', chosenMarkers, name)}
                        >
                          {MARKER_LABEL[name] ?? name} <b>{count}</b>
                        </button>
                      ))}
                    </div>
                  </div>
                ) : null}
              </div>
            ) : null}
          </div>
          {chosenTypes.map((name) => (
            <button
              type="button"
              key={`type:${name}`}
              className="rm-filter-pill"
              aria-label={`Remove type filter ${labelOf(snapshot, name, true)}`}
              onClick={() => toggleFacet('types', chosenTypes, name)}
            >
              {labelOf(snapshot, name, true)}
              <X size={11} aria-hidden="true" />
            </button>
          ))}
          {chosenStatuses.map((name) => (
            <button
              type="button"
              key={`status:${name}`}
              className={cn('rm-filter-pill', `cat-${categoryOf(snapshot, name)}`)}
              aria-label={`Remove status filter ${labelOf(snapshot, name)}`}
              onClick={() => toggleFacet('status', chosenStatuses, name)}
            >
              <i aria-hidden="true" />
              {labelOf(snapshot, name)}
              <X size={11} aria-hidden="true" />
            </button>
          ))}
          {chosenMarkers.map((name) => (
            <button
              type="button"
              key={`marker:${name}`}
              className={cn('rm-filter-pill', `mark-${name}`)}
              aria-label={`Remove marker filter ${MARKER_LABEL[name] ?? name}`}
              onClick={() => toggleFacet('markers', chosenMarkers, name)}
            >
              <i aria-hidden="true" />
              {MARKER_LABEL[name] ?? name}
              <X size={11} aria-hidden="true" />
            </button>
          ))}
          {filtersOn ? (
            <button type="button" className="rf-chip rm-facet-clear" onClick={clearFacets}>
              <X size={12} aria-hidden="true" /> Clear filters
            </button>
          ) : null}
        </div>
      ) : null}

      {needs.length ? (
        <section className="rm-needs" aria-label="Needs you">
          <div className="rm-needs-head">
            <TriangleAlert size={13} aria-hidden="true" />
            <b>{`${needs.length} need you`}</b>
          </div>
          <ul>
            {needs.map((need) => (
              <li key={need.key}>
                <div className="rm-need-row">
                  <button
                    type="button"
                    className="rm-need"
                    disabled={!need.slug}
                    onClick={() => need.slug && select(need.slug)}
                  >
                    <span className={cn('rm-need-kind', `need-${need.kind}`)}>{need.kind}</span>
                    <span className="trunc">{need.title}</span>
                    <span className="rm-need-why trunc">{need.why}</span>
                  </button>
                  {need.kind === 'approval' ? (
                    <button type="button" className="rf-chip rm-need-approve" onClick={() => setApproval(need.lane)}>
                      Approve
                    </button>
                  ) : null}
                </div>
              </li>
            ))}
          </ul>
          <p className="rm-needs-hint">
            The Approve button opens a confirm dialog; your own words are recorded verbatim and nothing is pre-filled.
          </p>
        </section>
      ) : null}

      {proposal ? (
        <MoveBar
          proposal={proposal}
          nodes={bySlug}
          below={descendants(proposal.src).size - 1}
          reason={reason}
          setReason={setReason}
          error={moveError}
          moving={moving}
          confirm={() => void moveBranch()}
          cancel={() => { setProposal(null); setMoveError(''); }}
        />
      ) : null}

      <div className={cn('rm-layout', view === 'canvas' && 'on-canvas')}>
        <main className="rm-body">
          {error ? (
            <div className="rf-emptystate">
              <b>The map could not be read</b>
              <span>{error}</span>
              <button type="button" className="rf-chip" onClick={() => void load()}>Try again</button>
            </div>
          ) : !data ? (
            <div className="rf-emptystate"><b>Reading the map...</b></div>
          ) : !data.nodes.length ? (
            <div className="rf-emptystate">
              <b>Nothing to map yet</b>
              <span>The tree appears once the store holds items placed with part_of under a container.</span>
            </div>
          ) : visible && !visible.size ? (
            <div className="rf-emptystate">
              <b>Nothing matches</b>
              <span>{`${data.nodes.length} items are mapped. Clear the find, the filters or the since filter to see them.`}</span>
              <button type="button" className="rf-chip" onClick={() => { setShowChanged(false); clearFacets(); setParam('q', ''); }}>Clear filters</button>
            </div>
          ) : view === 'canvas' ? (
            <Suspense fallback={<div className="rf-emptystate"><b>Drawing the canvas...</b></div>}>
              <MapCanvas
                key={project}
                nodes={data.nodes}
                roots={data.roots}
                kids={kids}
                opened={opened}
                visible={visible}
                hits={hits}
                changed={changed}
                needs={data.needs}
                loops={data.loops}
                doneLoops={data.doneLoops}
                referenceEdges={data.referenceEdges}
                canvas={canvas}
                icons={icons}
                colors={colors}
                selected={selected}
                expandedLoop={expandedLoop}
                theme={theme}
                canMove={!busy && !moving}
                selectLoop={toggleLoop}
                approve={setApproval}
                openDoc={openDoc}
                toggle={toggle}
                propose={propose}
              />
            </Suspense>
          ) : (
            <ul className="rm-tree">{roots.map(renderNode)}</ul>
          )}
        </main>
      </div>
      {approval ? (
        <LoopApproval
          lane={approval}
          mutate={mutate}
          onClose={() => setApproval(null)}
          onRecorded={() => void load()}
        />
      ) : null}
    </div>
  );

  function select(slug: string) {
    openDoc(slug);
  }

  function toggleLoop(slug: string) {
    setParam('loop', slug === expandedLoop ? '' : slug);
  }

  function changeView(next: View) {
    setView(next);
    rememberView(next);
  }

  function propose(src: string, dst: string) {
    setMoveError('');
    setProposal({ src, dst });
  }

  /* The engine decides: placement rules, cycles, reach and the etag all refuse
     here exactly as they refuse an agent's `link --replace`. */
  async function moveBranch() {
    if (!proposal) return;
    const node = bySlug.get(proposal.src);
    if (!node) return;
    setMoving(true);
    setMoveError('');
    try {
      await mutate('link', {
        src: proposal.src,
        rel: 'part_of',
        dst: proposal.dst,
        expect: node.etag,
        replace: true,
        ...(reason.trim() ? { reason: reason.trim() } : {}),
      });
      setProposal(null);
      setReason('');
    } catch (failure) {
      setMoveError(failure instanceof Error ? failure.message : String(failure));
    } finally {
      setMoving(false);
    }
  }

  function setParam(name: string, next: string) {
    const values: Record<string, string> = {};
    for (const [key, value] of params) values[key] = value;
    if (!next) delete values[name];
    else values[name] = next;
    navigate('lens', values);
  }

}

function MoveBar({
  proposal,
  nodes,
  below,
  reason,
  setReason,
  error,
  moving,
  confirm,
  cancel,
}: {
  proposal: Proposal;
  nodes: Map<string, MapNode>;
  below: number;
  reason: string;
  setReason: (value: string) => void;
  error: string;
  moving: boolean;
  confirm: () => void;
  cancel: () => void;
}) {
  const src = nodes.get(proposal.src);
  const dst = nodes.get(proposal.dst);
  const from = src?.parent ? nodes.get(src.parent) : undefined;
  return (
    <div className="rm-movebar" role="dialog" aria-label="Confirm the branch move">
      <p>
        Move <b>{src?.title ?? proposal.src}</b>
        {below ? ` and ${below} item(s) below it` : ''}
        {from ? <> from <b>{from.title}</b></> : null} under <b>{dst?.title ?? proposal.dst}</b>?
        <span className="rm-movebar-note">Its files move with it; one relocation record is written.</span>
      </p>
      <input
        type="text"
        value={reason}
        placeholder="Reason (recorded with the change)"
        aria-label="Reason for the move"
        onChange={(event) => setReason(event.target.value)}
      />
      <button type="button" className="rf-chip on" disabled={moving} onClick={confirm}>
        {moving ? 'Moving...' : 'Move branch'}
      </button>
      <button type="button" className="rf-chip" disabled={moving} onClick={cancel}>Cancel</button>
      {error ? <p className="rm-movebar-error" role="alert">{error}</p> : null}
    </div>
  );
}
