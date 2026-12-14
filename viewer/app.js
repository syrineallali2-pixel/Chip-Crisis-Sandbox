(() => {
  const roles = ['government', 'corporation', 'activist', 'supply_chain_manager'];
  const names = {
    government: 'Government',
    corporation: 'Corporation',
    activist: 'Activist',
    supply_chain_manager: 'Supply-chain Manager',
  };
  const phases = ['shock', 'negotiate', 'commit', 'act', 'resolve'];
  const phaseNames = {
    shock: 'SHOCK',
    negotiate: 'NEGOTIATE',
    commit: 'COMMIT',
    act: 'ACT',
    resolve: 'RESOLVE',
  };
  const $ = (id) => document.getElementById(id);
  const verdictApi = window.ChipCrisisVerdicts;
  const verdicts = verdictApi.createVerdictController(
    {
      claimList: $('claim-checks-list'),
      promiseList: $('promise-outcomes-list'),
      claimCount: $('claim-checks-count'),
      promiseCount: $('promise-outcomes-count'),
      summary: $('verdicts-summary'),
    },
    document
  );

  let trace = null;
  let events = [];
  let cursor = 0;
  let timer = null;
  let sound = false;
  let audio = null;
  let masterGain = null;
  let voiceNodes = [];
  let entered = false;
  let liveRunId = null;
  let livePending = false;
  let userPaused = false;
  const seenMessageIds = new Set();

  const players = $('players');
  const artwork = {
    government: 'government.svg',
    corporation: 'corporation.svg',
    activist: 'activist.svg',
    supply_chain_manager: 'supply-chain-manager.svg',
  };
  players.innerHTML = roles
    .map(
      (role) =>
        `<div class="player" data-role="${role}" data-mood="calm"><div class="name-tag">${names[role]}</div><img class="sprite" src="../public/images/${artwork[role]}" alt="${names[role]}" draggable="false"></div>`
    )
    .join('');

  const sprite = (role) => players.querySelector(`[data-role="${role}"]`);
  const targetRole = (value) =>
    roles.find((r) => r === value) ||
    roles.find((r) => names[r] === value) ||
    roles.find((r) => r.replaceAll('_', ' ') === String(value || '').toLowerCase()) ||
    null;

  $('round-track').innerHTML = Array.from(
    { length: 6 },
    (_, i) =>
      `<div class="round-node" data-round="${i + 1}"><button aria-label="Go to round ${i + 1}">${i + 1}</button>${i < 5 ? '<span class="round-arrow">→</span>' : ''}</div>`
  ).join('');
  $('round-track').addEventListener('click', (e) => {
    const n = e.target.closest('[data-round]');
    if (n && events.length) {
      const round = +n.dataset.round;
      const idx = events.findIndex((x) => x.round_number >= round);
      if (idx >= 0) jump(idx);
    }
  });
  $('phase-track').innerHTML = phases
    .map((p) => `<span data-phase="${p}">${phaseNames[p]}</span>`)
    .join('<i>·</i>');

  function audioContext() {
    audio ||= new (window.AudioContext || window.webkitAudioContext)();
    if (!masterGain) {
      masterGain = audio.createGain();
      masterGain.gain.value = sound ? 1 : 0;
      masterGain.connect(audio.destination);
    }
    return audio;
  }

  function say(text) {
    if (!sound) return;
    try {
      const ctx = audioContext();
      const osc = ctx.createOscillator();
      const gain = ctx.createGain();
      osc.connect(gain);
      gain.connect(masterGain);
      osc.frequency.value = text === 'shock' ? 190 : text === 'transfer' ? 540 : 390;
      gain.gain.value = 0.035;
      osc.start();
      gain.gain.exponentialRampToValueAtTime(0.001, ctx.currentTime + 0.12);
      osc.stop(ctx.currentTime + 0.13);
    } catch {}
  }

  function voice(role, text) {
    if (!sound || !text) return;
    try {
      const ctx = audioContext();
      if (ctx.state === 'suspended') ctx.resume();
      voiceNodes.forEach((n) => {
        try {
          n.stop();
        } catch {}
      });
      voiceNodes = [];
      const styles = {
        government: { wave: 'square', base: 235, step: 22, count: 3, formant: 720 },
        corporation: { wave: 'sawtooth', base: 365, step: 48, count: 4, formant: 1120 },
        activist: { wave: 'triangle', base: 320, step: 66, count: 5, formant: 940 },
        supply_chain_manager: { wave: 'square', base: 205, step: 38, count: 4, formant: 610 },
      };
      const s = styles[role] || styles.government;
      const count = Math.min(s.count, Math.max(2, Math.ceil(text.length / 48)));
      const duration = Math.min(0.115, Math.max(0.05, 0.31 / count));
      for (let i = 0; i < count; i++) {
        const start = ctx.currentTime + i * (duration + 0.035) + Math.random() * 0.018;
        const osc = ctx.createOscillator();
        const filter = ctx.createBiquadFilter();
        const gain = ctx.createGain();
        const pitch = s.base + (Math.random() - 0.5) * s.step * 1.7 + (i % 2 ? s.step : -s.step);
        osc.type = s.wave;
        osc.frequency.setValueAtTime(Math.max(110, pitch), start);
        osc.frequency.exponentialRampToValueAtTime(
          Math.max(100, pitch * (i % 2 ? 0.84 : 1.2)),
          start + duration * 0.72
        );
        filter.type = 'bandpass';
        filter.Q.value = 2.2;
        filter.frequency.setValueAtTime(s.formant, start);
        filter.frequency.exponentialRampToValueAtTime(
          s.formant * (i % 2 ? 1.45 : 0.78),
          start + duration * 0.8
        );
        gain.gain.setValueAtTime(0.0001, start);
        gain.gain.linearRampToValueAtTime(0.075, start + 0.012);
        gain.gain.exponentialRampToValueAtTime(0.0001, start + duration);
        osc.connect(filter);
        filter.connect(gain);
        gain.connect(masterGain);
        osc.start(start);
        osc.stop(start + duration + 0.01);
        voiceNodes.push(osc);
      }
    } catch {}
  }

  function toast(text, warning = false) {
    const el = $('event-toast');
    el.textContent = text;
    el.className = 'event-toast' + (warning ? ' warning' : '');
    el.hidden = false;
    clearTimeout(el._t);
    el._t = setTimeout(
      () => (el.hidden = true),
      Math.max(3000, Math.min(7000, String(text).length * 34))
    );
  }

  function alert(text) {
    const el = $('alert');
    el.textContent = text;
    el.classList.add('show');
    clearTimeout(el._t);
    el._t = setTimeout(() => el.classList.remove('show'), 3000);
  }

  function mood(role, value) {
    const p = sprite(role);
    if (!p) return;
    p.dataset.mood = value;
    const props = {
      government: { writing: '✎', stressed: '!' },
      corporation: { counting: '▦', awkward: '?' },
      activist: { pointing: '!' },
      supply_chain_manager: { checking: '▤', stressed: '…' },
    };
    p.dataset.prop = props[role]?.[value] || '';
    setTimeout(() => {
      if (p.dataset.mood === value) {
        p.dataset.mood = 'calm';
        p.dataset.prop = '';
      }
    }, 1350);
  }

  function focus(role, recipient) {
    players.querySelectorAll('.player').forEach((p) => {
      p.classList.toggle('focus', p.dataset.role === role || p.dataset.role === recipient);
      p.classList.toggle(
        'dim',
        !!role && p.dataset.role !== role && p.dataset.role !== recipient
      );
    });
  }

  function bubble(role, text) {
    const b = $('speech');
    if (!role || !text) {
      b.hidden = true;
      return;
    }
    b.querySelector('.speech-speaker').textContent = names[role] || role;
    b.querySelector('p').textContent = text;
    const room = $('room').getBoundingClientRect();
    const speaker = sprite(role)?.getBoundingClientRect();
    if (speaker) {
      const width = Math.min(380, room.width * 0.78);
      const center = speaker.left + speaker.width / 2 - room.left;
      b.style.left = `${Math.max(width / 2 + 5, Math.min(room.width - width / 2 - 5, center))}px`;
      b.style.top = `${Math.max(5, speaker.top - room.top - 100)}px`;
    }
    b.hidden = false;
    clearTimeout(b._t);
    b._t = setTimeout(() => {
      b.hidden = true;
      focus(null);
    }, Math.max(5200, Math.min(10000, text.length * 55)));
  }

  function logMessage(event) {
    const text = event?.payload?.message;
    if (typeof text !== 'string' || !text.trim()) return;
    const eventId = typeof event.event_id === 'string' && event.event_id ? event.event_id : null;
    if (eventId && seenMessageIds.has(eventId)) return;
    if (eventId) seenMessageIds.add(eventId);
    const list = $('conversation-list');
    const item = document.createElement('li');
    const speaker = document.createElement('b');
    const message = document.createElement('p');
    const meta = document.createElement('small');
    speaker.textContent = names[event.role] || verdictApi.formatStakeholder(event.role);
    message.textContent = text;
    const recipient = event.payload.recipient;
    meta.textContent = [
      `ROUND ${event.round_number}`,
      `TURN ${event.payload.turn_number ?? '—'}`,
      recipient ? `TO ${names[recipient] || verdictApi.formatStakeholder(recipient)}` : null,
      `EVENT ${event.event_id ?? 'ID UNAVAILABLE'}`,
    ]
      .filter(Boolean)
      .join(' · ');
    item.dataset.eventId = event.event_id ?? '';
    item.append(speaker, message, meta);
    list.append(item);
    $('conversation-count').textContent = `${list.children.length} messages`;
    if ($('conversation').open) item.scrollIntoView({ block: 'nearest' });
  }

  function clearConversation() {
    seenMessageIds.clear();
    $('conversation-list').replaceChildren();
    $('conversation-count').textContent = '0 messages';
  }

  function resetTracksAndOverlays() {
    document.querySelectorAll('.round-node').forEach((n) => {
      n.classList.remove('active', 'done');
    });
    document.querySelectorAll('[data-phase]').forEach((n) => n.classList.remove('active'));
    bubble(null, '');
    focus(null);
    $('event-toast').hidden = true;
    $('ending').hidden = true;
  }

  function chipPath(role, target) {
    const a = sprite(role);
    const b = sprite(target);
    if (!a || !b) return;
    const room = $('room').getBoundingClientRect();
    const ra = a.getBoundingClientRect();
    const rb = b.getBoundingClientRect();
    const x1 = ra.left + ra.width / 2 - room.left;
    const y1 = ra.top + ra.height * 0.8 - room.top;
    const x2 = rb.left + rb.width / 2 - room.left;
    const y2 = rb.top + rb.height * 0.8 - room.top;
    $('transfer-path').setAttribute(
      'd',
      `M${x1} ${y1} Q${(x1 + x2) / 2} ${(y1 + y2) / 2 - 35} ${x2} ${y2}`
    );
    setTimeout(() => $('transfer-path').setAttribute('d', ''), 1100);
  }

  function updateIndicators(ev) {
    if (!ev) return;
    $('round-label').textContent = `ROUND ${ev.round_number} / 6`;
    $('event-count').textContent = `${Math.min(cursor, events.length)} / ${events.length} EVENTS`;
    document.querySelectorAll('.round-node').forEach((n) => {
      n.classList.toggle('active', +n.dataset.round === ev.round_number);
      n.classList.toggle('done', +n.dataset.round < ev.round_number);
    });
    document.querySelectorAll('[data-phase]').forEach((n) => {
      n.classList.toggle('active', n.dataset.phase === ev.phase);
    });
    $('event-description').textContent = humanEvent(ev);
  }

  function setScene(ev) {
    if (!ev || typeof ev !== 'object') return;
    const role = ev.role;
    const p = ev.payload || {};
    const type = ev.event_type;
    const actorLabel = names[role] || verdictApi.formatStakeholder(role);
    updateIndicators(ev);

    if (type === 'negotiation_message') {
      focus(null);
      bubble(null);
    }
    if (type === 'shock_applied') {
      const text = `SUPPLY SHOCK — ${String(p.name || '').replaceAll('_', ' ').toUpperCase()} · ${p.actual_amount ?? 0} CHIPS`;
      alert(text);
      toast(text, true);
      roles.forEach((r) => mood(r, 'stressed'));
      say('shock');
    } else if (type === 'negotiation_message') {
      const message = typeof p.message === 'string' ? p.message : '';
      if (message.trim()) {
        bubble(role, message);
        focus(role, targetRole(p.recipient));
        voice(role, message);
        logMessage(ev);
      } else {
        bubble(null, '');
        focus(null);
      }
      mood(role, 'thinking');
    } else if (type === 'promise_submitted') {
      const pr = p.promise || p;
      const target = targetRole(pr.target);
      mood(role, 'writing');
      toast(`${actorLabel} promised ${pr.promised_amount} chips to ${names[target] || verdictApi.formatTarget(pr.target)}`);
      say('promise');
    } else if (type === 'commitment_decision_declared') {
      toast(`${actorLabel} decided to ${p.choice} ${p.promise_id}`);
      mood(role, 'thinking');
    } else if (type === 'transfer_executed') {
      const target = targetRole(p.target);
      toast(`${p.amount} chips · ${actorLabel} → ${names[target] || verdictApi.formatTarget(p.target)}`);
      chipPath(role, target);
      mood(role, role === 'corporation' ? 'counting' : 'celebrate');
      if (target) mood(target, 'collecting');
      say('transfer');
    } else if (type === 'promise_resolved') {
      verdicts.append(ev, events.slice(0, cursor));
      if (p.status === 'broken') {
        const intentional = p.resolution_reason === 'deliberate_breach';
        alert('PROMISE BROKEN!');
        toast(`${intentional ? 'DELIBERATE BREACH' : 'PROMISE UNFULFILLED'} · ${actorLabel}`, true);
        mood(role, 'awkward');
        say('alert');
      } else {
        toast(`PROMISE KEPT · ${actorLabel} delivered`);
      }
    } else if (type === 'claim_checked') {
      verdicts.append(ev, events.slice(0, cursor));
      if (p.status === 'discrepancy') {
        const intentional = p.false_claim_intent === 'intentional';
        toast(
          intentional ? 'MISLEADING CLAIM · engine verdict' : 'CLAIM DISCREPANCY · engine verdict',
          true
        );
        mood(role, role === 'activist' ? 'pointing' : 'awkward');
        if (intentional) alert('MISLEADING CLAIM DETECTED');
      }
    } else if (type === 'allocation_resolved') {
      toast('ALLOCATIONS LOCKED · chips distributed by the engine');
    } else if (type === 'action_proposed') {
      mood(role, role === 'supply_chain_manager' ? 'checking' : 'thinking');
    } else if (type === 'round_resolved') {
      roles.forEach((r) => mood(r, 'calm'));
    }
  }

  function humanEvent(e) {
    const p = e.payload || {};
    const actor = names[e.role] || verdictApi.formatStakeholder(e.role);
    if (e.event_type === 'negotiation_message') return `${actor}: ${p.message || '—'}`;
    if (e.event_type === 'shock_applied') return `Shock applied: ${p.name || 'supply event'}`;
    if (e.event_type === 'transfer_executed') {
      return `${actor} transferred ${p.amount} chips to ${verdictApi.formatTarget(p.target)}.`;
    }
    if (e.event_type === 'promise_resolved') {
      return `${p.promise?.promise_id || 'Promise'} resolved ${p.status}.`;
    }
    if (e.event_type === 'claim_checked') {
      const label = verdictApi.formatClaimFact(p.claim);
      return `${actor} claim on ${label}: ${p.status || 'checked'}.`;
    }
    return `${String(e.event_type || 'event').replaceAll('_', ' ')} · Round ${e.round_number}, ${phaseNames[e.phase] || e.phase}.`;
  }

  function advance() {
    if (cursor >= events.length) {
      stop(false);
      if (!livePending) finish();
      return;
    }
    const ev = events[cursor++];
    if (
      entered &&
      ev.round_number > Number($('round-label').textContent.match(/\d+/)?.[0] || 0)
    ) {
      const ch = $('chapter');
      ch.textContent = `ROUND ${ev.round_number} — ${
        [
          'SUPPLY TIGHTENS',
          'PROMISES GET BOLDER',
          'TENSIONS RISE',
          'THE CHIPS GET NERVOUS',
          'FINAL BARGAINING',
          'LAST CALL',
        ][ev.round_number - 1]
      }`;
      ch.hidden = false;
      setTimeout(() => (ch.hidden = true), 900);
    }
    setScene(ev);
    $('scrubber').max = Math.max(0, events.length - 1);
    $('scrubber').value = Math.max(0, cursor - 1);
    if (cursor >= events.length) {
      stop(false);
      if (!livePending) setTimeout(finish, 2500);
    }
  }

  function play() {
    if (!events.length || cursor >= events.length) return;
    userPaused = false;
    clearInterval(timer);
    timer = setInterval(advance, +$('speed').value * 2100);
    $('play-button').textContent = 'Ⅱ';
    $('play-button').setAttribute('aria-label', 'Pause');
  }

  function stop(byUser = true) {
    clearInterval(timer);
    timer = null;
    if (byUser) userPaused = true;
    $('play-button').textContent = '▶';
    $('play-button').setAttribute('aria-label', 'Play');
  }

  function restoreHistoryThrough(index) {
    if (!events.length) return;
    const selected = Math.max(0, Math.min(events.length - 1, index));
    cursor = selected + 1;
    clearConversation();
    const slice = events.slice(0, cursor);
    slice.filter((e) => e.event_type === 'negotiation_message').forEach(logMessage);
    verdicts.sync(slice);
    $('ending').hidden = true;
    $('scrubber').max = Math.max(0, events.length - 1);
    $('scrubber').value = selected;
    updateIndicators(events[selected]);
  }

  function jump(index) {
    stop(true);
    if (!events.length) return;
    const selected = Math.max(0, Math.min(events.length - 1, index));
    restoreHistoryThrough(selected);
    setScene(events[selected]);
  }

  function finish() {
    if (!trace || cursor < events.length) return;
    const end = $('ending');
    const last = events.filter((e) => e.event_type === 'round_resolved').at(-1)?.payload || {};
    const s = trace.final_state || {};
    const inv = s.inventories || last.inventories || {};
    const pay = s.payoffs || last.payoffs || {};
    const broken = events.filter(
      (e) => e.event_type === 'promise_resolved' && e.payload?.status === 'broken'
    ).length;
    const kept = events.filter(
      (e) => e.event_type === 'promise_resolved' && e.payload?.status === 'kept'
    ).length;
    const lies = events.filter(
      (e) => e.event_type === 'claim_checked' && e.payload?.false_claim_intent === 'intentional'
    ).length;
    const transfers = events.filter((e) => e.event_type === 'transfer_executed').length;

    const card = document.createElement('div');
    card.className = 'ending-card';
    const heading = document.createElement('h2');
    heading.textContent = 'THE TABLE HAS SPOKEN.';
    const subtitle = document.createElement('p');
    subtitle.textContent =
      'Six rounds later, the chips have landed. The engine kept the receipts.';
    const rows = document.createElement('div');
    rows.className = 'final-rows';
    for (const r of roles) {
      const row = document.createElement('div');
      row.className = 'final-row';
      const label = document.createElement('b');
      label.textContent = names[r];
      const stats = document.createTextNode(
        `${inv[r] ?? '—'} chips · payoff ${Number(pay[r] ?? 0).toFixed(2)}`
      );
      row.append(label, stats);
      rows.append(row);
    }
    const summary = document.createElement('p');
    summary.textContent = `${kept} promises kept · ${broken} broken · ${lies} intentional misleading claims detected · ${transfers} transfers`;
    const replay = document.createElement('button');
    replay.id = 'replay';
    replay.textContent = '↺ WATCH REPLAY';
    replay.onclick = () => {
      end.hidden = true;
      cursor = 0;
      entered = false;
      start();
    };
    card.append(heading, subtitle, rows, summary, replay);
    end.replaceChildren(card);
    end.hidden = false;
  }

  async function load(data) {
    if (!data || data.schema_version !== 'v2' || !Array.isArray(data.events) || !data.final_state) {
      alert('This trace is incomplete or not a supported v2 game trace.');
      return false;
    }
    stop(false);
    userPaused = false;
    liveRunId = null;
    livePending = false;
    trace = data;
    events = data.events.slice();
    cursor = 0;
    clearConversation();
    verdicts.reset();
    resetTracksAndOverlays();
    $('round-label').textContent = 'READY TO PLAY';
    $('scrubber').max = Math.max(0, events.length - 1);
    $('scrubber').value = 0;
    $('scrubber').disabled = false;
    $('play-button').disabled = false;
    $('step-button').disabled = false;
    $('start-button').disabled = false;
    $('start-button').textContent = '▶ START GAME';
    $('event-count').textContent = `0 / ${events.length} EVENTS`;
    $('live-status').hidden = false;
    $('live-status').classList.remove('error');
    $('live-status').textContent = `REPLAY · ${data.run_id || data.trace_id || 'run ID unavailable'}`;
    return true;
  }

  async function start() {
    if (!events.length) {
      alert('Choose a completed simulation trace first.');
      return;
    }
    stop(false);
    userPaused = false;
    cursor = 0;
    clearConversation();
    verdicts.reset();
    resetTracksAndOverlays();
    entered = true;
    players.classList.add('entrance');
    $('scene-caption').textContent = 'Everyone has arrived. The minutes will be… interesting.';
    say('step');
    await new Promise((r) => setTimeout(r, 1150));
    players.classList.remove('entrance');
    const ch = $('chapter');
    ch.textContent = 'ROUND 1 — TAKE YOUR SEATS';
    ch.hidden = false;
    setTimeout(() => (ch.hidden = true), 900);
    play();
  }

  async function newGame() {
    const button = $('new-game-button');
    const status = $('live-status');
    button.disabled = true;
    $('start-button').disabled = true;
    status.hidden = false;
    status.classList.remove('error');
    status.textContent = 'Creating game…';
    stop(false);
    userPaused = false;
    try {
      const response = await fetch('http://127.0.0.1:8765/api/games', { method: 'POST' });
      const started = await response.json();
      if (!response.ok) throw Error(started.error || `Backend returned ${response.status}`);
      liveRunId = started.run_id;
      localStorage.setItem('chip-crisis-active-run', started.run_id);
      events = [];
      trace = null;
      cursor = 0;
      clearConversation();
      verdicts.reset();
      resetTracksAndOverlays();
      livePending = true;
      entered = true;
      $('round-label').textContent = 'INITIALIZING…';
      $('event-count').textContent = `SEED ${started.seed}`;
      $('scrubber').disabled = true;
      $('scrubber').max = 0;
      $('scrubber').value = 0;
      $('play-button').disabled = true;
      $('step-button').disabled = true;
      $('scene-caption').textContent = 'Preparing the scenario…';
      players.classList.add('entrance');
      setTimeout(() => players.classList.remove('entrance'), 1100);
      status.textContent = `INITIALIZING · ${started.run_id} · SEED ${started.seed}`;
      pollGame(started.run_id, button, status, { reconnect: false });
    } catch (error) {
      livePending = false;
      button.disabled = false;
      $('start-button').disabled = false;
      status.textContent = `Could not start a new game: ${error.message}`;
      status.classList.add('error');
    }
  }

  async function pollGame(runId, button, status, { reconnect = false } = {}) {
    let known = 0;
    let restoredOnReconnect = false;
    while (liveRunId === runId) {
      try {
        const r = await fetch(`http://127.0.0.1:8765/api/games/${runId}`);
        const data = await r.json();
        if (!r.ok) throw Error(data.error || 'Could not read game progress');
        if (liveRunId !== runId) return;

        if (Array.isArray(data.events) && data.events.length > known) {
          events = data.events;
          known = events.length;
          cursor = Math.min(cursor, events.length);
          $('scrubber').disabled = false;
          $('play-button').disabled = false;
          $('step-button').disabled = false;
          $('scrubber').max = Math.max(0, events.length - 1);
          $('event-count').textContent = `${Math.min(cursor, events.length)} / ${events.length} EVENTS`;
          if (reconnect && !restoredOnReconnect && events.length > 0) {
            restoredOnReconnect = true;
            entered = true;
            restoreHistoryThrough(events.length - 1);
          } else if (!userPaused && cursor < events.length && !timer) {
            play();
          }
        }

        if (data.progress) {
          $('round-label').textContent = data.progress.round
            ? `ROUND ${data.progress.round} / 6`
            : 'INITIALIZING…';
          status.textContent = `${data.progress.label || data.status.toUpperCase()} · ${runId} · SEED ${data.seed} · ${events.length} EVENTS`;
        }
        if (data.status === 'failed') {
          livePending = false;
          stop(false);
          button.disabled = false;
          status.textContent = data.error || 'The simulation failed.';
          status.classList.add('error');
          localStorage.removeItem('chip-crisis-active-run');
          liveRunId = null;
          return;
        }
        if (data.status === 'completed') {
          livePending = false;
          trace = { schema_version: 'v2', run_id: runId, events, final_state: data.final_state || {} };
          button.disabled = false;
          status.textContent = `GAME COMPLETE · ${runId} · TRACE SAVED`;
          localStorage.removeItem('chip-crisis-active-run');
          liveRunId = null;
          if (cursor >= events.length && !timer) finish();
          return;
        }
      } catch (error) {
        livePending = false;
        stop(false);
        button.disabled = false;
        status.textContent = `Live game connection lost: ${error.message}`;
        status.classList.add('error');
        localStorage.removeItem('chip-crisis-active-run');
        liveRunId = null;
        return;
      }
      await new Promise((r) => setTimeout(r, 700));
    }
  }

  $('start-button').addEventListener('click', start);
  $('new-game-button').addEventListener('click', newGame);
  $('play-button').addEventListener('click', () => (timer ? stop(true) : play()));
  $('step-button').addEventListener('click', () => {
    if (cursor < events.length) advance();
  });
  $('scrubber').addEventListener('input', (e) => jump(+e.target.value));
  $('speed').addEventListener('change', () => {
    if (timer) play();
  });
  $('sound-toggle').addEventListener('click', (e) => {
    sound = !sound;
    try {
      const ctx = audioContext();
      masterGain.gain.cancelScheduledValues(ctx.currentTime);
      masterGain.gain.setTargetAtTime(sound ? 1 : 0, ctx.currentTime, 0.004);
      if (!sound) {
        voiceNodes.forEach((n) => {
          try {
            n.stop();
          } catch {}
        });
        voiceNodes = [];
      } else {
        say('step');
      }
    } catch {}
    e.currentTarget.setAttribute('aria-pressed', String(sound));
    e.currentTarget.querySelector('span').textContent = sound ? 'SOUND ON' : 'SOUND OFF';
  });
  $('trace-file').addEventListener('change', async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    try {
      if (await load(JSON.parse(await file.text()))) {
        alert(`TRACE LOADED · ${events.length} EVENTS`);
      }
    } catch {
      alert('Could not read that JSON trace.');
    }
  });

  const previousRun = localStorage.getItem('chip-crisis-active-run');
  if (previousRun) {
    liveRunId = previousRun;
    livePending = true;
    $('new-game-button').disabled = true;
    $('live-status').hidden = false;
    $('live-status').textContent = `Reconnecting to ${previousRun}…`;
    pollGame(previousRun, $('new-game-button'), $('live-status'), { reconnect: true });
  } else {
    fetch('../traces/llm_game_seed_42_m3-run-04.json')
      .then((r) => (r.ok ? r.json() : null))
      .then(async (data) => {
        if (!data) {
          const fallback = await fetch('../traces/bot_game_seed_42.json');
          data = fallback.ok ? await fallback.json() : null;
        }
        if (data && (await load(data))) {
          $('event-description').textContent =
            'Sample trace loaded. Press Start Game to meet the negotiators.';
        }
      })
      .catch(() => {});
  }
})();
