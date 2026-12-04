/* The one reading of the loop lanes both the map and the default drawer use.
   The engine returns the lane and its per-step files; this module only types
   and shapes that read, so no screen re-implements the recipe rules. */
import { object, rows, text } from '../contracts';
import { cn } from '../ui';

export interface LoopFile {
  slug: string | null;
  title: string;
  preset: string;
  state: string;
  task: string | null;
}

export interface LoopStep {
  index: number;
  total: number;
  kind: string;
  name: string;
  met: boolean;
  afterWork: boolean;
  missing: string[];
  files: LoopFile[];
}

export interface LoopStepDetail {
  index: number;
  kind: string;
  preset: string;
  name: string;
  met: boolean;
  missing: string[];
  files: LoopFile[];
}

export interface LoopTask {
  slug: string;
  title: string;
  status: string;
  state: string;
  blocked: boolean;
  evidence: boolean | null;
  missing: string[];
}

export interface LoopLane {
  slug: string;
  title: string;
  etag: string;
  recipe: string;
  state: string;
  blocked: boolean;
  assignee: string | null;
  step: LoopStep | null;
  stepsDetail: LoopStepDetail[];
  complete: boolean;
  stepsMet: number;
  stepsTotal: number;
  blockedTasks: number;
  tasks: LoopTask[];
}

export function strings(value: unknown): string[] {
  return Array.isArray(value) ? value.map((item) => text(item)).filter(Boolean) : [];
}

export function parseFiles(value: unknown): LoopFile[] {
  return rows(value).map((file) => ({
    slug: text(file.slug) || null,
    title: text(file.title, text(file.slug)),
    preset: text(file.preset),
    state: text(file.state),
    task: text(file.task) || null,
  }));
}

export function parseLanes(value: unknown): Map<string, LoopLane> {
  const data = object(value);
  const source = Array.isArray(value) ? value : data.loops ?? data.lanes;
  const lanes = new Map<string, LoopLane>();
  for (const row of rows(source)) {
    const step = object(row.step);
    const lane: LoopLane = {
      slug: text(row.slug),
      title: text(row.title, text(row.slug)),
      etag: text(row.etag),
      recipe: text(row.recipe),
      state: text(row.state),
      blocked: row.blocked === true,
      assignee: text(row.assignee) || null,
      step: row.step
        ? {
            index: Number(step.index) || 0,
            total: Number(step.total) || 0,
            kind: text(step.kind),
            name: text(step.name),
            met: step.met === true,
            afterWork: step.after_work === true,
            missing: strings(step.missing),
            files: parseFiles(step.files),
          }
        : null,
      stepsDetail: rows(row.steps_detail).map((detail) => ({
        index: Number(detail.index) || 0,
        kind: text(detail.kind),
        preset: text(detail.preset),
        name: text(detail.name),
        met: detail.met === true,
        missing: strings(detail.missing),
        files: parseFiles(detail.files),
      })),
      complete: row.complete === true,
      stepsMet: Number(row.steps_met) || 0,
      stepsTotal: Number(row.steps_total) || 0,
      blockedTasks: Number(row.blocked_tasks) || 0,
      tasks: rows(row.tasks).map(
        (task): LoopTask => ({
          slug: text(task.slug),
          title: text(task.title, text(task.slug)),
          status: text(task.status),
          state: text(task.state),
          blocked: task.blocked === true,
          evidence: typeof task.evidence === 'boolean' ? task.evidence : null,
          missing: strings(task.missing),
        }),
      ),
    };
    if (lane.slug) lanes.set(lane.slug, lane);
  }
  return lanes;
}

export function stepText(lane: LoopLane): string {
  if (lane.complete) return 'complete';
  if (!lane.step) return lane.state;
  const name = lane.step.name && lane.step.name !== lane.step.kind ? ` - ${lane.step.name}` : '';
  return `step ${lane.step.index}/${lane.step.total} - ${lane.step.kind}${name}`;
}

export function stepName(lane: LoopLane): string {
  if (lane.complete) return 'complete';
  if (!lane.step) return lane.state;
  return lane.step.name || lane.step.kind;
}

export function isWaiting(lane: LoopLane): boolean {
  return !!lane.step && lane.step.kind === 'human' && !lane.step.met;
}

export function stepLabel(step: LoopStepDetail): string {
  return [step.index, step.name || step.kind].filter(Boolean).join(' ');
}

export function artifactCount(lane: LoopLane): number {
  return lane.stepsDetail.reduce(
    (total, step) => total + step.files.filter((file) => !!file.slug).length,
    0,
  );
}

export function taskResult(lane: LoopLane, task: string): LoopFile | null {
  for (const step of lane.stepsDetail) {
    for (const file of step.files) {
      if (file.task === task && file.preset === 'result' && file.state === 'current') return file;
    }
  }
  return null;
}

export function taskLoops(task: string, lanes: LoopLane[]): number {
  return lanes.filter((lane) => lane.tasks.some((member) => member.slug === task)).length;
}

export function canonicalLoop(task: string, lanes: LoopLane[]): LoopLane | null {
  return lanes.find((lane) => lane.tasks.some((member) => member.slug === task)) ?? null;
}

export function StepRail({ step }: { step: { index: number; total: number; met: boolean; kind: string } | null }) {
  if (!step || step.total <= 0) return null;
  return (
    <span className="rm-steps" role="img" aria-label={`Step ${step.index} of ${step.total}`}>
      {Array.from({ length: step.total }, (_, index) => {
        const number = index + 1;
        return (
          <i
            key={number}
            className={cn(
              number < step.index && 'done',
              number === step.index && 'on',
              number === step.index && step.met && 'met',
              number === step.index && step.kind === 'human' && 'human',
            )}
          />
        );
      })}
    </span>
  );
}
