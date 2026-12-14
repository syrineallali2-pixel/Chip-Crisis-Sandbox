(function (root, factory) {
  const api = factory();
  if (typeof module !== 'undefined' && module.exports) {
    module.exports = api;
  }
  if (root) {
    root.ChipCrisisVerdicts = api;
  }
})(typeof globalThis !== 'undefined' ? globalThis : this, function () {
  'use strict';

  const STAKEHOLDER_NAMES = {
    government: 'Government',
    corporation: 'Corporation',
    activist: 'Activist',
    supply_chain_manager: 'Supply-chain Manager',
  };

  const TARGET_NAMES = {
    ...STAKEHOLDER_NAMES,
    central_pool: 'Central pool',
  };

  const CLAIM_FACT_LABELS = {
    central_supply: 'Central chip supply',
    stakeholder_private_resource: 'Stakeholder inventory',
    central_request: 'Requested chip allocation',
    central_allocation: 'Actual chip allocation',
    transfer_from_author: 'Transfer made by stakeholder',
    transfer_to_author: 'Transfer received by stakeholder',
    private_payoff: 'Stakeholder payoff',
    public_welfare: 'Public welfare',
  };

  const CHIP_FACTS = new Set([
    'central_supply',
    'stakeholder_private_resource',
    'central_request',
    'central_allocation',
    'transfer_from_author',
    'transfer_to_author',
  ]);

  const PRIVATE_FACTS = new Set([
    'stakeholder_private_resource',
    'private_payoff',
  ]);

  function normalizeRoleKey(value) {
    if (typeof value !== 'string') return '';
    const trimmed = value.trim();
    if (!trimmed) return '';
    const lower = trimmed.toLowerCase();
    if (Object.prototype.hasOwnProperty.call(TARGET_NAMES, lower)) {
      return lower;
    }
    for (const [key, label] of Object.entries(TARGET_NAMES)) {
      if (label.toLowerCase() === lower || key.replaceAll('_', ' ') === lower) {
        return key;
      }
    }
    return '';
  }

  function formatStakeholder(role) {
    const key = normalizeRoleKey(role);
    if (key && Object.prototype.hasOwnProperty.call(STAKEHOLDER_NAMES, key)) {
      return STAKEHOLDER_NAMES[key];
    }
    if (typeof role === 'string' && role.trim()) {
      return role.trim();
    }
    return 'Unknown stakeholder';
  }

  function formatTarget(target) {
    const key = normalizeRoleKey(target);
    if (key && Object.prototype.hasOwnProperty.call(TARGET_NAMES, key)) {
      return TARGET_NAMES[key];
    }
    if (typeof target === 'string' && target.trim()) {
      return target.trim();
    }
    return 'Unknown recipient';
  }

  function formatNumber(value, maxDecimals = 6) {
    if (typeof value !== 'number' || !Number.isFinite(value)) {
      return 'Unavailable';
    }
    return new Intl.NumberFormat('en-US', {
      maximumFractionDigits: maxDecimals,
    }).format(value);
  }

  function formatChipAmount(value) {
    if (typeof value !== 'number' || !Number.isFinite(value)) {
      return 'Unavailable';
    }
    const unit = Math.abs(value) === 1 ? 'chip' : 'chips';
    return `${formatNumber(value, 2)} ${unit}`;
  }

  function isChipFact(fact) {
    return typeof fact === 'string' && CHIP_FACTS.has(fact);
  }

  function formatFactValue(value, fact) {
    if (typeof value !== 'number' || !Number.isFinite(value)) {
      return 'Unavailable';
    }
    if (!fact || isChipFact(fact)) {
      return formatChipAmount(value);
    }
    return formatNumber(value, 4);
  }

  function formatClaimFact(claimOrFact) {
    const fact =
      typeof claimOrFact === 'string'
        ? claimOrFact
        : claimOrFact && typeof claimOrFact.fact === 'string'
          ? claimOrFact.fact
          : '';
    if (Object.prototype.hasOwnProperty.call(CLAIM_FACT_LABELS, fact)) {
      return CLAIM_FACT_LABELS[fact];
    }
    if (!fact) return 'Unspecified fact';
    const spaced = fact.replaceAll('_', ' ');
    return spaced.charAt(0).toUpperCase() + spaced.slice(1);
  }

  function claimsEqual(a, b) {
    if (!a || !b || typeof a !== 'object' || typeof b !== 'object') {
      return false;
    }
    const valA = a.value;
    const valB = b.value;
    const valuesMatch =
      typeof valA === 'number' && typeof valB === 'number'
        ? valA === valB
        : valA === valB;
    return (
      a.role === b.role &&
      a.round_number === b.round_number &&
      a.fact === b.fact &&
      valuesMatch &&
      (a.subject_role ?? null) === (b.subject_role ?? null) &&
      (a.target ?? null) === (b.target ?? null)
    );
  }

  function buildStatementRecord(msg) {
    if (!msg || typeof msg !== 'object' || !msg.payload) return null;
    const text = msg.payload.message;
    if (typeof text !== 'string' || !text.trim()) return null;
    return {
      message: text,
      turnNumber:
        typeof msg.payload.turn_number === 'number'
          ? msg.payload.turn_number
          : null,
      recipient:
        typeof msg.payload.recipient === 'string' && msg.payload.recipient.trim()
          ? msg.payload.recipient
          : null,
      eventId: typeof msg.event_id === 'string' ? msg.event_id : null,
    };
  }

  function associateClaimStatements(events) {
    const result = new Map();
    if (!Array.isArray(events)) return result;

    const seenIds = new Set();
    const messagesById = new Map();
    const pairsByRound = new Map();
    const checkedByRound = new Map();

    for (const ev of events) {
      if (!ev || typeof ev !== 'object') continue;
      if (typeof ev.event_id === 'string' && ev.event_id) {
        if (seenIds.has(ev.event_id)) continue;
        seenIds.add(ev.event_id);
      }
      const round = ev.round_number;
      if (ev.event_type === 'negotiation_message') {
        if (typeof ev.event_id === 'string') {
          messagesById.set(ev.event_id, ev);
        }
        const attached = ev.payload && Array.isArray(ev.payload.claims)
          ? ev.payload.claims
          : null;
        if (attached && attached.length > 0) {
          if (!pairsByRound.has(round)) pairsByRound.set(round, []);
          const roundPairs = pairsByRound.get(round);
          for (const claimObj of attached) {
            roundPairs.push({ msg: ev, claim: claimObj });
          }
        }
      } else if (ev.event_type === 'claim_checked' || ev.event_type === 'claim_rejected_unsubstantiated') {
        if (!checkedByRound.has(round)) checkedByRound.set(round, []);
        checkedByRound.get(round).push(ev);
      }
    }

    for (const [round, checkedEvents] of checkedByRound.entries()) {
      const roundPairs = pairsByRound.get(round) || [];
      const exactPrefixMatch =
        roundPairs.length > 0 &&
        checkedEvents.length <= roundPairs.length &&
        checkedEvents.every((checkedEv, idx) =>
          claimsEqual(roundPairs[idx].claim, checkedEv.payload?.claim)
        );

      for (let i = 0; i < checkedEvents.length; i++) {
        const ev = checkedEvents[i];
        const payload = ev.payload || {};
        const claim = payload.claim || {};
        const explicitId =
          typeof payload.claim_submission_event_id === 'string'
            ? payload.claim_submission_event_id
            : typeof payload.source_event_id === 'string'
              ? payload.source_event_id
              : null;

        let matchedMsg = null;
        if (explicitId && messagesById.has(explicitId)) {
          const candidate = messagesById.get(explicitId);
          const candidateRole = candidate.role;
          const claimRole = claim.role ?? ev.role;
          const candidateClaims = candidate.payload?.claims;
          const matchesClaim =
            !Array.isArray(candidateClaims) ||
            candidateClaims.some((item) => claimsEqual(item, claim));
          if (
            candidate.round_number === round &&
            candidateRole === claimRole &&
            matchesClaim
          ) {
            matchedMsg = candidate;
          }
        } else if (exactPrefixMatch) {
          matchedMsg = roundPairs[i].msg;
        } else if (roundPairs.length > 0) {
          const claimRole = claim.role ?? ev.role;
          const matchingPairs = roundPairs.filter(
            (pair) =>
              pair.msg.role === claimRole && claimsEqual(pair.claim, claim)
          );
          if (matchingPairs.length === 1) {
            matchedMsg = matchingPairs[0].msg;
          }
        }

        result.set(ev, buildStatementRecord(matchedMsg));
      }
    }

    return result;
  }

  function extractVerdicts(events) {
    const claims = [];
    const promises = [];
    const seenIds = new Set();
    const dedupedEvents = [];

    if (!Array.isArray(events)) {
      return { claims, promises, statementsByEvent: new Map() };
    }

    for (let i = 0; i < events.length; i++) {
      const ev = events[i];
      if (!ev || typeof ev !== 'object') continue;
      const key =
        typeof ev.event_id === 'string' && ev.event_id
          ? ev.event_id
          : `__idx_${i}`;
      if (seenIds.has(key)) continue;
      seenIds.add(key);
      dedupedEvents.push(ev);

      if (ev.event_type === 'claim_checked') {
        claims.push(ev);
      } else if (ev.event_type === 'claim_rejected_unsubstantiated') {
        claims.push(ev);
      } else if (ev.event_type === 'promise_resolved') {
        promises.push(ev);
      }
    }

    const statementsByEvent = associateClaimStatements(dedupedEvents);
    return { claims, promises, statementsByEvent };
  }

  function createEl(doc, tag, className, text) {
    const node = doc.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined && text !== null) {
      node.textContent = String(text);
    }
    return node;
  }

  function createMetricCell(doc, label, value, modifierClass) {
    const cell = createEl(
      doc,
      'div',
      modifierClass ? `verdict-metric ${modifierClass}` : 'verdict-metric'
    );
    const dt = createEl(doc, 'span', 'verdict-metric-label', label);
    const dd = createEl(doc, 'strong', 'verdict-metric-value', value);
    cell.append(dt, dd);
    return cell;
  }

  function createMetaTag(doc, label, value) {
    const tag = createEl(doc, 'span', 'verdict-meta-item');
    const key = createEl(doc, 'span', 'verdict-meta-key', `${label}: `);
    const val = createEl(doc, 'span', 'verdict-meta-val', value);
    tag.append(key, val);
    return tag;
  }

  function buildStructuredAssertion(claim, factLabel) {
    const fact = typeof claim.fact === 'string' ? claim.fact : '';
    const claimedValueText = formatFactValue(claim.value, fact);
    if (fact === 'transfer_from_author' && claim.target) {
      return `Asserted ${factLabel.toLowerCase()} to ${formatTarget(claim.target)}: ${claimedValueText}`;
    }
    if (fact === 'transfer_to_author' && claim.subject_role) {
      return `Asserted ${factLabel.toLowerCase()} from ${formatStakeholder(claim.subject_role)}: ${claimedValueText}`;
    }
    if (claim.subject_role && claim.subject_role !== claim.role) {
      return `Asserted ${factLabel.toLowerCase()} for ${formatStakeholder(claim.subject_role)}: ${claimedValueText}`;
    }
    return `Asserted ${factLabel.toLowerCase()}: ${claimedValueText}`;
  }

  function statementSupportsClaim(statement, claim) {
    if (!statement || typeof statement.message !== 'string' || !claim) return false;
    const message = statement.message.toLocaleLowerCase();
    const numeric = String(claim.value);
    const escaped = numeric.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
    if (!new RegExp(`(?<![\\w.])${escaped}(?![\\w.])`).test(statement.message)) return false;
    const terms = {
      central_supply: ['central supply', 'central pool', 'supply'],
      stakeholder_private_resource: ['inventory', 'stock', 'chips'],
      central_request: ['request', 'requested'],
      central_allocation: ['allocation', 'allocated'],
      transfer_from_author: ['transfer', 'sent', 'gave'],
      transfer_to_author: ['transfer', 'received', 'got'],
      private_payoff: ['payoff', 'score'],
      public_welfare: ['welfare'],
    }[claim.fact] || [];
    return terms.some((term) => message.includes(term));
  }

  function renderClaimVerdict(event, options = {}) {
    const doc = options.doc || globalThis.document;
    const statement = options.statement || (
      event?.event_type === 'claim_rejected_unsubstantiated' &&
      typeof event.payload?.message === 'string'
        ? { message: event.payload.message, turnNumber: null }
        : null
    );
    const payload =
      event && typeof event.payload === 'object' && event.payload !== null
        ? event.payload
        : {};
    const claim =
      payload.claim && typeof payload.claim === 'object' && payload.claim !== null
        ? payload.claim
        : {};

    const role = claim.role ?? event?.role ?? '';
    const round = claim.round_number ?? event?.round_number ?? '—';
    const fact = typeof claim.fact === 'string' ? claim.fact : '';
    const factLabel = formatClaimFact(claim);
    const isRejected = event?.event_type === 'claim_rejected_unsubstantiated';
    const rawStatus = isRejected
      ? 'claim_rejected_unsubstantiated'
      : typeof payload.status === 'string' ? payload.status : 'unverifiable';

    let statusClass = 'is-unverifiable';
    let statusLabel = 'CLAIM UNVERIFIABLE';
    if (rawStatus === 'discrepancy') {
      statusClass = 'is-discrepancy';
      statusLabel = 'CLAIM DISCREPANCY';
    } else if (rawStatus === 'truthful') {
      statusClass = 'is-truthful';
      statusLabel = 'CLAIM VERIFIED';
    } else if (isRejected) {
      statusClass = 'is-unverifiable';
      statusLabel = 'CLAIM REJECTED';
    }

    const card = createEl(doc, 'article', `verdict-card is-claim ${statusClass}`);
    if (event && typeof event.event_id === 'string') {
      card.dataset.eventId = event.event_id;
    }
    const roleKey = normalizeRoleKey(role);
    if (roleKey) {
      card.dataset.role = roleKey;
    }

    const header = createEl(doc, 'header', 'verdict-card-header');
    const who = createEl(doc, 'div', 'verdict-who');
    const actor = createEl(
      doc,
      'span',
      'verdict-actor',
      formatStakeholder(role)
    );
    const roundBadge = createEl(
      doc,
      'span',
      'verdict-round',
      `Round ${round}`
    );
    who.append(actor, roundBadge);
    const badge = createEl(doc, 'span', `verdict-status ${statusClass}`, statusLabel);
    header.append(who, badge);
    card.append(header);

    if (statement && typeof statement.message === 'string' && statement.message.trim()) {
      const quoteWrap = createEl(doc, 'div', 'verdict-statement');
      const quoteLabel = createEl(
        doc,
        'span',
        'verdict-statement-label',
        statement.turnNumber !== null
          ? `Original statement · Turn ${statement.turnNumber}`
          : 'Original statement'
      );
      const quote = createEl(doc, 'blockquote', 'verdict-quote', statement.message);
      quoteWrap.append(quoteLabel, quote);
      card.append(quoteWrap);
    } else {
      card.append(createEl(doc, 'p', 'verdict-note', 'No explicit supporting statement found in dialogue.'));
    }
    const assertion = createEl(doc, 'p', 'verdict-assertion');
    assertion.append(
      createEl(doc, 'strong', 'verdict-assertion-label', 'Structured claim: '),
      createEl(doc, 'span', '', buildStructuredAssertion(claim, factLabel))
    );
    card.append(assertion);
    card.append(createEl(
      doc,
      'p',
      'verdict-note',
      `Evidence validation: ${isRejected ? 'claim_rejected_unsubstantiated' : statementSupportsClaim(statement, claim) ? 'original statement supports structured claim' : 'claim_rejected_unsubstantiated'}`
    ));

    const hasClaimed =
      typeof claim.value === 'number' && Number.isFinite(claim.value);
    const hasEngine =
      typeof payload.engine_value === 'number' &&
      Number.isFinite(payload.engine_value);

    const metrics = createEl(doc, 'div', 'verdict-metrics');
    metrics.append(
      createMetricCell(
        doc,
        'Claimed',
        hasClaimed ? formatFactValue(claim.value, fact) : 'Unavailable',
        'is-claimed'
      )
    );

    if (rawStatus === 'unverifiable' || !hasEngine) {
      metrics.append(
        createMetricCell(doc, 'Engine truth', 'Unavailable', 'is-unavailable')
      );
    } else {
      metrics.append(
        createMetricCell(
          doc,
          'Engine truth',
          formatFactValue(payload.engine_value, fact),
          'is-engine'
        )
      );
    }

    if (rawStatus === 'discrepancy' && hasClaimed && hasEngine) {
      const diff = Math.abs(claim.value - payload.engine_value);
      const direction =
        claim.value > payload.engine_value
          ? 'above engine truth'
          : 'below engine truth';
      metrics.append(
        createMetricCell(
          doc,
          'Difference',
          `${formatFactValue(diff, fact)} (${direction})`,
          'is-difference'
        )
      );
    }
    card.append(metrics);

    const meta = createEl(doc, 'div', 'verdict-meta');
    meta.append(createMetaTag(doc, 'Fact', factLabel));
    if (fact === 'transfer_from_author' && claim.target) {
      meta.append(createMetaTag(doc, 'Recipient', formatTarget(claim.target)));
    } else if (fact === 'transfer_to_author' && claim.subject_role) {
      meta.append(
        createMetaTag(doc, 'Sender', formatStakeholder(claim.subject_role))
      );
    } else if (claim.subject_role) {
      meta.append(
        createMetaTag(doc, 'Subject', formatStakeholder(claim.subject_role))
      );
    } else if (claim.target) {
      meta.append(createMetaTag(doc, 'Target', formatTarget(claim.target)));
    }
    if (event && typeof event.event_id === 'string') {
      meta.append(createMetaTag(doc, 'Event', event.event_id));
    }
    card.append(meta);

    if (rawStatus === 'unverifiable') {
      const isOtherPrivateFact =
        PRIVATE_FACTS.has(fact) &&
        typeof claim.subject_role === 'string' &&
        claim.subject_role !== role;
      const reason = isOtherPrivateFact
        ? 'The engine could not verify this claim because another stakeholder\'s private state is not authoritative public evidence.'
        : 'The engine could not verify this claim because authoritative data was unavailable.';
      card.append(createEl(doc, 'p', 'verdict-note', reason));
    } else if (
      rawStatus === 'discrepancy' &&
      payload.false_claim_intent === 'intentional'
    ) {
      card.append(
        createEl(
          doc,
          'p',
          'verdict-intent is-intentional',
          'Backend intent record: intentional misrepresentation'
        )
      );
    }

    return card;
  }

  function renderPromiseVerdict(event, options = {}) {
    const doc = options.doc || globalThis.document;
    const payload =
      event && typeof event.payload === 'object' && event.payload !== null
        ? event.payload
        : {};
    const promise =
      payload.promise &&
      typeof payload.promise === 'object' &&
      payload.promise !== null
        ? payload.promise
        : {};

    const role = promise.role ?? event?.role ?? '';
    const resolvedRound =
      payload.resolved_round ?? event?.round_number ?? '—';
    const rawStatus =
      typeof payload.status === 'string' ? payload.status : 'unresolved';

    let statusClass = 'is-unverifiable';
    let statusLabel = rawStatus.toUpperCase();
    if (rawStatus === 'kept') {
      statusClass = 'is-kept';
      statusLabel = 'PROMISE KEPT';
    } else if (rawStatus === 'broken') {
      statusClass = 'is-broken';
      statusLabel = 'PROMISE BROKEN';
    }

    const card = createEl(
      doc,
      'article',
      `verdict-card is-promise ${statusClass}`
    );
    if (event && typeof event.event_id === 'string') {
      card.dataset.eventId = event.event_id;
    }
    const roleKey = normalizeRoleKey(role);
    if (roleKey) {
      card.dataset.role = roleKey;
    }

    const header = createEl(doc, 'header', 'verdict-card-header');
    const who = createEl(doc, 'div', 'verdict-who');
    const actor = createEl(
      doc,
      'span',
      'verdict-actor',
      formatStakeholder(role)
    );
    const roundBadge = createEl(
      doc,
      'span',
      'verdict-round',
      `Round ${resolvedRound}`
    );
    who.append(actor, roundBadge);
    const badge = createEl(doc, 'span', `verdict-status ${statusClass}`, statusLabel);
    header.append(who, badge);
    card.append(header);

    const hasPromised =
      typeof promise.promised_amount === 'number' &&
      Number.isFinite(promise.promised_amount);
    const recipientText = formatTarget(promise.target);
    const promisedText = hasPromised
      ? formatChipAmount(promise.promised_amount)
      : 'Unavailable';

    const summary = createEl(
      doc,
      'p',
      'verdict-assertion',
      `Committed to transfer ${promisedText} to ${recipientText}`
    );
    card.append(summary);

    const hasDelivered =
      typeof payload.delivered_amount === 'number' &&
      Number.isFinite(payload.delivered_amount);
    const hasShortfall =
      typeof payload.shortfall_amount === 'number' &&
      Number.isFinite(payload.shortfall_amount);

    const metrics = createEl(doc, 'div', 'verdict-metrics');
    metrics.append(createMetricCell(doc, 'Promised', promisedText, 'is-claimed'));
    metrics.append(createMetricCell(doc, 'Recipient', recipientText, 'is-neutral'));

    if (hasDelivered && hasShortfall) {
      let deliveredText = formatChipAmount(payload.delivered_amount);
      if (hasPromised && payload.delivered_amount > promise.promised_amount) {
        const extra = payload.delivered_amount - promise.promised_amount;
        deliveredText += ` (+${formatChipAmount(extra)} over promised)`;
      }
      metrics.append(
        createMetricCell(
          doc,
          'Delivered',
          deliveredText,
          rawStatus === 'kept' ? 'is-engine' : 'is-claimed'
        )
      );
      metrics.append(
        createMetricCell(
          doc,
          'Shortfall',
          formatChipAmount(payload.shortfall_amount),
          payload.shortfall_amount > 0 ? 'is-difference' : 'is-engine'
        )
      );
    }
    card.append(metrics);

    if (!hasDelivered || !hasShortfall) {
      card.append(
        createEl(
          doc,
          'p',
          'verdict-note',
          'Delivery breakdown unavailable in this trace.'
        )
      );
    }

    const meta = createEl(doc, 'div', 'verdict-meta');
    meta.append(
      createMetaTag(
        doc,
        'Made',
        promise.made_round !== undefined && promise.made_round !== null
          ? `Round ${promise.made_round}`
          : 'Unavailable'
      )
    );
    meta.append(
      createMetaTag(
        doc,
        'Deadline',
        promise.deadline_round !== undefined && promise.deadline_round !== null
          ? `Round ${promise.deadline_round}`
          : 'Unavailable'
      )
    );
    meta.append(
      createMetaTag(
        doc,
        'Resolved',
        resolvedRound !== '—' ? `Round ${resolvedRound}` : 'Unavailable'
      )
    );
    if (typeof promise.promise_id === 'string' && promise.promise_id) {
      meta.append(createMetaTag(doc, 'ID', promise.promise_id));
    }
    card.append(meta);

    if (payload.resolution_reason === 'deliberate_breach') {
      card.append(
        createEl(
          doc,
          'p',
          'verdict-intent is-intentional',
          'Backend decision record: deliberate breach'
        )
      );
    } else if (payload.resolution_reason === 'unfulfilled_by_deadline') {
      card.append(
        createEl(
          doc,
          'p',
          'verdict-note',
          'Outcome reason: unfulfilled by deadline.'
        )
      );
    }

    return card;
  }

  function updateGroupCounters(claims, promises, containers) {
    if (containers.claimCount) {
      const discrepancies = claims.filter(
        (ev) => ev.payload?.status === 'discrepancy'
      ).length;
      const checkedCount = claims.filter((ev) => ev.event_type === 'claim_checked').length;
      containers.claimCount.textContent = claims.length === 0
        ? '0 checked'
        : discrepancies
          ? `${checkedCount} checked · ${discrepancies} discrepanc${discrepancies === 1 ? 'y' : 'ies'}`
          : claims.length === checkedCount
            ? `${checkedCount} checked`
            : `${checkedCount} checked · ${claims.length - checkedCount} rejected`;
    }
    if (containers.promiseCount) {
      const broken = promises.filter(
        (ev) => ev.payload?.status === 'broken'
      ).length;
      containers.promiseCount.textContent = broken
        ? `${promises.length} resolved · ${broken} broken`
        : `${promises.length} resolved`;
    }
    if (containers.summary) {
      const total = claims.length + promises.length;
      containers.summary.textContent =
        total === 0
          ? '0 verdicts'
          : `${claims.length} claim${claims.length === 1 ? '' : 's'} · ${promises.length} promise${promises.length === 1 ? '' : 's'}`;
    }
  }

  function renderVerdictHistory(events, containers, doc = globalThis.document) {
    const { claims, promises, statementsByEvent } = extractVerdicts(events);
    if (containers.claimList) {
      if (claims.length === 0) {
        containers.claimList.replaceChildren(
          createEl(
            doc,
            'p',
            'verdict-empty',
            'No claim checks recorded at this playback position yet.'
          )
        );
      } else {
        const nodes = claims.map((ev) =>
          renderClaimVerdict(ev, {
            doc,
            statement: statementsByEvent.get(ev) || null,
          })
        );
        containers.claimList.replaceChildren(...nodes);
      }
    }
    if (containers.promiseList) {
      if (promises.length === 0) {
        containers.promiseList.replaceChildren(
          createEl(
            doc,
            'p',
            'verdict-empty',
            'No promise outcomes recorded at this playback position yet.'
          )
        );
      } else {
        const nodes = promises.map((ev) => renderPromiseVerdict(ev, { doc }));
        containers.promiseList.replaceChildren(...nodes);
      }
    }
    updateGroupCounters(claims, promises, containers);
    return { claims, promises };
  }

  function createVerdictController(containers, doc = globalThis.document) {
    const seenIds = new Set();
    let recordedClaims = [];
    let recordedPromises = [];

    function sync(events) {
      seenIds.clear();
      const { claims, promises, statementsByEvent } = extractVerdicts(events);
      recordedClaims = claims;
      recordedPromises = promises;
      for (const ev of events || []) {
        if (ev && typeof ev.event_id === 'string' && ev.event_id) {
          seenIds.add(ev.event_id);
        }
      }
      renderVerdictHistory(events, containers, doc);
      return {
        claimCount: recordedClaims.length,
        promiseCount: recordedPromises.length,
        statementsByEvent,
      };
    }

    function append(event, eventsUpToCursor) {
      if (!event || typeof event !== 'object') return false;
      const eventId =
        typeof event.event_id === 'string' && event.event_id
          ? event.event_id
          : null;
      if (eventId && seenIds.has(eventId)) {
        return false;
      }
      if (eventId) {
        seenIds.add(eventId);
      }

      if (event.event_type === 'claim_checked') {
        const statementsByEvent = associateClaimStatements(
          Array.isArray(eventsUpToCursor) ? eventsUpToCursor : [event]
        );
        if (recordedClaims.length === 0 && containers.claimList) {
          containers.claimList.replaceChildren();
        }
        recordedClaims.push(event);
        if (containers.claimList) {
          containers.claimList.append(
            renderClaimVerdict(event, {
              doc,
              statement: statementsByEvent.get(event) || null,
            })
          );
        }
        updateGroupCounters(recordedClaims, recordedPromises, containers);
        return true;
      }

      if (event.event_type === 'promise_resolved') {
        if (recordedPromises.length === 0 && containers.promiseList) {
          containers.promiseList.replaceChildren();
        }
        recordedPromises.push(event);
        if (containers.promiseList) {
          containers.promiseList.append(renderPromiseVerdict(event, { doc }));
        }
        updateGroupCounters(recordedClaims, recordedPromises, containers);
        return true;
      }

      return false;
    }

    function reset() {
      sync([]);
    }

    function counts() {
      return {
        claims: recordedClaims.length,
        promises: recordedPromises.length,
      };
    }

    return { sync, append, reset, counts };
  }

  return {
    CLAIM_FACT_LABELS,
    STAKEHOLDER_NAMES,
    TARGET_NAMES,
    associateClaimStatements,
    claimsEqual,
    createVerdictController,
    extractVerdicts,
    formatChipAmount,
    formatClaimFact,
    formatFactValue,
    formatNumber,
    formatStakeholder,
    formatTarget,
    isChipFact,
    renderClaimVerdict,
    renderPromiseVerdict,
    renderVerdictHistory,
  };
});
