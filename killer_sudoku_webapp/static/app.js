let puzzleId = null;
let writeMode = 'value'; // 'value' | 'pencil'
let hintCell = null;

function setWriteMode(mode) {
  writeMode = mode;
  const btn = document.getElementById('modeBtn');
  if (!btn) return;
  const isPencil = writeMode === 'pencil';
  btn.textContent = isPencil ? 'Mode: Pencil' : 'Mode: Value';
  btn.setAttribute('aria-pressed', String(isPencil));
}

function digitFromEvent(e) {
  // Use `code` so Shift+1 ("!") still maps to 1.
  if (typeof e.code !== 'string') return null;
  if (e.code.startsWith('Digit')) {
    const d = e.code.slice(5);
    if (/^[1-9]$/.test(d)) return d;
  }
  if (e.code.startsWith('Numpad')) {
    const d = e.code.slice(6);
    if (/^[1-9]$/.test(d)) return d;
  }
  return null;
}

function el(tag, attrs = {}, children = []) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === 'class') node.className = v;
    else if (k === 'text') node.textContent = v;
    else node.setAttribute(k, v);
  }
  for (const child of children) node.appendChild(child);
  return node;
}

function buildBoard(cageInfo) {
  const board = document.getElementById('board');
  board.innerHTML = '';

  const labels = cageInfo.labels || {};
  const borders = cageInfo.borders || {};

  for (let r = 0; r < 9; r++) {
    const row = el('div', { class: 'row' });
    for (let c = 0; c < 9; c++) {
      const key = `${r}-${c}`;
      const cell = el('div', { class: 'cell', 'data-r': r, 'data-c': c });

      const b = borders[key] || {};
      const cage = el('div', { class: 'cage', 'aria-hidden': 'true' });
      if (b.top) cage.classList.add('c-top');
      if (b.bottom) cage.classList.add('c-bottom');
      if (b.left) cage.classList.add('c-left');
      if (b.right) cage.classList.add('c-right');

      if (labels[key] !== undefined) {
        cell.appendChild(el('div', { class: 'label', text: String(labels[key]) }));
      }

      const pencil = el('div', { class: 'pencil', 'aria-hidden': 'true' });
      for (let n = 1; n <= 9; n++) {
        pencil.appendChild(el('span', { class: 'pencil-item', 'data-n': String(n) }));
      }

      const input = el('input', {
        class: 'main',
        inputmode: 'numeric',
        maxlength: '1',
        'aria-label': `Row ${r + 1} column ${c + 1}`,
      });

      function setHasValueClass() {
        const v = input.value.trim();
        if (v === '') cell.classList.remove('has-value');
        else cell.classList.add('has-value');
      }

      function togglePencil(n) {
        const item = pencil.querySelector(`.pencil-item[data-n="${n}"]`);
        if (!item) return;
        if (item.textContent === '') item.textContent = String(n);
        else item.textContent = '';
      }

      function clearPencil() {
        pencil.querySelectorAll('.pencil-item').forEach((item) => {
          item.textContent = '';
        });
      }

      input.addEventListener('keydown', (e) => {
        const d = digitFromEvent(e);

        // Shift temporarily inverts the UI mode.
        const effectiveMode = e.shiftKey ? (writeMode === 'pencil' ? 'value' : 'pencil') : writeMode;

        if (d) {
          e.preventDefault();
          if (effectiveMode === 'pencil') {
            togglePencil(d);
          } else {
            input.value = d;
            setHasValueClass();
            clearPencil();
          }
          return;
        }

        // Clear main value (notes remain)
        if (e.key === 'Backspace' || e.key === 'Delete') {
          // allow default
          return;
        }
      });

      input.addEventListener('input', () => {
        const v = input.value.trim();
        if (v === '') {
          setHasValueClass();
          return;
        }
        if (!/^[1-9]$/.test(v)) {
          input.value = '';
          setHasValueClass();
          return;
        }
        setHasValueClass();
        clearPencil();
      });

      input.addEventListener('blur', setHasValueClass);

      cell.addEventListener('mousedown', () => input.focus());

      cell.appendChild(cage);
      cell.appendChild(pencil);
      cell.appendChild(input);
      row.appendChild(cell);
    }
    board.appendChild(row);
  }
}

function readGrid() {
  const out = [];
  const board = document.getElementById('board');
  const rows = [...board.querySelectorAll('.row')];
  for (let r = 0; r < 9; r++) {
    const row = [];
    const cells = [...rows[r].querySelectorAll('.cell')];
    for (let c = 0; c < 9; c++) {
    const input = cells[c].querySelector('input.main');
    row.push(input ? input.value : '');
    }
    out.push(row);
  }
  return out;
}

function clearHighlights() {
  document.querySelectorAll('.cell').forEach((cell) => {
    cell.classList.remove('bad', 'good');
  });
}

function clearHintHighlight() {
  document.querySelectorAll('.cell').forEach((cell) => cell.classList.remove('hint'));
  hintCell = null;
}

async function newPuzzle() {
  clearHighlights();
  clearHintHighlight();
  const status = document.getElementById('status');
  status.textContent = 'Generating…';

  const res = await fetch('/api/new', { method: 'POST' });
  const data = await res.json();

  puzzleId = data.puzzle_id;
  buildBoard(data.cages);

  document.getElementById('checkBtn').disabled = false;
  document.getElementById('hintBtn').disabled = false;
  status.textContent = 'Puzzle ready.';
}

async function hint() {
  if (!puzzleId) return;
  clearHintHighlight();

  const status = document.getElementById('status');
  status.textContent = 'Finding hint…';

  const payload = { puzzle_id: puzzleId, grid: readGrid() };
  const res = await fetch('/api/hint', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (data.error) {
    status.textContent = data.error;
    return;
  }
  if (!data.hint) {
    status.textContent = 'No forced move found.';
    return;
  }

  const { row, col } = data.hint;
  const cell = document.querySelector(`.cell[data-r="${row}"][data-c="${col}"]`);
  if (cell) {
    cell.classList.add('hint');
    const input = cell.querySelector('input.main');
    if (input) input.focus();
    hintCell = { row, col };
  }

  status.textContent = 'Hint highlighted.';
}

async function checkPuzzle() {
  if (!puzzleId) return;
  clearHighlights();

  const status = document.getElementById('status');
  status.textContent = 'Checking…';

  const payload = { puzzle_id: puzzleId, grid: readGrid() };
  const res = await fetch('/api/check', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(payload),
  });

  const data = await res.json();
  if (data.error) {
    status.textContent = data.error;
    return;
  }

  const corr = data.correctness;
  const board = document.getElementById('board');
  const rows = [...board.querySelectorAll('.row')];

  for (let r = 0; r < 9; r++) {
    const cells = [...rows[r].querySelectorAll('.cell')];
    for (let c = 0; c < 9; c++) {
      const cell = cells[c];
      const v = corr[r][c];
      if (v === true) cell.classList.add('good');
      else if (v === false) cell.classList.add('bad');
    }
  }

  status.textContent = data.complete ? 'Solved!' : 'Not solved yet.';
}

window.addEventListener('DOMContentLoaded', () => {
  document.getElementById('newBtn').addEventListener('click', newPuzzle);
  document.getElementById('checkBtn').addEventListener('click', checkPuzzle);
  document.getElementById('hintBtn').addEventListener('click', hint);

  const modeBtn = document.getElementById('modeBtn');
  if (modeBtn) {
    modeBtn.addEventListener('click', () => {
      setWriteMode(writeMode === 'pencil' ? 'value' : 'pencil');
    });
  }
  setWriteMode('value');
});
