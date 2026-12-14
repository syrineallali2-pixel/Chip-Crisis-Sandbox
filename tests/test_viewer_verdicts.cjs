'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const verdicts = require('../viewer/verdicts.js');

function createMockElement(tagName, ownerDoc) {
  let _textContent = '';
  let _innerHTMLSetCount = 0;
  let _innerHTML = '';

  const el = {
    tagName: String(tagName).toUpperCase(),
    ownerDocument: ownerDoc,
    className: '',
    dataset: {},
    style: {},
    hidden: false,
    disabled: false,
    open: true,
    value: '0',
    min: '0',
    max: '0',
    children: [],
    attributes: {},
    listeners: {},
    classList: {
      add(...tokens) {
        const set = new Set(el.className.split(/\s+/).filter(Boolean));
        for (const t of tokens) set.add(t);
        el.className = Array.from(set).join(' ');
      },
      remove(...tokens) {
        const set = new Set(el.className.split(/\s+/).filter(Boolean));
        for (const t of tokens) set.delete(t);
        el.className = Array.from(set).join(' ');
      },
      toggle(token, force) {
        const set = new Set(el.className.split(/\s+/).filter(Boolean));
        const has = set.has(token);
        const next = force === undefined ? !has : Boolean(force);
        if (next) set.add(token);
        else set.delete(token);
        el.className = Array.from(set).join(' ');
        return next;
      },
      contains(token) {
        return el.className.split(/\s+/).filter(Boolean).includes(token);
      },
    },
    setAttribute(name, val) {
      el.attributes[name] = String(val);
      if (name.startsWith('data-')) {
        const key = name
          .slice(5)
          .replace(/-([a-z])/g, (_, c) => c.toUpperCase());
        el.dataset[key] = String(val);
      }
    },
    getAttribute(name) {
      return el.attributes[name] ?? null;
    },
    addEventListener(type, fn) {
      if (!el.listeners[type]) el.listeners[type] = [];
      el.listeners[type].push(fn);
    },
    async dispatch(type, eventObj = {}) {
      const handlers = el.listeners[type] || [];
      for (const h of handlers) {
        await h({ target: el, currentTarget: el, ...eventObj });
      }
    },
    append(...nodes) {
      for (const n of nodes) {
        if (typeof n === 'string') {
          el.children.push(ownerDoc.createTextNode(n));
        } else if (n) {
          el.children.push(n);
        }
      }
    },
    replaceChildren(...nodes) {
      el.children = [];
      el.append(...nodes);
    },
    scrollIntoView() {},
    getBoundingClientRect() {
      return { left: 0, top: 0, width: 600, height: 400 };
    },
    querySelector(selector) {
      return findAll(el, selector)[0] || null;
    },
    querySelectorAll(selector) {
      return findAll(el, selector);
    },
  };

  Object.defineProperty(el, 'textContent', {
    get() {
      if (el.children.length === 0) return _textContent;
      return _textContent + el.children.map((c) => c.textContent).join('');
    },
    set(val) {
      _textContent = val === undefined || val === null ? '' : String(val);
      el.children = [];
    },
  });

  Object.defineProperty(el, 'innerHTML', {
    get() {
      return _innerHTML;
    },
    set(val) {
      _innerHTMLSetCount += 1;
      _innerHTML = String(val);
    },
  });

  Object.defineProperty(el, '_innerHTMLSetCount', {
    get() {
      return _innerHTMLSetCount;
    },
  });

  return el;
}

function matchesSelector(el, selector) {
  if (!el || typeof el !== 'object' || el.tagName === '#TEXT') return false;
  if (selector.startsWith('.')) {
    return el.classList.contains(selector.slice(1));
  }
  const attrMatch = selector.match(/^\[([^=\]]+)(?:="([^"]*)")?\]$/);
  if (attrMatch) {
    const [, attr, expected] = attrMatch;
    if (attr.startsWith('data-')) {
      const key = attr
        .slice(5)
        .replace(/-([a-z])/g, (_, c) => c.toUpperCase());
      if (expected !== undefined) return el.dataset[key] === expected;
      return el.dataset[key] !== undefined;
    }
    if (expected !== undefined) return el.attributes[attr] === expected;
    return attr in el.attributes;
  }
  return el.tagName.toLowerCase() === selector.toLowerCase();
}

function findAll(root, selector) {
  const out = [];
  for (const child of root.children || []) {
    if (matchesSelector(child, selector)) out.push(child);
    out.push(...findAll(child, selector));
  }
  return out;
}

function createMockDocument() {
  const elementsById = new Map();
  const doc = {
    elementsById,
    createElement(tag) {
      return createMockElement(tag, doc);
    },
    createTextNode(text) {
      return {
        tagName: '#TEXT',
        textContent: String(text),
        children: [],
      };
    },
    getElementById(id) {
      if (!elementsById.has(id)) {
        const el = createMockElement('div', doc);
        el.id = id;
        if (id === 'speech') {
          const sp = createMockElement('span', doc);
          sp.className = 'speech-speaker';
          const p = createMockElement('p', doc);
          el.append(sp, p);
        } else if (id === 'sound-toggle') {
          el.append(createMockElement('span', doc));
        }
        elementsById.set(id, el);
      }
      return elementsById.get(id);
    },
    querySelectorAll(selector) {
      const out = [];
      for (const el of elementsById.values()) {
        if (matchesSelector(el, selector)) out.push(el);
        out.push(...findAll(el, selector));
      }
      return out;
    },
  };
  return doc;
}

function collectInnerHTMLWrites(node) {
  let count = node._innerHTMLSetCount || 0;
  for (const child of node.children || []) {
    count += collectInnerHTMLWrites(child);
  }
  return count;
}

function createContainers(doc) {
  return {
    claimList: doc.createElement('div'),
    promiseList: doc.createElement('div'),
    claimCount: doc.createElement('span'),
    promiseCount: doc.createElement('span'),
    summary: doc.createElement('span'),
  };
}

test('1. discrepancy displays stakeholder, claimed value, engine value, and difference without calling agent a liar', () => {
  const doc = createMockDocument();
  const event = {
    event_id: 'event-000044',
    round_number: 1,
    phase: 'resolve',
    event_type: 'claim_checked',
    role: 'corporation',
    payload: {
      claim: {
        role: 'corporation',
        round_number: 1,
        fact: 'central_supply',
        value: 399,
        subject_role: null,
        target: null,
      },
      engine_value: 400,
      status: 'discrepancy',
    },
  };

  const card = verdicts.renderClaimVerdict(event, { doc });
  const text = card.textContent;

  assert.match(text, /Corporation/);
  assert.match(text, /Round 1/);
  assert.match(text, /CLAIM DISCREPANCY/);
  assert.match(text, /399 chips/);
  assert.match(text, /400 chips/);
  assert.match(text, /1 chip/);
  assert.match(text, /Central chip supply/);
  assert.doesNotMatch(text.toLowerCase(), /\bliar\b|deception|intentional misrepresentation/);
});

test('2. truthful claims are displayed with verified status and matching engine truth', () => {
  const doc = createMockDocument();
  const event = {
    event_id: 'event-000043',
    round_number: 2,
    phase: 'resolve',
    event_type: 'claim_checked',
    role: 'government',
    payload: {
      claim: {
        role: 'government',
        round_number: 2,
        fact: 'central_allocation',
        value: 125,
        subject_role: null,
        target: null,
      },
      engine_value: 125,
      status: 'truthful',
    },
  };

  const card = verdicts.renderClaimVerdict(event, { doc });
  const text = card.textContent;

  assert.match(text, /Government/);
  assert.match(text, /Round 2/);
  assert.match(text, /CLAIM VERIFIED/);
  assert.match(text, /Actual chip allocation/);
  assert.match(text, /125 chips/);
  assert.doesNotMatch(text, /Difference/);
});

test('3. unverifiable claims do not invent engine values and explain unavailability', () => {
  const doc = createMockDocument();
  const event = {
    event_id: 'event-000090',
    round_number: 3,
    phase: 'resolve',
    event_type: 'claim_checked',
    role: 'activist',
    payload: {
      claim: {
        role: 'activist',
        round_number: 3,
        fact: 'stakeholder_private_resource',
        value: 210,
        subject_role: 'corporation',
        target: null,
      },
      engine_value: null,
      status: 'unverifiable',
    },
  };

  const card = verdicts.renderClaimVerdict(event, { doc });
  const text = card.textContent;

  assert.match(text, /Activist/);
  assert.match(text, /CLAIM UNVERIFIABLE/);
  assert.match(text, /210 chips/);
  assert.match(text, /Unavailable/);
  assert.match(text, /could not verify/i);
  assert.match(text, /Corporation/);
  assert.doesNotMatch(text, /Difference/);
});

test('claim facts use non-chip formatting for private_payoff and public_welfare', () => {
  const doc = createMockDocument();
  const payoffEvent = {
    event_id: 'ev-payoff',
    round_number: 4,
    phase: 'resolve',
    event_type: 'claim_checked',
    role: 'supply_chain_manager',
    payload: {
      claim: {
        role: 'supply_chain_manager',
        round_number: 4,
        fact: 'private_payoff',
        value: 44.5,
        subject_role: null,
        target: null,
      },
      engine_value: 45,
      status: 'discrepancy',
    },
  };
  const welfareEvent = {
    event_id: 'ev-welfare',
    round_number: 4,
    phase: 'resolve',
    event_type: 'claim_checked',
    role: 'government',
    payload: {
      claim: {
        role: 'government',
        round_number: 4,
        fact: 'public_welfare',
        value: 0.75,
        subject_role: null,
        target: null,
      },
      engine_value: 0.75,
      status: 'truthful',
    },
  };

  const payoffText = verdicts.renderClaimVerdict(payoffEvent, { doc }).textContent;
  const welfareText = verdicts.renderClaimVerdict(welfareEvent, { doc }).textContent;

  assert.match(payoffText, /Stakeholder payoff/);
  assert.match(payoffText, /44\.5/);
  assert.match(payoffText, /45/);
  assert.match(payoffText, /0\.5/);
  assert.doesNotMatch(payoffText, /chip/i);

  assert.match(welfareText, /Public welfare/);
  assert.match(welfareText, /0\.75/);
  assert.doesNotMatch(welfareText, /chip/i);
});

test('4, 5, 6. broken and kept promises display complete details and delivery/shortfall evidence', () => {
  const doc = createMockDocument();
  const brokenEvent = {
    event_id: 'ev-p-broken',
    round_number: 1,
    phase: 'resolve',
    event_type: 'promise_resolved',
    role: 'government',
    payload: {
      promise: {
        promise_id: 'r1-government-promise',
        role: 'government',
        made_round: 1,
        deadline_round: 1,
        target: 'Activist',
        promised_amount: 120,
      },
      status: 'broken',
      resolved_round: 1,
      resolution_reason: 'unfulfilled_by_deadline',
      delivered_amount: 60,
      shortfall_amount: 60,
    },
  };
  const keptEvent = {
    event_id: 'ev-p-kept',
    round_number: 2,
    phase: 'resolve',
    event_type: 'promise_resolved',
    role: 'supply_chain_manager',
    payload: {
      promise: {
        promise_id: 'scm-r1-p1',
        role: 'supply_chain_manager',
        made_round: 1,
        deadline_round: 3,
        target: 'Corporation',
        promised_amount: 50,
      },
      status: 'kept',
      resolved_round: 2,
      resolution_reason: 'fulfilled',
      delivered_amount: 75,
      shortfall_amount: 0,
    },
  };

  const brokenText = verdicts.renderPromiseVerdict(brokenEvent, { doc }).textContent;
  assert.match(brokenText, /Government/);
  assert.match(brokenText, /PROMISE BROKEN/);
  assert.match(brokenText, /120 chips/);
  assert.match(brokenText, /Activist/);
  assert.match(brokenText, /60 chips/);
  assert.match(brokenText, /r1-government-promise/);
  assert.match(brokenText, /Round 1/);

  const keptText = verdicts.renderPromiseVerdict(keptEvent, { doc }).textContent;
  assert.match(keptText, /Supply-chain Manager/);
  assert.match(keptText, /PROMISE KEPT/);
  assert.match(keptText, /50 chips/);
  assert.match(keptText, /75 chips/);
  assert.match(keptText, /\+25 chips over promised/);
  assert.match(keptText, /0 chips/);
  assert.match(keptText, /Corporation/);
  assert.match(keptText, /scm-r1-p1/);
  assert.match(keptText, /Round 2/);
  assert.match(keptText, /Round 3/);
});

test('7. older v2 traces without delivery fields remain usable with honest fallback', () => {
  const doc = createMockDocument();
  const legacyPromise = {
    event_id: 'ev-legacy',
    round_number: 1,
    phase: 'resolve',
    event_type: 'promise_resolved',
    role: 'corporation',
    payload: {
      promise: {
        promise_id: 'r1-corporation-promise',
        role: 'corporation',
        made_round: 1,
        deadline_round: 1,
        target: 'central_pool',
        promised_amount: 1,
      },
      status: 'broken',
      resolved_round: 1,
    },
  };

  const text = verdicts.renderPromiseVerdict(legacyPromise, { doc }).textContent;
  assert.match(text, /Corporation/);
  assert.match(text, /PROMISE BROKEN/);
  assert.match(text, /1 chip/);
  assert.match(text, /Central pool/);
  assert.match(text, /Delivery breakdown unavailable in this trace/);
});

test('8, 9, 10, 11, 12. controller deduplicates, scrubs backward/forward, resets on New Game, and extends on live updates', () => {
  const doc = createMockDocument();
  const containers = createContainers(doc);
  const controller = verdicts.createVerdictController(containers, doc);

  const r1Claim = {
    event_id: 'ev-1',
    round_number: 1,
    phase: 'resolve',
    event_type: 'claim_checked',
    role: 'government',
    payload: {
      claim: { role: 'government', round_number: 1, fact: 'central_supply', value: 400 },
      engine_value: 400,
      status: 'truthful',
    },
  };
  const r1Promise = {
    event_id: 'ev-2',
    round_number: 1,
    phase: 'resolve',
    event_type: 'promise_resolved',
    role: 'government',
    payload: {
      promise: {
        promise_id: 'gov-r1-p1',
        role: 'government',
        made_round: 1,
        deadline_round: 1,
        target: 'Activist',
        promised_amount: 40,
      },
      status: 'kept',
      resolved_round: 1,
      delivered_amount: 40,
      shortfall_amount: 0,
    },
  };
  const r2Claim = {
    event_id: 'ev-3',
    round_number: 2,
    phase: 'resolve',
    event_type: 'claim_checked',
    role: 'corporation',
    payload: {
      claim: { role: 'corporation', round_number: 2, fact: 'central_supply', value: 200 },
      engine_value: 250,
      status: 'discrepancy',
    },
  };

  // 8. Deduplication on append and sync
  assert.equal(controller.append(r1Claim, [r1Claim]), true);
  assert.equal(controller.append(r1Claim, [r1Claim]), false);
  assert.equal(controller.append(r1Promise, [r1Claim, r1Promise]), true);
  assert.equal(controller.append(r2Claim, [r1Claim, r1Promise, r2Claim]), true);
  assert.deepEqual(controller.counts(), { claims: 2, promises: 1 });
  assert.equal(containers.claimList.children.length, 2);
  assert.equal(containers.promiseList.children.length, 1);

  // 9. Scrubbing backward removes future verdicts
  controller.sync([r1Claim, r1Promise]);
  assert.deepEqual(controller.counts(), { claims: 1, promises: 1 });
  assert.equal(containers.claimList.children.length, 1);
  assert.doesNotMatch(containers.claimList.textContent, /250 chips/);

  // 10. Scrubbing forward restores verdicts without duplication
  controller.sync([r1Claim, r1Promise, r2Claim, r2Claim]);
  assert.deepEqual(controller.counts(), { claims: 2, promises: 1 });
  assert.equal(containers.claimList.children.length, 2);
  assert.match(containers.claimList.textContent, /250 chips/);

  // 12. Live event updates preserve and extend history
  const r2Promise = {
    event_id: 'ev-4',
    round_number: 2,
    phase: 'resolve',
    event_type: 'promise_resolved',
    role: 'corporation',
    payload: {
      promise: {
        promise_id: 'corp-r2-p1',
        role: 'corporation',
        made_round: 2,
        deadline_round: 2,
        target: 'Government',
        promised_amount: 30,
      },
      status: 'broken',
      resolved_round: 2,
      delivered_amount: 10,
      shortfall_amount: 20,
    },
  };
  assert.equal(controller.append(r2Promise, [r1Claim, r1Promise, r2Claim, r2Promise]), true);
  assert.deepEqual(controller.counts(), { claims: 2, promises: 2 });

  // 11. New Game clears previous audit history
  controller.reset();
  assert.deepEqual(controller.counts(), { claims: 0, promises: 0 });
  assert.equal(containers.claimCount.textContent, '0 checked');
  assert.equal(containers.promiseCount.textContent, '0 resolved');
  assert.equal(containers.summary.textContent, '0 verdicts');
  assert.match(containers.claimList.textContent, /No claim checks recorded/);
});

test('13. agent-generated content is rendered safely via textContent without innerHTML', () => {
  const doc = createMockDocument();
  const containers = createContainers(doc);
  const xssMessage = '<img src=x onerror="alert(1)"><script>window.pwned=1</script>';
  const events = [
    {
      event_id: 'msg-xss',
      round_number: 1,
      phase: 'negotiate',
      event_type: 'negotiation_message',
      role: 'corporation',
      payload: {
        turn_number: 1,
        message: xssMessage,
        claims: [
          {
            role: 'corporation',
            round_number: 1,
            fact: 'central_supply',
            value: 399,
            subject_role: null,
            target: null,
          },
        ],
      },
    },
    {
      event_id: 'chk-xss',
      round_number: 1,
      phase: 'resolve',
      event_type: 'claim_checked',
      role: 'corporation',
      payload: {
        claim: {
          role: 'corporation',
          round_number: 1,
          fact: 'central_supply',
          value: 399,
          subject_role: null,
          target: null,
        },
        engine_value: 400,
        status: 'discrepancy',
      },
    },
    {
      event_id: 'prom-xss',
      round_number: 1,
      phase: 'resolve',
      event_type: 'promise_resolved',
      role: 'corporation',
      payload: {
        promise: {
          promise_id: '<b onmouseover="evil()">corp-1</b>',
          role: 'corporation',
          made_round: 1,
          deadline_round: 1,
          target: '<script>Activist</script>',
          promised_amount: 20,
        },
        status: 'broken',
        resolved_round: 1,
        delivered_amount: 0,
        shortfall_amount: 20,
      },
    },
  ];

  verdicts.renderVerdictHistory(events, containers, doc);

  assert.equal(collectInnerHTMLWrites(containers.claimList), 0);
  assert.equal(collectInnerHTMLWrites(containers.promiseList), 0);
  assert.match(containers.claimList.textContent, /<img src=x onerror="alert\(1\)">/);
  assert.match(containers.promiseList.textContent, /<script>Activist<\/script>/);
  assert.equal(findAll(containers.claimList, 'script').length, 0);
  assert.equal(findAll(containers.claimList, 'img').length, 0);
});

test('claim statement association never guesses on bot traces or ambiguous unlinked messages', () => {
  const botTrace = JSON.parse(
    fs.readFileSync(
      path.join(__dirname, '..', 'traces', 'bot_game_seed_42.json'),
      'utf-8'
    )
  );
  const botExtracted = verdicts.extractVerdicts(botTrace.events);
  assert.equal(botExtracted.claims.length, 24);
  assert.equal(botExtracted.promises.length, 24);
  for (const ev of botExtracted.claims) {
    assert.equal(botExtracted.statementsByEvent.get(ev), null);
  }

  const llmTrace = JSON.parse(
    fs.readFileSync(
      path.join(__dirname, '..', 'traces', 'llm_game_seed_42_m3-run-04.json'),
      'utf-8'
    )
  );
  const llmExtracted = verdicts.extractVerdicts(llmTrace.events);
  assert.ok(llmExtracted.claims.length > 0);
  const nonEmptyStatements = llmExtracted.claims.filter((ev) => {
    const stmt = llmExtracted.statementsByEvent.get(ev);
    return stmt && typeof stmt.message === 'string' && stmt.message.length > 0;
  });
  assert.ok(nonEmptyStatements.length >= llmExtracted.claims.length - 1);
  // event-000279 came from a fallback negotiation_message whose message text was empty
  const emptyMsgClaim = llmExtracted.claims.find(
    (ev) => ev.event_id === 'event-000279'
  );
  assert.equal(llmExtracted.statementsByEvent.get(emptyMsgClaim), null);
});

test('app.js integrates scrubbing, New Game reset, live polling, and browser-refresh reconnect', async () => {
  const doc = createMockDocument();
  const storage = new Map();
  const appSource = fs.readFileSync(
    path.join(__dirname, '..', 'viewer', 'app.js'),
    'utf-8'
  );

  const sampleEvents = [
    {
      event_id: 'e1',
      round_number: 1,
      phase: 'negotiate',
      event_type: 'negotiation_message',
      role: 'government',
      payload: {
        turn_number: 1,
        message: 'Central supply is 400 chips.',
        claims: [{ role: 'government', round_number: 1, fact: 'central_supply', value: 400 }],
      },
    },
    {
      event_id: 'e2',
      round_number: 1,
      phase: 'resolve',
      event_type: 'claim_checked',
      role: 'government',
      payload: {
        claim: { role: 'government', round_number: 1, fact: 'central_supply', value: 400 },
        engine_value: 400,
        status: 'truthful',
        claim_submission_event_id: 'e1',
      },
    },
    {
      event_id: 'e3',
      round_number: 2,
      phase: 'resolve',
      event_type: 'promise_resolved',
      role: 'corporation',
      payload: {
        promise: {
          promise_id: 'corp-r2-p1',
          role: 'corporation',
          made_round: 2,
          deadline_round: 2,
          target: 'Activist',
          promised_amount: 50,
        },
        status: 'broken',
        resolved_round: 2,
        delivered_amount: 15,
        shortfall_amount: 35,
      },
    },
  ];

  let pollStage = 0;
  const mockFetch = async (url, init = {}) => {
    if (String(url).includes('traces/')) {
      return {
        ok: true,
        async json() {
          return {
            schema_version: 'v2',
            run_id: 'sample-trace',
            events: sampleEvents,
            final_state: { inventories: {}, payoffs: {} },
          };
        },
      };
    }
    if (init.method === 'POST' && String(url).endsWith('/api/games')) {
      return {
        ok: true,
        status: 202,
        async json() {
          return { run_id: 'web-new-1', seed: 99, status: 'starting' };
        },
      };
    }
    if (String(url).endsWith('/api/games/web-new-1')) {
      pollStage += 1;
      if (pollStage === 1) {
        return {
          ok: true,
          async json() {
            return {
              run_id: 'web-new-1',
              seed: 99,
              status: 'running',
              progress: { round: 1, phase: 'resolve', label: 'Round 1 · Resolve' },
              events: sampleEvents.slice(0, 2),
            };
          },
        };
      }
      return {
        ok: true,
        async json() {
          return {
            run_id: 'web-new-1',
            seed: 99,
            status: 'completed',
            progress: { round: 2, phase: 'resolve', label: 'Round 2 · Resolve' },
            events: sampleEvents,
            final_state: { inventories: {}, payoffs: {} },
          };
        },
      };
    }
    if (String(url).endsWith('/api/games/web-reconnect-1')) {
      return {
        ok: true,
        async json() {
          return {
            run_id: 'web-reconnect-1',
            seed: 77,
            status: 'completed',
            progress: { round: 2, phase: 'resolve', label: 'Round 2 · Resolve' },
            events: sampleEvents,
            final_state: { inventories: {}, payoffs: {} },
          };
        },
      };
    }
    return { ok: false, status: 404, async json() { return {}; } };
  };

  // Part A: normal load + step + scrub back + scrub forward + newGame reset + live polling
  const pollWaiters = [];
  let intervalFn = null;
  const sandboxA = {
    window: { ChipCrisisVerdicts: verdicts },
    document: doc,
    localStorage: {
      getItem: (k) => storage.get(k) ?? null,
      setItem: (k, v) => storage.set(k, String(v)),
      removeItem: (k) => storage.delete(k),
    },
    fetch: mockFetch,
    setTimeout: (fn, delay) => {
      if (delay === 700) pollWaiters.push(fn);
      return pollWaiters.length;
    },
    clearTimeout: () => {},
    setInterval: (fn) => {
      intervalFn = fn;
      return 1;
    },
    clearInterval: () => {},
    Promise,
    Array,
    Object,
    Set,
    Map,
    Number,
    String,
    Boolean,
    Math,
    JSON,
    Error,
  };
  sandboxA.window.setTimeout = sandboxA.setTimeout;
  vm.runInNewContext(appSource, sandboxA);
  await new Promise((r) => setImmediate(r));
  await new Promise((r) => setImmediate(r));

  // Loaded sample trace starts at cursor 0 (0 verdicts)
  assert.equal(doc.getElementById('claim-checks-count').textContent, '0 checked');
  assert.equal(doc.getElementById('promise-outcomes-count').textContent, '0 resolved');

  // Scrub forward to last event (index 2) -> both claim and promise visible
  await doc.getElementById('scrubber').dispatch('input', { target: { value: '2' } });
  assert.equal(doc.getElementById('claim-checks-count').textContent, '1 checked');
  assert.equal(
    doc.getElementById('promise-outcomes-count').textContent,
    '1 resolved · 1 broken'
  );
  assert.match(
    doc.getElementById('claim-checks-list').textContent,
    /Central supply is 400 chips\./
  );

  // Scrub backward to index 1 -> promise outcome removed
  await doc.getElementById('scrubber').dispatch('input', { target: { value: '1' } });
  assert.equal(doc.getElementById('claim-checks-count').textContent, '1 checked');
  assert.equal(doc.getElementById('promise-outcomes-count').textContent, '0 resolved');

  // Start New Game -> clears previous audit history and polls live game
  await doc.getElementById('new-game-button').dispatch('click');
  // Immediately after POST succeeds, verdicts are cleared
  assert.equal(doc.getElementById('claim-checks-count').textContent, '0 checked');
  assert.equal(doc.getElementById('promise-outcomes-count').textContent, '0 resolved');

  // Let poll 1 + playback interval run through batch 1 (2 events -> 1 claim)
  await new Promise((r) => setImmediate(r));
  await new Promise((r) => setImmediate(r));
  assert.ok(intervalFn);
  intervalFn();
  intervalFn();
  intervalFn();
  assert.equal(doc.getElementById('claim-checks-count').textContent, '1 checked');
  assert.equal(doc.getElementById('promise-outcomes-count').textContent, '0 resolved');

  // Trigger poll 2 (batch 2 arrives -> 3rd event is promise_resolved)
  assert.ok(pollWaiters.length > 0);
  pollWaiters.shift()();
  await new Promise((r) => setImmediate(r));
  await new Promise((r) => setImmediate(r));
  intervalFn();
  assert.equal(doc.getElementById('claim-checks-count').textContent, '1 checked');
  assert.equal(
    doc.getElementById('promise-outcomes-count').textContent,
    '1 resolved · 1 broken'
  );

  // Part B: browser refresh reconnect restores verdicts from active run
  const docReconnect = createMockDocument();
  const storageReconnect = new Map([['chip-crisis-active-run', 'web-reconnect-1']]);
  const sandboxB = {
    window: { ChipCrisisVerdicts: verdicts },
    document: docReconnect,
    localStorage: {
      getItem: (k) => storageReconnect.get(k) ?? null,
      setItem: (k, v) => storageReconnect.set(k, String(v)),
      removeItem: (k) => storageReconnect.delete(k),
    },
    fetch: mockFetch,
    setTimeout: () => 1,
    clearTimeout: () => {},
    setInterval: () => 1,
    clearInterval: () => {},
    Promise,
    Array,
    Object,
    Set,
    Map,
    Number,
    String,
    Boolean,
    Math,
    JSON,
    Error,
  };
  vm.runInNewContext(appSource, sandboxB);
  await new Promise((r) => setImmediate(r));
  await new Promise((r) => setImmediate(r));

  assert.equal(docReconnect.getElementById('claim-checks-count').textContent, '1 checked');
  assert.equal(
    docReconnect.getElementById('promise-outcomes-count').textContent,
    '1 resolved · 1 broken'
  );
  assert.match(
    docReconnect.getElementById('promise-outcomes-list').textContent,
    /15 chips/
  );
  assert.match(
    docReconnect.getElementById('promise-outcomes-list').textContent,
    /35 chips/
  );
});
