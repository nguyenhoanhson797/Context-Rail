/* The loop deck: every live loop is compact in the general picture, and one
   expands into a parent frame. The frame lists its tasks and artifact links;
   links open the default document drawer, never an inline file view. */
import { cn } from '../ui';
import {
  isWaiting,
  stepText,
  StepRail,
  type LoopLane,
} from './loop-model';

interface NodeLite {
  title: string;
  parent: string | null;
  attachments: number;
}

function artifactCount(lane: LoopLane): number {
  return lane.stepsDetail.reduce(
    (total, step) => total + step.files.filter((file) => !!file.slug).length,
    0,
  );
}

function taskLoops(task: string, lanes: LoopLane[]): number {
  return lanes.filter((lane) => lane.tasks.some((member) => member.slug === task)).length;
}

/* A task that lives in more than one loop gets one canonical full card: the
   first loop in slug order owns it and every other frame names it as shared. */
function canonicalLoop(task: string, lanes: LoopLane[]): string {
  return [...lanes]
    .filter((lane) => lane.tasks.some((member) => member.slug === task))
    .map((lane) => lane.slug)
    .sort()[0] ?? '';
}

export function LoopDeck({
  lanes,
  nodes,
  expanded,
  selectedTask,
  onToggle,
  onApprove,
  openDoc,
}: {
  lanes: LoopLane[];
  nodes: Map<string, NodeLite>;
  expanded: string;
  selectedTask: string;
  onToggle: (slug: string) => void;
  onApprove: (lane: LoopLane) => void;
  openDoc: (id: string) => void;
}) {
  if (!lanes.length) return null;
  const open = lanes.find((lane) => lane.slug === expanded) ?? null;
  return (
    <section className="rm-loopdeck" aria-label="Loops">
      <div className="rm-loopdeck-head">
        <h2>Loops</h2>
        <span>{`${lanes.length} live loop${lanes.length === 1 ? '' : 's'}`}</span>
        <span className="ra-spacer" />
        {open ? (
          <button type="button" className="rf-chip on" onClick={() => onToggle(open.slug)}>
            Whole project
          </button>
        ) : null}
      </div>
      <div className="rm-loopcards">
        {lanes.map((lane) => (
          <button
            type="button"
            key={lane.slug}
            className={cn(
              'rm-loopcard',
              lane.blocked && 'blocked',
              lane.complete && 'complete',
              isWaiting(lane) && 'waiting',
              lane.slug === expanded && 'expanded',
            )}
            aria-expanded={lane.slug === expanded}
            title={lane.title}
            onClick={() => onToggle(lane.slug)}
          >
            <span className="rm-loopcard-top">
              <span className="rm-loopcard-tag">{`Loop / ${lane.state} / ${lane.recipe || 'no recipe'}`}</span>
              {isWaiting(lane) ? <span className="rm-loopcard-need">Needs you</span> : null}
            </span>
            <span className="rm-loopcard-title">{lane.title}</span>
            <span className="rm-loopcard-step">
              <StepRail step={lane.step} />
              <span>{stepText(lane)}</span>
            </span>
            <span className="rm-loopcard-counts">
              {`${lane.tasks.length} task${lane.tasks.length === 1 ? '' : 's'} / ${artifactCount(lane)} artifact links`}
            </span>
            <span className="rm-loopcard-chips">
              {lane.tasks.slice(0, 2).map((task) => (
                <span className="rm-loopcard-chip" key={task.slug}>{task.title}</span>
              ))}
              {lane.tasks.length > 2 ? <span className="rm-loopcard-chip">{`+${lane.tasks.length - 2}`}</span> : null}
            </span>
            <span className="rm-loopcard-hint">{lane.slug === expanded ? 'Expanded' : 'Click to expand the frame'}</span>
          </button>
        ))}
      </div>
      {open ? (
        <LoopFrame
          lane={open}
          lanes={lanes}
          nodes={nodes}
          selectedTask={selectedTask}
          onToggle={onToggle}
          onApprove={onApprove}
          openDoc={openDoc}
        />
      ) : null}
    </section>
  );
}

function LoopFrame({
  lane,
  lanes,
  nodes,
  selectedTask,
  onToggle,
  onApprove,
  openDoc,
}: {
  lane: LoopLane;
  lanes: LoopLane[];
  nodes: Map<string, NodeLite>;
  selectedTask: string;
  onToggle: (slug: string) => void;
  onApprove: (lane: LoopLane) => void;
  openDoc: (id: string) => void;
}) {
  return (
    <article className="rm-loopframe" aria-label={`Expanded loop: ${lane.title}`}>
      <header className="rm-loopframe-head">
        <div className="rm-loopframe-top">
          <span className="rm-loopframe-tag">{`Loop / ${lane.state} / ${lane.recipe || 'no recipe'}`}</span>
          <h3>{lane.title}</h3>
          <span className="ra-spacer" />
          <button type="button" className="rf-chip" onClick={() => openDoc(lane.slug)}>Open loop</button>
          <button type="button" className="rf-chip" onClick={() => onToggle(lane.slug)}>Collapse</button>
        </div>
        <div className="rm-loopframe-meta">
          <StepRail step={lane.step} />
          <span>{`${lane.stepsMet}/${lane.stepsTotal} met`}</span>
          <span>{stepText(lane)}</span>
          {lane.assignee ? <span>{`@${lane.assignee}`}</span> : null}
          {isWaiting(lane) ? <span className="rm-loopcard-need">Needs you</span> : null}
        </div>
        {lane.step && !lane.step.met && lane.step.missing.length ? (
          <p className="rm-loopframe-missing">{`missing: ${lane.step.missing[0]}`}</p>
        ) : null}
      </header>

      <div className="rm-loopframe-body">
        <div className="rm-loopframe-col">
          <div className="rm-loopframe-label">Tasks</div>
          {lane.tasks.map((task) => {
            const owner = canonicalLoop(task.slug, lanes);
            if (owner !== lane.slug) {
              const frame = lanes.find((entry) => entry.slug === owner);
              return (
                <div className="rm-loop-shared" key={task.slug}>
                  <span>{`Shared task: ${task.title}`}</span>
                  <button type="button" className="rf-chip" onClick={() => onToggle(owner)}>
                    {frame ? `Open in ${frame.title}` : 'Open owner loop'}
                  </button>
                </div>
              );
            }
            const node = nodes.get(task.slug);
            const goal = node?.parent ? nodes.get(node.parent) : undefined;
            const memberships = taskLoops(task.slug, lanes);
            return (
              <div className={cn('rm-loop-task', task.slug === selectedTask && 'selected')} key={task.slug}>
                <div className="rm-loop-task-top">
                  <span className="rm-loopframe-tag">Task</span>
                  <span className={cn('rm-status', `cat-${node ? 'active' : ''}`)}>{task.status || task.state}</span>
                </div>
                <button type="button" className="rm-loop-task-title" onClick={() => openDoc(task.slug)}>
                  {task.title}
                </button>
                <div className="rm-loop-task-line">
                  {goal ? <><b>goal:</b> {goal.title}</> : <><b>goal:</b> none</>}
                </div>
                <div className="rm-loop-task-line">
                  <b>result:</b>{' '}
                  {task.evidence === true
                    ? 'current result recorded'
                    : task.missing[0] ?? 'evidence open'}
                </div>
                <div className="rm-loop-task-chips">
                  <span className="rm-loopcard-chip">{`in ${memberships} loop${memberships === 1 ? '' : 's'}`}</span>
                  <span className="rm-loopcard-chip">{`${node?.attachments ?? 0} attached`}</span>
                </div>
              </div>
            );
          })}
        </div>

        <div className="rm-loopframe-col">
          <div className="rm-loopframe-label">Artifacts</div>
          {lane.stepsDetail.map((step) => (
            <div className="rm-loop-artifacts" key={step.index}>
              <div className="rm-loop-artifact-step">
                <b>{`${step.index} ${step.name || step.kind}`}</b>
                <span>{step.met ? 'met' : 'open'}</span>
              </div>
              {step.files.length ? step.files.map((file, index) => (
                <div className="rm-loop-artifact" key={`${step.index}:${index}:${file.slug ?? file.title}`}>
                  <span className="rm-loop-artifact-title" title={file.title}>{file.title}</span>
                  <span className="rm-loop-artifact-state">{file.state}</span>
                  {file.slug ? (
                    <button type="button" className="rf-chip" onClick={() => openDoc(file.slug!)}>Open</button>
                  ) : (
                    <span className="rm-loop-artifact-none">-</span>
                  )}
                </div>
              )) : (
                <div className="rm-loop-artifact">
                  <span className="rm-loop-artifact-title">none</span>
                  <span className="rm-loop-artifact-state">none</span>
                  <span className="rm-loop-artifact-none">-</span>
                </div>
              )}
            </div>
          ))}
        </div>
      </div>

      {isWaiting(lane) ? (
        <footer className="rm-loopframe-foot">
          <span>{lane.step?.afterWork ? 'The work result is ready for your final review.' : 'This human step waits for your words.'}</span>
          <button type="button" className="rf-chip on" onClick={() => onApprove(lane)}>
            {lane.step?.afterWork ? 'Approve this result' : 'Approve this step'}
          </button>
        </footer>
      ) : null}
    </article>
  );
}
