from __future__ import annotations

import random
import secrets
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from fastapi import FastAPI
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.requests import Request


def _shuffled(values: List[int]) -> List[int]:
    values = list(values)
    random.shuffle(values)
    return values


Grid = List[List[int]]


def _is_valid(grid: Grid, row: int, col: int, value: int) -> bool:
    for c in range(9):
        if grid[row][c] == value:
            return False
    for r in range(9):
        if grid[r][col] == value:
            return False

    br = (row // 3) * 3
    bc = (col // 3) * 3
    for r in range(br, br + 3):
        for c in range(bc, bc + 3):
            if grid[r][c] == value:
                return False
    return True


def generate_solution() -> Grid:
    grid: Grid = [[0 for _ in range(9)] for _ in range(9)]

    def backtrack(cell_index: int) -> bool:
        if cell_index == 81:
            return True
        row = cell_index // 9
        col = cell_index % 9
        if grid[row][col] != 0:
            return backtrack(cell_index + 1)

        for value in _shuffled(list(range(1, 10))):
            if _is_valid(grid, row, col, value):
                grid[row][col] = value
                if backtrack(cell_index + 1):
                    return True
                grid[row][col] = 0
        return False

    if not backtrack(0):
        raise RuntimeError("Failed to generate a Sudoku solution")
    return grid


@dataclass(frozen=True)
class Cage:
    sum: int
    cells: List[Tuple[int, int]]  # (row, col)


def _neighbors(r: int, c: int) -> List[Tuple[int, int]]:
    out: List[Tuple[int, int]] = []
    if r > 0:
        out.append((r - 1, c))
    if r < 8:
        out.append((r + 1, c))
    if c > 0:
        out.append((r, c - 1))
    if c < 8:
        out.append((r, c + 1))
    return out


def generate_cages(solution: Grid) -> List[Cage]:
    """Randomly partitions the grid into orthogonally-connected cages.

    This does NOT guarantee a uniquely-solvable killer sudoku; it's a simple
    playable generator for prototyping.
    """

    unassigned = {(r, c) for r in range(9) for c in range(9)}
    cages: List[Cage] = []

    while unassigned:
        start = random.choice(tuple(unassigned))
        # Favor 2–5 cell cages. Single-cell cages can still happen when space
        # is constrained, but we strongly bias against them.
        # More doubles, slightly fewer quads.
        target_size = random.choices([1, 2, 3, 4, 5], weights=[1, 16, 8, 3, 2], k=1)[0]

        cage_cells = [start]
        unassigned.remove(start)

        # grow cage
        for step in range(target_size - 1):
            frontier: List[Tuple[int, int]] = []
            for (r, c) in cage_cells:
                for nr, nc in _neighbors(r, c):
                    if (nr, nc) in unassigned and (nr, nc) not in frontier:
                        frontier.append((nr, nc))

            if not frontier:
                break

            # If we're making a 2-cell cage, bias neighbor choice so the sum
            # is more often very small (<=7) or very large (>=14).
            if target_size == 2 and step == 0:
                sr, sc = start
                base = solution[sr][sc]
                weighted: List[Tuple[int, int]] = []
                weights: List[float] = []
                for (nr, nc) in frontier:
                    s = base + solution[nr][nc]
                    # Prefer extreme sums.
                    w = 6.0 if (s <= 7 or s >= 14) else 1.0
                    weighted.append((nr, nc))
                    weights.append(w)
                nxt = random.choices(weighted, weights=weights, k=1)[0]
            else:
                nxt = random.choice(frontier)
            cage_cells.append(nxt)
            unassigned.remove(nxt)

        cage_sum = sum(solution[r][c] for r, c in cage_cells)
        cages.append(Cage(sum=cage_sum, cells=sorted(cage_cells)))

    cages = _merge_single_cell_cages(cages)
    return _normalize_cages(solution, cages)


def _normalize_cages(solution: Grid, cages: List[Cage]) -> List[Cage]:
    """Ensure cages form a full, non-overlapping partition of the grid.

    If any cells are missing (or duplicated), this normalizes by:
    - dropping duplicates (first cage wins)
    - recomputing sums from `solution`
    - adding any missing cells as singleton cages
    """

    seen: set[Tuple[int, int]] = set()
    normalized: List[Cage] = []

    for cage in cages:
        unique_cells: List[Tuple[int, int]] = []
        for cell in cage.cells:
            if cell in seen:
                continue
            seen.add(cell)
            unique_cells.append(cell)

        if not unique_cells:
            continue

        cage_sum = sum(solution[r][c] for r, c in unique_cells)
        normalized.append(Cage(sum=cage_sum, cells=sorted(unique_cells)))

    for r in range(9):
        for c in range(9):
            if (r, c) not in seen:
                normalized.append(Cage(sum=solution[r][c], cells=[(r, c)]))

    return normalized


def _merge_single_cell_cages(cages: List[Cage]) -> List[Cage]:
    """Merge any 1-cell cages into an adjacent cage.

    This reduces the frequency of singleton cages without changing correctness.
    """

    # Merge singletons one-at-a-time. This avoids subtle ordering bugs where a
    # cage can be used as a merge target and then later removed as a singleton.
    cages = list(cages)

    while True:
        cell_to_idx: Dict[Tuple[int, int], int] = {}
        for idx, cage in enumerate(cages):
            for cell in cage.cells:
                cell_to_idx[cell] = idx

        single_indices = [i for i, cage in enumerate(cages) if len(cage.cells) == 1]
        if not single_indices:
            return cages

        sidx = single_indices[0]
        (r, c) = cages[sidx].cells[0]

        neighbor_idxs: List[int] = []
        for nr, nc in _neighbors(r, c):
            nidx = cell_to_idx.get((nr, nc))
            if nidx is None or nidx == sidx:
                continue
            if nidx not in neighbor_idxs:
                neighbor_idxs.append(nidx)

        if not neighbor_idxs:
            # Should be extremely rare; leave as-is.
            return cages

        target = min(neighbor_idxs, key=lambda i: len(cages[i].cells))
        merged_cells = sorted({*cages[target].cells, (r, c)})
        merged_sum = cages[target].sum + cages[sidx].sum
        cages[target] = Cage(sum=merged_sum, cells=merged_cells)
        cages.pop(sidx)


def cages_to_render_payload(cages: List[Cage]) -> dict:
    """Return cage labels and per-cell borders for simple CSS rendering."""

    cell_to_cage: Dict[Tuple[int, int], int] = {}
    for idx, cage in enumerate(cages):
        for cell in cage.cells:
            cell_to_cage[cell] = idx

    labels: Dict[str, int] = {}
    borders: Dict[str, Dict[str, bool]] = {}

    for cage in cages:
        tl = min(cage.cells, key=lambda rc: (rc[0], rc[1]))
        labels[f"{tl[0]}-{tl[1]}"] = cage.sum

    for r in range(9):
        for c in range(9):
            # Be defensive: if something goes wrong upstream, don't crash.
            cid = cell_to_cage.get((r, c), -1)
            top = r == 0 or cell_to_cage.get((r - 1, c), -2) != cid
            bottom = r == 8 or cell_to_cage.get((r + 1, c), -2) != cid
            left = c == 0 or cell_to_cage.get((r, c - 1), -2) != cid
            right = c == 8 or cell_to_cage.get((r, c + 1), -2) != cid
            borders[f"{r}-{c}"] = {
                "top": top,
                "bottom": bottom,
                "left": left,
                "right": right,
            }

    return {"labels": labels, "borders": borders}


app = FastAPI(title="Killer Sudoku")

BASE_DIR = Path(__file__).resolve().parent

app.mount(
    "/static",
    StaticFiles(directory=str(BASE_DIR / "static")),
    name="static",
)

templates = Jinja2Templates(directory=str(BASE_DIR / "templates"))


# Dev-only in-memory puzzle store.
# In production you'd use a DB or signed/encrypted client-side state.
PUZZLES: Dict[str, Grid] = {}
CAGES: Dict[str, List[Cage]] = {}


def _cage_index(cages: List[Cage]) -> Dict[Tuple[int, int], Cage]:
    out: Dict[Tuple[int, int], Cage] = {}
    for cage in cages:
        for cell in cage.cells:
            out[cell] = cage
    return out


def _min_max_sum(available: List[int], k: int) -> Tuple[int, int]:
    if k <= 0:
        return (0, 0)
    av = sorted(available)
    if len(av) < k:
        return (10**9, -10**9)
    return (sum(av[:k]), sum(av[-k:]))


def _candidates_for_cell(
    r: int,
    c: int,
    fixed: Dict[Tuple[int, int], int],
    cage: Cage,
) -> List[int]:
    used_row = {v for (rr, cc), v in fixed.items() if rr == r}
    used_col = {v for (rr, cc), v in fixed.items() if cc == c}
    br = (r // 3) * 3
    bc = (c // 3) * 3
    used_box = {v for (rr, cc), v in fixed.items() if br <= rr < br + 3 and bc <= cc < bc + 3}

    used_cage = {fixed[cell] for cell in cage.cells if cell in fixed}

    fixed_sum = sum(used_cage)
    remaining_cells = len([cell for cell in cage.cells if cell not in fixed and cell != (r, c)])

    candidates: List[int] = []
    for v in range(1, 10):
        if v in used_row or v in used_col or v in used_box:
            continue
        # Standard killer sudoku rule: no repeats in a cage.
        if v in used_cage:
            continue

        target_remaining = cage.sum - fixed_sum - v
        if remaining_cells == 0:
            if target_remaining != 0:
                continue
        else:
            available = [d for d in range(1, 10) if d not in used_cage and d != v]
            mn, mx = _min_max_sum(available, remaining_cells)
            if not (mn <= target_remaining <= mx):
                continue

        candidates.append(v)

    return candidates


def _compute_candidates(
    cages: List[Cage],
    fixed: Dict[Tuple[int, int], int],
) -> Dict[Tuple[int, int], List[int]]:
    cage_by_cell = _cage_index(cages)
    out: Dict[Tuple[int, int], List[int]] = {}
    for r in range(9):
        for c in range(9):
            if (r, c) in fixed:
                continue
            cage = cage_by_cell.get((r, c))
            if cage is None:
                out[(r, c)] = []
                continue
            out[(r, c)] = _candidates_for_cell(r, c, fixed, cage)
    return out


def _hidden_single_step(
    candidates: Dict[Tuple[int, int], List[int]],
    unit: List[Tuple[int, int]],
) -> Optional[Tuple[Tuple[int, int], int]]:
    positions: Dict[int, List[Tuple[int, int]]] = {d: [] for d in range(1, 10)}
    for cell in unit:
        for d in candidates.get(cell, []):
            positions[d].append(cell)

    for d, cells in positions.items():
        if len(cells) == 1:
            return (cells[0], d)
    return None


def _logic_next_step(
    cages: List[Cage],
    fixed: Dict[Tuple[int, int], int],
) -> Tuple[Optional[Tuple[int, int]], Optional[int]]:
    """Return a single forced move using basic no-guess logic.

    Strategies:
    - Naked single (a cell has exactly 1 candidate)
    - Hidden single (within any row/col/box)
    """

    candidates = _compute_candidates(cages, fixed)

    # Contradiction check
    for cell, cand in candidates.items():
        if cell not in fixed and len(cand) == 0:
            return (None, None)

    # Naked singles
    for cell, cand in candidates.items():
        if len(cand) == 1:
            return (cell, cand[0])

    # Hidden singles in rows
    for r in range(9):
        unit = [(r, c) for c in range(9) if (r, c) not in fixed]
        step = _hidden_single_step(candidates, unit)
        if step is not None:
            return (step[0], step[1])

    # Hidden singles in cols
    for c in range(9):
        unit = [(r, c) for r in range(9) if (r, c) not in fixed]
        step = _hidden_single_step(candidates, unit)
        if step is not None:
            return (step[0], step[1])

    # Hidden singles in boxes
    for br in range(0, 9, 3):
        for bc in range(0, 9, 3):
            unit = [
                (r, c)
                for r in range(br, br + 3)
                for c in range(bc, bc + 3)
                if (r, c) not in fixed
            ]
            step = _hidden_single_step(candidates, unit)
            if step is not None:
                return (step[0], step[1])

    return (None, None)


def is_logic_solved_by_cages(cages: List[Cage], solution: Grid, max_steps: int = 200) -> bool:
    """Try to solve from cages alone using basic no-guess logic.

    This is a pragmatic filter; it does not guarantee "human-like" difficulty,
    but ensures we can solve without guessing using the implemented rules.
    """

    fixed: Dict[Tuple[int, int], int] = {}
    for _ in range(max_steps):
        cell, value = _logic_next_step(cages, fixed)
        if cell is None or value is None:
            return len(fixed) == 81
        # Assign the true value (since we're filtering generation).
        r, c = cell
        fixed[cell] = solution[r][c]
        if len(fixed) == 81:
            return True

    return False


@app.get("/", response_class=HTMLResponse)
def index(request: Request):
    return templates.TemplateResponse("index.html", {"request": request})


@app.post("/api/new")
def api_new():
    # Regenerate until we find a puzzle solvable by our no-guess logic.
    # This keeps puzzles playable without relying on guessing.
    for _ in range(50):
        solution = generate_solution()
        cages = generate_cages(solution)
        if is_logic_solved_by_cages(cages, solution):
            break
    else:
        # Fallback: return the last generated one.
        solution = generate_solution()
        cages = generate_cages(solution)

    puzzle_id = secrets.token_urlsafe(16)
    PUZZLES[puzzle_id] = solution
    CAGES[puzzle_id] = cages

    return {
        "puzzle_id": puzzle_id,
        "cages": cages_to_render_payload(cages),
    }


def _parse_cell(value: Optional[str]) -> Optional[int]:
    if value is None:
        return None
    value = str(value).strip()
    if value == "":
        return None
    if not value.isdigit():
        return None
    n = int(value)
    if n < 1 or n > 9:
        return None
    return n


@app.post("/api/check")
def api_check(payload: dict):
    puzzle_id = payload.get("puzzle_id")
    if not puzzle_id or puzzle_id not in PUZZLES:
        return {"error": "unknown puzzle_id"}

    solution = PUZZLES[puzzle_id]

    grid_in = payload.get("grid")
    if not isinstance(grid_in, list) or len(grid_in) != 9:
        return {"error": "grid must be 9x9"}

    correctness: List[List[Optional[bool]]] = []
    complete = True

    for r in range(9):
        row = grid_in[r]
        if not isinstance(row, list) or len(row) != 9:
            return {"error": "grid must be 9x9"}

        corr_row: List[Optional[bool]] = []
        for c in range(9):
            val = _parse_cell(row[c])
            if val is None:
                corr_row.append(None)
                complete = False
            else:
                ok = val == solution[r][c]
                corr_row.append(ok)
                if not ok:
                    complete = False
        correctness.append(corr_row)

    return {"correctness": correctness, "complete": complete}


@app.post("/api/hint")
def api_hint(payload: dict):
    """Return a cell that is logically forced given the currently-correct entries.

    We only treat entries that match the true solution as 'fixed' constraints;
    incorrect guesses won't block hints.
    """

    puzzle_id = payload.get("puzzle_id")
    if not puzzle_id or puzzle_id not in PUZZLES or puzzle_id not in CAGES:
        return {"error": "unknown puzzle_id"}

    solution = PUZZLES[puzzle_id]
    cages = CAGES[puzzle_id]
    cage_by_cell = _cage_index(cages)

    grid_in = payload.get("grid")
    if not isinstance(grid_in, list) or len(grid_in) != 9:
        return {"error": "grid must be 9x9"}

    fixed: Dict[Tuple[int, int], int] = {}
    for r in range(9):
        row = grid_in[r]
        if not isinstance(row, list) or len(row) != 9:
            return {"error": "grid must be 9x9"}
        for c in range(9):
            val = _parse_cell(row[c])
            if val is None:
                continue
            if val == solution[r][c]:
                fixed[(r, c)] = val

    cell, value = _logic_next_step(cages, fixed)
    if cell is None or value is None:
        return {"hint": None}

    r, c = cell
    return {"hint": {"row": r, "col": c}}
