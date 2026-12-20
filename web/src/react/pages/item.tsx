/* The Item sheet: the one place a person sees the gate, the legal moves, the
   declared actions and the relations together. It opens beside the work and
   keeps the canvas's selection. */
import { useEffect, useState, type FormEvent } from 'react';
import { ArrowRight, Check, Circle, CircleDashed, Lock } from '../icons';
import { object, rows, text, type Data, type PageProps } from '../contracts';
import { Button, Markdown, cn } from '../ui';
import { DocumentContent, DocumentSkeleton } from '../DocumentContent';
import { StatusGlyph } from '../overlays';
import {
  actionsFor,
  allItems,
  fieldValue,
  gateFor,
  itemsNeedingGate,
  transitionsOf,
  workflowForPreset,
  workflowStatuses,
} from '../capabilities';
import {
  labelOf,
  parseGateRequirements,
  parseReferences,
  parseStaleness,
  titleCase,
} from './operating';
import { LoopApproval } from './loop-approval';
import { isWaiting, parseLanes, stepText, StepRail, type LoopLane } from './loop-model';

const strings = (value: unknown): string[] =>
  Array.isArray(value) ? value.filter((entry): entry is string => typeof entry === 'string') : [];

const presetOf = (doc: Data): string => text(doc.preset, text(doc.type));

function recordValue(value: unknown): string {
  if (typeof value === 'string') return value;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  if (Array.isArray(value)) return value.map(recordValue).filter(Boolean).join(', ');
  if (value && typeof value === 'object') return JSON.stringify(value);
  return '';
}

const RECORD_KEYS: Record<string, string[]> = {
  consent: ['text', 'on_behalf_of', 'signer', 'signer_kind', 'at', 'step', 'loop', 'channel'],
  candidate: ['commit', 'base', 'attempt', 'model', 'harness', 'at'],
  result: ['workflow_name', 'outcome', 'candidate_commit', 'body_hash', 'item', 'at'],
  review: ['verdict', 'reviewer', 'result_record', 'result_body_hash', 'candidate_commit', 'at'],
};

function RecordDetails({ kind, data, at }: { kind: string; data: unknown; at: string }) {
  const fields = object(data);
  const family = Object.keys(RECORD_KEYS).find((key) => kind.startsWith(key));
  const keys = family
    ? RECORD_KEYS[family]
    : Object.keys(fields).filter((key) => ['diff', 'files_changed', 'patch'].includes(key) === false);
  const shown = keys
    .map((key) => [key, recordValue(fields[key])] as const)
    .filter(([, value]) => !!value);
  if (!shown.length && !at) return null;
  return (
    <section className="ri-section">
      <h3>{titleCase(kind.replace(/\./g, ' '))}</h3>
      <dl className="ri-record">
        {shown.map(([key, value]) => (
          <div key={key}>
            <dt>{key.replace(/_/g, ' ')}</dt>
            <dd>{value}</dd>
          </div>
        ))}
        {at && !fields.at ? (
          <div>
            <dt>at</dt>
            <dd>{at}</dd>
          </div>
        ) : null}
      </dl>
    </section>
  );
}

export function ItemSheet({
  id,
  snapshot,
  document,
  openDoc,
  mutate,
  busy = false,
  loading = false,
  error = '',
  retry,
  read,
  refresh,
}: {
  id: string;
  snapshot: PageProps['snapshot'];
  document: Data;
  openDoc: (id: string) => void;
  mutate: PageProps['mutate'];
  busy?: boolean;
  loading?: boolean;
  error?: string;
  retry?: () => void;
  read?: PageProps['read'];
  refresh?: () => Promise<void>;
}) {
  const [approvalOpen, setApprovalOpen] = useState(false);
  const [approver, setApprover] = useState('');
  const [words, setWords] = useState('');
  const [approvalError, setApprovalError] = useState('');
  const [approvalNote, setApprovalNote] = useState('');
  const [approving, setApproving] = useState(false);
  const [loopLane, setLoopLane] = useState<LoopLane | null>(null);
  const [loopReload, setLoopReload] = useState(0);
  const [stepApproval, setStepApproval] = useState(false);
  const item = allItems(snapshot).find((entry) => text(entry.id) === id);
  const doc = object(document.doc);
  const front = object(doc.frontmatter);
  const card = object(document.card);
  const proof = object(card.proof);
  const checks = rows(document.checks);
  const preset = text(card.preset, item ? presetOf(item) : '');
  const workflow = text(card.workflow, workflowForPreset(snapshot, preset));
  const status = text(card.state, item ? text(item.status) : '');
  const recordKind = text(front.kind);
  const recordAt = text(front.at);
  const title = item
    ? text(item.title, id)
    : recordKind
      ? titleCase(recordKind.replace(/\./g, ' '))
      : text(doc.title, id);
  const category = text(item?.category, '');
  const kindLabel = preset ? labelOf(snapshot, preset) : text(doc.type, 'Document');
  const headerKicker = [kindLabel, status ? titleCase(status) : '', category].filter(Boolean).join(' · ');
  const declaredNext = workflow ? transitionsOf(snapshot, workflow, status) : [];
  const next = declaredNext.length ? declaredNext : strings(card.next);
  const owed = itemsNeedingGate(snapshot, preset, status);
  const gateTarget = owed[0] ?? status;
  const gate = workflow ? gateFor(snapshot, workflow, gateTarget) : null;
  const gateChecks = gate ? gate.checks : strings(proof.checks);
  const checkByName = new Map(checks.map((check) => [text(check.id, text(check.item)), check]));
  const openChecks = gateChecks.filter((name) => checkByName.get(name)?.passed !== true);
  const acceptance = proof.acceptance === true;
  const review = proof.review === true;
  const human = proof.human === true;
  const children = proof.children !== undefined && proof.children !== null;
  const claim = rows(object(snapshot).claims).find((entry) => text(entry.task) === id);
  const who = claim ? text(claim.actor, text(claim.holder, 'claimed')) : '';
  const priority = text(item?.priority, text(object(item?.fields).priority));
  const references = parseReferences(item?.reference_states);
  const staleness = parseStaleness(item?.staleness);
  const gateRequirements = parseGateRequirements(item?.gate_requirements);
  const gateRequirementsSatisfied = gateRequirements.filter((entry) => entry.satisfied).length;
  const actions = !item
    ? []
    : (() => {
        const known = actionsFor(snapshot, preset, status);
        const named = strings(card.actions);
        return named.length ? known.filter((action) => named.includes(text(action.name))) : known;
      })();
  const relations = Object.entries(object(item?.relations)).filter(
    ([rel, value]) => rel !== 'references' && Array.isArray(value) && value.length,
  );
  const byId = new Map(allItems(snapshot).map((entry) => [text(entry.id), entry]));

  useEffect(() => {
    if (!read) return;
    let live = true;
    const wanted = new Set<string>([id]);
    for (const source of [object(document.out), object(item?.relations)]) {
      for (const value of Object.values(source)) {
        if (!Array.isArray(value)) continue;
        for (const entry of value) {
          const slug = text(entry);
          if (slug) wanted.add(slug);
        }
      }
    }
    void (async () => {
      try {
        const data = await read('loops');
        if (!live) return;
        const found = [...parseLanes(data).values()].find(
          (lane) => wanted.has(lane.slug) || lane.tasks.some((task) => wanted.has(task.slug)),
        );
        setLoopLane(found ?? null);
      } catch {
        if (live) setLoopLane(null);
      }
    })();
    return () => { live = false; };
  }, [document, id, item, read, loopReload]);

  const all = allItems(snapshot);
  const childIds = all
    .filter((entry) => strings(object(entry.relations).part_of).includes(id))
    .map((entry) => text(entry.id));
  const childItems = childIds
    .map((child) => byId.get(child))
    .filter((child): child is Data => !!child);
  const isContainer = item?.container === true || childItems.length > 0;
  const childrenDone = childIds.every((child) => {
    const childDoc = all.find((entry) => text(entry.id) === child);
    return childDoc ? ['done', 'dropped'].includes(text(childDoc.category)) : false;
  });
  const loopArtifacts = loopLane
    ? loopLane.stepsDetail.flatMap((step) =>
        step.files
          .filter((file) => !!file.slug)
          .map((file) => ({ file, step: step.index })),
      )
    : [];

  const gateHasRequirements = gateChecks.length > 0 || acceptance || review || human || children;
  const gateOpen = () => openChecks.length > 0 || acceptance || review || human || (children && !childrenDone);
  const reason = openChecks.length
    ? `${openChecks.join(', ')} open`
    : acceptance
      ? 'owner sign-off required'
      : review
        ? 'review required'
        : human
          ? 'human approval required'
          : children && !childrenDone
            ? 'children are still open'
            : '';

  const unboundPlaceholders = (action: Data): string[] => {
    const body = JSON.stringify(object(action.args));
    const names = [...new Set([...body.matchAll(/\{([A-Za-z0-9_.-]+)\}/g)].map((match) => match[1]))];
    return names.filter((name) => !['item', 'etag', 'parent'].includes(name));
  };

  const blockedAction = (action: Data): string => {
    const unbound = unboundPlaceholders(action);
    if (unbound.length) return `needs input: ${unbound.join(', ')}`;
    const requires = object(action.requires);
    if (requires.children === true && !childrenDone) return 'children are still open';
    if (requires.review === true) return 'review must be recorded';
    if (text(requires.check)) return `check ${text(requires.check)} must pass`;
    if (text(requires.field)) return `field ${text(requires.field)} must be set`;
    return '';
  };

  const consentAction = actions.find((action) => object(action.requires).consent === true) ?? null;
  const consent = object(document.consent);
  const approvalBlocked = consentAction ? blockedAction(consentAction) : '';

  const recordApproval = async (event: FormEvent) => {
    event.preventDefault();
    if (!consentAction || approving) return;
    const name = approver.trim();
    const said = words.trim();
    if (!name) {
      setApprovalError('Name the person giving the approval.');
      return;
    }
    if (!said) {
      setApprovalError('Type what that person actually said.');
      return;
    }
    const etag = text(doc.etag);
    if (!etag) {
      setApprovalError('The item has no etag; reload it before approving.');
      return;
    }
    setApproving(true);
    setApprovalError('');
    setApprovalNote('');
    try {
      await mutate('consent', { item: id, on_behalf_of: name, text: said, expect: etag });
      await mutate('do', { action: text(consentAction.name), item: id, etag });
      setApprovalOpen(false);
      setWords('');
      setApprovalNote('Approval recorded and the workflow moved.');
    } catch (problem) {
      setApprovalError(problem instanceof Error ? problem.message : String(problem));
    } finally {
      setApproving(false);
    }
  };

  return (
    <div className="ri-sheet">
      <header className="ri-head">
        <div className="rf-kicker">{headerKicker}</div>
        <h1 id="d-h">{title}</h1>
        <div className="ri-chips">
          {status ? <span className="rf-chip rf-chip-status">{titleCase(status)}</span> : null}
          {owed.length ? <span className="rf-chip rf-chip-gate">gate at {owed.join(', ')}</span> : null}
          {priority ? <span className="rf-chip">{titleCase(priority)}</span> : null}
          {who ? <span className="rf-chip rf-chip-owner"><Lock size={10} /> {who}</span> : null}
          {item ? <span className="rf-chip rf-chip-muted">{text(item.id)}</span> : <span className="rf-chip rf-chip-muted">{text(doc.type, 'document')}</span>}
        </div>
      </header>

      {loopLane ? (
        <section className="ri-section ri-loop-context">
          <div className="ri-section-head">
            <h3>Loop context</h3>
            <span className="rf-chip rf-chip-muted">{loopLane.state}</span>
          </div>
          <div className="ri-loop-title">{loopLane.title}</div>
          <div className="ri-loop-meta">
            <StepRail step={loopLane.step} />
            <span>{stepText(loopLane)}</span>
            <span>{`${loopLane.stepsMet}/${loopLane.stepsTotal} met`}</span>
          </div>
          {loopLane.tasks.length ? (
            <div className="ri-loop-tasks">
              {loopLane.tasks.map((task) => (
                <button type="button" className="ri-loop-task" key={task.slug} onClick={() => openDoc(task.slug)}>
                  <span className="trunc">{task.title}</span>
                  <span className={cn('rm-status', `cat-${task.state === 'live' ? 'active' : task.state}`)}>
                    {task.status || task.state}
                  </span>
                </button>
              ))}
            </div>
          ) : null}
          {loopArtifacts.length ? (
            <div className="ri-loop-artifacts">
              <span className="ri-loop-artifacts-label">Artifacts</span>
              {loopArtifacts.map(({ file, step }) => (
                <button
                  type="button"
                  className="ri-loop-artifact"
                  key={`${step}:${file.slug}`}
                  title={`Step ${step}: ${file.title}`}
                  onClick={() => file.slug && openDoc(file.slug)}
                >
                  <span className="trunc">{file.title}</span>
                  <span>{file.state}</span>
                </button>
              ))}
            </div>
          ) : null}
          {recordAt || text(doc.updated) ? (
            <div className="ri-loop-when">{`Recorded ${text(recordAt, text(doc.updated))}`}</div>
          ) : null}
          {isWaiting(loopLane) ? (
            <div className="ri-loop-approval">
              <p>{`The loop's ${loopLane.step?.kind} step waits for your words.`}</p>
              <Button variant="primary" disabled={busy} onClick={() => setStepApproval(true)}>
                {loopLane.step?.afterWork ? 'Approve this result' : 'Approve this step'}
              </Button>
            </div>
          ) : null}
        </section>
      ) : null}

      {isContainer ? (
        <section className="ri-section">
          <div className="ri-section-head">
            <h3>{`Children (${childItems.length})`}</h3>
            <span className="rf-chip rf-chip-muted">{kindLabel}</span>
          </div>
          {childItems.length ? (
            <ul className="ri-children">
              {childItems.map((child) => {
                const childId = text(child.id);
                const childPreset = text(child.preset, text(child.type));
                const childStatus = text(child.status);
                const below = Number(child.children) || 0;
                return (
                  <li key={childId}>
                    <button type="button" className="ri-child" onClick={() => openDoc(childId)}>
                      <span className="ri-child-main">
                        <span className="ri-child-title">{text(child.title, childId)}</span>
                        <span className="ri-child-meta">
                          {childPreset ? labelOf(snapshot, childPreset) : 'Item'}
                          {below ? ` · ${below} below` : ''}
                        </span>
                      </span>
                      {childStatus ? (
                        <span className={cn('rm-status', `cat-${text(child.category)}`)}>{childStatus}</span>
                      ) : null}
                      <ArrowRight size={12} aria-hidden="true" />
                    </button>
                  </li>
                );
              })}
            </ul>
          ) : (
            <p className="ri-muted">{`No children yet under this ${kindLabel.toLowerCase()}.`}</p>
          )}
        </section>
      ) : null}

      {recordKind ? (
        <RecordDetails kind={recordKind} data={front.data} at={recordAt} />
      ) : null}

      {gate && gateHasRequirements ? (
        <section className="ri-section">
          <h3>Gate · {gate.gate}{gateTarget !== status ? ` at ${titleCase(gateTarget)}` : ''}</h3>
          <div className="ri-checks">
            {gateChecks.length ? gateChecks.map((name) => {
              const check = checkByName.get(name);
              const passed = check?.passed === true;
              return (
                <div className="ri-check" key={name}>
                  <span className={cn('ri-check-ic', passed ? 'ok' : check ? 'no' : 'unknown')}>
                    {passed ? <Check size={13} /> : <Circle size={13} />}
                  </span>
                  <span className="grow">{name}</span>
                  <span className="faint">{passed ? 'passed' : check ? 'open' : 'declared'}</span>
                </div>
              );
            }) : <div className="ri-check"><span className="ri-check-ic na">–</span><span className="grow">No checks declared</span></div>}
          </div>
          {acceptance ? <div className="ri-require"><CircleDashed size={13} /> owner sign-off required</div> : null}
          {review ? <div className="ri-require"><CircleDashed size={13} /> a review is required</div> : null}
          {human ? <div className="ri-require"><CircleDashed size={13} /> human approval required</div> : null}
          {children ? <div className="ri-require"><CircleDashed size={13} /> every child must finish first</div> : null}
        </section>
      ) : null}

      {gateRequirements.length ? (
        <section className="ri-section">
          <div className="ri-section-head">
            <h3>Gate requirements</h3>
            <span className="rf-chip rf-chip-muted">
              {`${gateRequirementsSatisfied}/${gateRequirements.length} satisfied`}
            </span>
          </div>
          <div className="ri-gatereqs">
            {gateRequirements.map((entry) => (
              <div className={cn('ri-gatereq', entry.satisfied ? 'ok' : 'open')} key={entry.status}>
                <div className="ri-gatereq-head">
                  <span className={cn('ri-check-ic', entry.satisfied ? 'ok' : 'no')}>
                    {entry.satisfied ? <Check size={13} /> : <Circle size={13} />}
                  </span>
                  <b>{titleCase(entry.status)}</b>
                  <span className="faint">{entry.satisfied ? 'satisfied' : 'waiting'}</span>
                </div>
                <div className="ri-gatereq-reqs">
                  {entry.requirements.map((clause, index) => (
                    <span key={`${clause.preset}:${index}`}>
                      {`Needs ${labelOf(snapshot, clause.preset)}${
                        clause.states.length
                          ? ` in ${clause.states.join(', ')}`
                          : clause.category
                            ? ` in category ${clause.category}`
                            : ''
                      }`}
                    </span>
                  ))}
                </div>
                {!entry.satisfied && entry.reasons.length ? (
                  <ul className="ri-gatereq-reasons">
                    {entry.reasons.map((why, index) => (
                      <li key={`${why}:${index}`}>{why}</li>
                    ))}
                  </ul>
                ) : null}
              </div>
            ))}
          </div>
        </section>
      ) : null}

      {references.length || staleness.stale ? (
        <section className="ri-section">
          <div className="ri-section-head">
            <h3>{`References (${references.length})`}</h3>
            <span className={cn('rf-chip', staleness.stale ? 'rf-chip-gate' : 'rf-chip-muted')}>
              {staleness.stale
                ? `stale ${staleness.changes.length}`
                : staleness.state === 'fresh'
                  ? 'fresh'
                  : staleness.state}
            </span>
          </div>
          {references.length ? (
            <div className="ri-refs">
              {references.map((reference) => (
                <div
                  className={cn('ri-ref', !reference.readable && 'broken')}
                  key={`${reference.slug}:${reference.origin}`}
                >
                  <span
                    className={cn('ri-ref-dot', reference.readable ? 'ok' : 'no')}
                    aria-hidden="true"
                  />
                  <span className="ri-ref-main">
                    <button
                      type="button"
                      className="ri-link ri-ref-slug"
                      onClick={() => openDoc(reference.slug)}
                    >
                      {text(byId.get(reference.slug)?.title, reference.slug)}
                    </button>
                    <span className="ri-ref-meta">
                      {reference.preset ? labelOf(snapshot, reference.preset) : 'Item'}
                      {reference.status ? ` ${reference.status}` : ''}
                      {reference.origin && reference.origin !== 'self' ? ` via ${reference.origin}` : ''}
                    </span>
                    {!reference.readable ? (
                      <span className="ri-ref-bad">
                        {reference.reasons[0] ?? 'reference is unreadable'}
                      </span>
                    ) : null}
                  </span>
                  {reference.status ? (
                    <span className="ri-ref-status">{reference.status}</span>
                  ) : null}
                </div>
              ))}
            </div>
          ) : (
            <p className="ri-muted">No referenced documents remain.</p>
          )}
          {staleness.stale && staleness.changes.length ? (
            <div className="ri-ref-changes">
              {staleness.changes.map((change) => (
                <div className="ri-ref-change" key={`${change.slug}:${change.reason}`}>
                  <b>{text(byId.get(change.slug)?.title, change.slug)}</b>
                  <span>{change.reason}</span>
                </div>
              ))}
            </div>
          ) : null}
        </section>
      ) : null}

      {item ? <section className="ri-section">
        <div className="ri-section-head">
          <h3>Workflow</h3>
          <span className="rf-chip rf-chip-muted">agent-driven</span>
        </div>
        {next.length ? (
          <div className="ri-next">
            <span className="ri-next-label">Next</span>
            {next.map((target) => {
              const targetGate = workflow ? gateFor(snapshot, workflow, target) : null;
              return (
                <span className="ri-next-target" key={target}>
                  {titleCase(target)}
                  {targetGate ? <span className="ri-next-gate">{targetGate.gate}</span> : null}
                </span>
              );
            })}
          </div>
        ) : actions.length ? (
          <p className="ri-muted">No transition is declared from {titleCase(status)}.</p>
        ) : (
          <p className="ri-muted">This state has no declared move.</p>
        )}
        {next.length ? (
          <details className="ri-details">
            <summary>Workflow details</summary>
            {next.map((target) => {
              const targetGate = workflow ? gateFor(snapshot, workflow, target) : null;
              const targetOwed = itemsNeedingGate(snapshot, preset, status).includes(target);
              const blocked = targetOwed && gateOpen();
              return (
                <div className="ri-action" key={target}>
                  <span className="grow">
                    Move to {titleCase(target)}
                    {blocked ? <span className="ri-reason">{reason || 'gate is open'}</span> : null}
                  </span>
                  {targetGate ? <span className="rf-chip rf-chip-gate">{targetGate.gate}</span> : null}
                </div>
              );
            })}
            <p className="ri-agent-note">The sheet reports the compiled moves and actions. Work moves stay agent-driven; an action that requires consent can be approved here.</p>
          </details>
        ) : null}
        {actions.map((action) => {
          const reasonFor = blockedAction(action);
          return (
            <div className="ri-action" key={text(action.name)}>
              <span className="grow">
                {text(action.name)}
                <span className="ri-reason">{reasonFor || text(action.use_when)}</span>
              </span>
            </div>
          );
        })}
        {consentAction || consent.record ? (
          <div className="ri-approval-box">
            <h4>{consentAction ? 'Needs your approval' : 'Approval recorded'}</h4>
            {consent.record ? (
              <div className="ri-consent">
                <p>“{text(consent.text)}”</p>
                <span className="ri-consent-meta">
                  {text(consent.on_behalf_of, 'A human')} · {text(consent.at)}
                  {' · recorded by '}{text(consent.signer)} ({text(consent.signer_kind)})
                  {consent.current === false ? ' · a later edit needs a new approval' : ''}
                </span>
              </div>
            ) : null}
            {consentAction ? approvalOpen ? (
              <form className="ri-approval-form" onSubmit={recordApproval}>
                <label>
                  Your name
                  <input value={approver} onChange={(event) => setApprover(event.target.value)} autoComplete="name" required />
                </label>
                <label>
                  What you said
                  <textarea rows={3} value={words} onChange={(event) => setWords(event.target.value)} placeholder="Type the words you actually said, not a summary." required />
                </label>
                {approvalBlocked ? <p className="ri-reason">{approvalBlocked}</p> : null}
                {approvalError ? <p role="alert" className="ri-approve-error">{approvalError}</p> : null}
                <div className="ri-approval-actions">
                  <Button type="submit" variant="primary" disabled={busy || approving || Boolean(approvalBlocked)}>
                    {approving ? 'Recording…' : 'Approve and start'}
                  </Button>
                  <Button variant="ghost" onClick={() => { setApprovalOpen(false); setApprovalError(''); }}>Cancel</Button>
                </div>
              </form>
            ) : (
              <div className="ri-approval-actions">
                <p className="ri-muted">The workflow waits for your words before it can start.</p>
                <Button variant="primary" disabled={busy} onClick={() => { setApprovalOpen(true); setApprovalNote(''); }}>
                  Approve this change
                </Button>
              </div>
            ) : null}
            {approvalNote ? <p role="status" className="ri-approve-note">{approvalNote}</p> : null}
          </div>
        ) : null}
      </section> : null}

      {relations.length ? (
        <section className="ri-section">
          <h3>Relations</h3>
          {relations.map(([rel, values]) => (
            <div className="ri-relation" key={rel}>
              <b>{rel}</b>
              <span>
                {strings(values).map((target, index) => (
                  <button type="button" key={target} className="ri-link" title={target} onClick={() => openDoc(target)}>
                    {text(byId.get(target)?.title, target)}{index < strings(values).length - 1 ? ', ' : ''}
                  </button>
                ))}
              </span>
            </div>
          ))}
        </section>
      ) : null}

      {item && Object.keys(object(item.fields)).length ? (
        <section className="ri-section">
          <h3>Fields</h3>
          <div className="ri-fields">
            {Object.entries(object(item.fields)).map(([key, value]) => (
              <div className="ri-field" key={key}>
                <span>{key}</span>
                <b>{fieldValue(item, key) || text(value)}</b>
              </div>
            ))}
          </div>
        </section>
      ) : null}

      <section className="ri-section ri-body">
        {recordKind ? (
          <>
            {error ? (
              <div className="alert" role="alert">
                <span>{error}</span>
                {retry ? <Button onClick={retry}>Try again</Button> : null}
              </div>
            ) : null}
            {loading ? <DocumentSkeleton label="Loading the record" /> : null}
            {!loading && doc.body ? <Markdown>{String(doc.body)}</Markdown> : null}
            {!loading && !doc.body ? <p className="faint">This record has no body.</p> : null}
          </>
        ) : (
          <DocumentContent id={id} data={document} loading={loading} error={error} retry={retry} openDoc={openDoc} />
        )}
      </section>

      {rows(document.history).length ? (
        <section className="ri-section">
          <h3>History</h3>
          <div className="ri-history">
            {rows(document.history).map((entry) => (
              <div className="ri-history-row" key={text(entry.slug, `${text(entry.kind)}:${text(entry.at)}`)}>
                <b>{text(entry.kind, 'record')}</b>
                <span>{text(entry.at)}</span>
                <code>{text(entry.slug)}</code>
              </div>
            ))}
          </div>
        </section>
      ) : null}

      {stepApproval && loopLane && read ? (
        <LoopApproval
          lane={loopLane}
          mutate={mutate}
          onClose={() => setStepApproval(false)}
          onRecorded={() => { setLoopReload((value) => value + 1); void refresh?.(); }}
        />
      ) : null}

      {item ? <footer className="ri-foot">
        <StatusGlyph status={status} statuses={workflow ? workflowStatuses(snapshot, workflow) : []} category={category} size={12} />
        <span>{workflow ? `workflow ${workflow}` : 'no workflow'}</span>
        <span className="sp" />
        <span className="faint">Agents do the work. Approvals are recorded here.</span>
      </footer> : null}
    </div>
  );
}
