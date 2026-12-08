from __future__ import annotations

import heapq
from typing import TextIO

from .bitset_utils import CppMT19937, cpp_uniform_int_distribution
from .generate import getBatchNum, getDataEntryUsage, getInstrNum, getWeightedFactorDataUsage
from .mci_struct import FFType, Block, Pack, Variable


_random_pop_gen = CppMT19937(233)
_db_partition_gen = CppMT19937(233)
_ldg_partition_gen = CppMT19937(233)


def random_pop_from_vector(v: list[int]) -> int:
    if not v:
        raise RuntimeError("vector is empty")

    idx = cpp_uniform_int_distribution(_random_pop_gen, 0, len(v) - 1)
    value = v[idx]
    v[idx], v[-1] = v[-1], v[idx]
    v.pop()
    return value


def pop_max_occupation_from_vector(v: list[int], variables: list[Variable]) -> int:
    if not v:
        raise RuntimeError("vector is empty")

    selected_idx = max(
        range(len(v)),
        key=lambda idx: (
            getInstrNum(variables[v[idx]].functions) * getBatchNum(variables[v[idx]].num_labels),
            variables[v[idx]].num_labels,
            -v[idx],
        ),
    )
    value = v[selected_idx]
    v[selected_idx], v[-1] = v[-1], v[selected_idx]
    v.pop()
    return value


def prepare_dep_graph(variables: list[Variable]) -> None:
    for var in variables:
        var.dependency_edge.clear()
        var.instr_overhead = 0
        for func in var.functions:
            for arg in func.args:
                assert arg != var.id
                hit_index = -1
                for i, pair in enumerate(var.dependency_edge):
                    if pair[0] == arg:
                        hit_index = i
                        break
                if hit_index == -1:
                    var.dependency_edge.append((arg, 1))
                else:
                    target, weight = var.dependency_edge[hit_index]
                    var.dependency_edge[hit_index] = (target, weight + 1)
        var.instr_overhead = getInstrNum(var.functions)


def greedy_coloring(variables: list[Variable]) -> int:
    is_colored = [False] * len(variables)
    max_assigned_color = -1
    for var in variables:
        neighbor_colors: set[int] = set()
        for dep in var.dependency_edge:
            if is_colored[dep[0]]:
                neighbor_colors.add(variables[dep[0]].phase)

        color = 0
        while color in neighbor_colors:
            color += 1

        var.phase = color
        max_assigned_color = max(max_assigned_color, color)
        is_colored[var.id] = True

    print(f"Greedy coloring assigned {max_assigned_color + 1} colors.")
    return max_assigned_color + 1


def welsh_powell_coloring(variables: list[Variable]) -> int:
    id_degree_list: list[tuple[int, int]] = []
    for var in variables:
        id_degree_list.append((var.id, len(var.dependency_edge)))

    id_degree_list.sort(key=lambda item: item[1], reverse=True)

    is_colored = [False] * len(variables)
    uncolored_count = len(variables)
    cur_color = 0

    while uncolored_count > 0:
        i = 0
        while i < len(id_degree_list):
            if not is_colored[i]:
                break
            i += 1

        is_colored[i] = True
        variables[id_degree_list[i][0]].phase = cur_color
        uncolored_count -= 1

        while i < len(id_degree_list):
            if is_colored[i]:
                i += 1
                continue

            can_color = True
            for dep in variables[id_degree_list[i][0]].dependency_edge:
                if variables[dep[0]].phase == cur_color:
                    can_color = False
                    break

            if can_color:
                is_colored[i] = True
                variables[id_degree_list[i][0]].phase = cur_color
                uncolored_count -= 1
            i += 1

        cur_color += 1

    print(f"Welsh-Powell coloring assigned {cur_color} colors.")
    return cur_color


def DSATUR_coloring(variables: list[Variable]) -> int:
    node_count = len(variables)
    if node_count == 0:
        print("DSATUR coloring assigned 0 colors.")
        return 0

    neighbors: list[tuple[int, ...]] = [tuple(dep[0] for dep in var.dependency_edge) for var in variables]
    degree = [len(neighbor_list) for neighbor_list in neighbors]
    neighbor_colors: list[set[int]] = [set() for _ in range(node_count)]
    colored = [False] * node_count
    version = [0] * node_count

    # Max saturation degree, then max degree, then min vertex id.
    heap: list[tuple[int, int, int, int]] = [(-0, -degree[idx], idx, 0) for idx in range(node_count)]
    heapq.heapify(heap)

    assigned_max_color = -1
    colored_count = 0

    while colored_count < node_count:
        while True:
            _, _, selected, entry_version = heapq.heappop(heap)
            if colored[selected] or entry_version != version[selected]:
                continue
            break

        used_colors = neighbor_colors[selected]
        color = 0
        while color in used_colors:
            color += 1

        variables[selected].phase = color
        colored[selected] = True
        colored_count += 1
        if color > assigned_max_color:
            assigned_max_color = color

        for dep_var_id in neighbors[selected]:
            if colored[dep_var_id]:
                continue
            dep_colors = neighbor_colors[dep_var_id]
            if color in dep_colors:
                continue
            dep_colors.add(color)
            version[dep_var_id] += 1
            heapq.heappush(heap, (-len(dep_colors), -degree[dep_var_id], dep_var_id, version[dep_var_id]))

    print(f"DSATUR coloring assigned {assigned_max_color + 1} colors.")
    return assigned_max_color + 1


def _four_lane_cycles(weights: list[int]) -> int:
    lanes = [0, 0, 0, 0]
    for weight in sorted(weights, reverse=True):
        lane = lanes.index(min(lanes))
        lanes[lane] += weight
    return max(lanes)


def refine_broadcast_coloring(variables: list[Variable], phases: int, *, peak_only: bool = False) -> bool:
    """Refine a legal coloring when the replica port has more work than the EUs.

    Return whether the mapper should issue short shared updates first.
    """
    if phases < 2 or not variables:
        return False
    blocks = max(v.partition for v in variables) + 1
    neighbors = _build_undirected_neighbors(variables)
    subscribers = [set() for _ in variables]
    for reader in variables:
        for func in reader.functions:
            for producer in set(func.args).union(func.cnf_ordered_vars):
                if reader.partition != variables[producer].partition:
                    subscribers[producer].add(reader.partition)

    jobs = [[[] for _ in range(blocks)] for _ in range(phases)]
    receives = [[0] * blocks for _ in range(phases)]
    weights = [max(1, v.instr_overhead) * getBatchNum(v.num_labels) for v in variables]
    for v, destinations, weight in zip(variables, subscribers, weights):
        jobs[v.phase][v.partition].append(weight)
        for b in destinations:
            receives[v.phase][b] += 1

    lane_cycles = [[_four_lane_cycles(cell) for cell in phase] for phase in jobs]
    compute = sum(max(row) for row in lane_cycles)
    receive = sum(max(row) for row in receives)
    print(f"Broadcast phase estimates: compute={compute}, replica commits={receive}")
    if receive <= compute:
        return False

    if peak_only:
        _minimize_phase_peaks(variables, neighbors, subscribers, weights, jobs, lane_cycles, receives)
        return False

    # In quarter-cycle units, a receiver write has four times the weight
    # of one owner instruction distributed over four execution lanes.
    contributions = [[(v.partition, w)] + [(b, 4) for b in sorted(destinations)]
                     for v, w, destinations in zip(variables, weights, subscribers)]
    loads = [[0] * blocks for _ in range(phases)]
    for v, work in zip(variables, contributions):
        for b, weight in work:
            loads[v.phase][b] += weight
    totals = [sum(row) for row in loads]
    order = sorted(range(len(variables)), key=lambda i: -len(neighbors[i]))
    for _ in range(4):
        moves = 0
        for i in order:
            v = variables[i]
            old = v.phase
            forbidden = {variables[u].phase for u in neighbors[i]}
            work = contributions[i]
            total = sum(w for _, w in work)
            # Exact change in the two phases' load SSE, scaled by blocks / 2.
            norm = blocks * sum(w * w for _, w in work) - total * total
            best, best_delta = old, 0
            for c in range(phases):
                if c == old or c in forbidden:
                    continue
                delta = norm + blocks * sum(w * (loads[c][b] - loads[old][b]) for b, w in work)
                delta -= total * (totals[c] - totals[old])
                if delta < best_delta:
                    best, best_delta = c, delta
            if best != old:
                for b, w in work:
                    loads[old][b] -= w
                    loads[best][b] += w
                totals[old] -= total
                totals[best] += total
                v.phase = best
                moves += 1
        if not moves:
            break
    return True


def _minimize_phase_peaks(variables, neighbors, subscribers, weights, work, compute, receives):
    """Minimize the sum of modeled phase durations, then the squared block loads."""
    phases = len(work)

    def score(c):
        # The four execution units and the replica port can operate concurrently.
        loads = [max(a, b) for a, b in zip(compute[c], receives[c])]
        return max(loads), sum(x * x for x in loads)

    def change(i, c, add):
        v = variables[i]
        jobs = work[c][v.partition]
        if add:
            jobs.append(weights[i])
        else:
            jobs.remove(weights[i])
        compute[c][v.partition] = _four_lane_cycles(jobs)
        for b in subscribers[i]:
            receives[c][b] += 1 if add else -1

    scores = [score(c) for c in range(phases)]
    initial_cycles = sum(peak for peak, _ in scores)
    order = sorted(range(len(variables)), key=lambda i: -weights[i])
    for _ in range(3):
        moves = 0
        for i in order:
            v = variables[i]
            old = v.phase
            blocked = {variables[u].phase for u in neighbors[i]}
            change(i, old, False)
            reduced = score(old)
            best, delta = old, (0, 0)
            for c in range(phases):
                if c == old or c in blocked:
                    continue
                change(i, c, True)
                added = score(c)
                change(i, c, False)
                diff = tuple(reduced[j] + added[j] - scores[c][j] - scores[old][j] for j in (0, 1))
                if diff < delta:
                    best, delta = c, diff
            change(i, best, True)
            if best != old:
                v.phase = best
                scores[old], scores[best] = reduced, score(best)
                moves += 1
        if not moves:
            break
    final_cycles = sum(peak for peak, _ in scores)
    print(f"Modeled phase cycles: initial={initial_cycles}, refined={final_cycles}")


def balanced_satur_coloring_after_partition(
    variables: list[Variable],
    base_color_count: int | None = None,
    allow_extra_colors: int = 5,
    max_passes: int = 3,
) -> int:
    if not variables:
        return 0

    partition_count = max(var.partition for var in variables) + 1
    if partition_count <= 0:
        raise RuntimeError("Invalid partition state for balanced coloring.")
    for var in variables:
        if var.partition < 0:
            raise RuntimeError(f"Invalid partition for var {var.id}: {var.partition}")

    if base_color_count is None:
        inferred = max(var.phase for var in variables) + 1
        base_color_count = max(1, inferred)
    else:
        base_color_count = max(1, int(base_color_count))

    color_cap = base_color_count + max(0, int(allow_extra_colors))

    # Keep only a bounded color range to prevent color explosion.
    for var in variables:
        if var.phase < 0:
            var.phase = var.id % color_cap
        elif var.phase >= color_cap:
            var.phase = var.phase % color_cap

    neighbors = _build_undirected_neighbors(variables)
    node_weight = [max(1, int(var.instr_overhead)) for var in variables]

    # color_load_by_partition[color][partition] = total instr_overhead bucket load
    color_load_by_partition: list[list[int]] = [[0 for _ in range(partition_count)] for _ in range(color_cap)]
    color_total_load: list[int] = [0 for _ in range(color_cap)]
    color_sumsq_load: list[int] = [0 for _ in range(color_cap)]

    for vid, var in enumerate(variables):
        c = var.phase
        p = var.partition
        w = node_weight[vid]
        prev = color_load_by_partition[c][p]
        color_load_by_partition[c][p] = prev + w
        color_total_load[c] += w
        color_sumsq_load[c] += 2 * prev * w + w * w

    def _delta_sse_if_move(vid: int, old_c: int, new_c: int) -> float:
        if old_c == new_c:
            return 0.0
        p = variables[vid].partition
        w = node_weight[vid]

        # Old color after removing v
        old_total_before = color_total_load[old_c]
        old_part_before = color_load_by_partition[old_c][p]
        old_sumsq_before = color_sumsq_load[old_c]
        old_total_after = old_total_before - w
        old_sumsq_after = old_sumsq_before - (2 * (old_part_before - w) * w + w * w)

        # New color after adding v
        new_total_before = color_total_load[new_c]
        new_part_before = color_load_by_partition[new_c][p]
        new_sumsq_before = color_sumsq_load[new_c]
        new_total_after = new_total_before + w
        new_sumsq_after = new_sumsq_before + 2 * new_part_before * w + w * w

        old_sse_before = float(old_sumsq_before) - (float(old_total_before) * float(old_total_before) / float(partition_count))
        old_sse_after = float(old_sumsq_after) - (float(old_total_after) * float(old_total_after) / float(partition_count))
        new_sse_before = float(new_sumsq_before) - (float(new_total_before) * float(new_total_before) / float(partition_count))
        new_sse_after = float(new_sumsq_after) - (float(new_total_after) * float(new_total_after) / float(partition_count))

        return (old_sse_after + new_sse_after) - (old_sse_before + new_sse_before)

    move_count = 0
    for _ in range(max(1, int(max_passes))):
        moved_this_pass = False

        # SAT-guided processing order based on current coloring state.
        sat_deg = [0 for _ in range(len(variables))]
        for vid in range(len(variables)):
            neigh_colors: set[int] = set()
            for nb in neighbors[vid]:
                neigh_colors.add(variables[nb].phase)
            sat_deg[vid] = len(neigh_colors)

        order = sorted(
            range(len(variables)),
            key=lambda vid: (-sat_deg[vid], -len(variables[vid].dependency_edge), vid),
        )

        for vid in order:
            old_c = variables[vid].phase

            legal_colors: list[int] = []
            for c in range(color_cap):
                conflict = False
                for nb in neighbors[vid]:
                    if variables[nb].phase == c:
                        conflict = True
                        break
                if not conflict:
                    legal_colors.append(c)

            if not legal_colors:
                continue

            best_c = old_c
            best_delta = 0.0
            for c in legal_colors:
                delta = _delta_sse_if_move(vid, old_c, c)
                if delta < best_delta:
                    best_delta = delta
                    best_c = c

            if best_c == old_c:
                continue

            p = variables[vid].partition
            w = node_weight[vid]

            old_part_before = color_load_by_partition[old_c][p]
            color_load_by_partition[old_c][p] -= w
            color_total_load[old_c] -= w
            color_sumsq_load[old_c] -= 2 * (old_part_before - w) * w + w * w

            new_part_before = color_load_by_partition[best_c][p]
            color_load_by_partition[best_c][p] += w
            color_total_load[best_c] += w
            color_sumsq_load[best_c] += 2 * new_part_before * w + w * w

            variables[vid].phase = best_c
            move_count += 1
            moved_this_pass = True

        if not moved_this_pass:
            break

    color_num = color_cap
    print(
        f"Balanced-SAT post-partition coloring assigned {color_num} colors "
        f"(base={base_color_count}, extra_cap={allow_extra_colors}, moves={move_count})."
    )
    return color_num


def profile_coloring(variables: list[Variable], color_sets: list[set[int]], log_stream: TextIO) -> None:
    for var in variables:
        color_sets[var.phase].add(var.id)
        log_stream.write(f"Variable ID: {var.id}, Color: {var.phase}\n")

    for i in range(len(color_sets)):
        log_stream.write(f"Color {i} has {len(color_sets[i])} variables.\n")


def manual_coloring(color_file: str, variables: list[Variable]) -> int:
    with open(color_file, "r", encoding="utf-8") as fin:
        first = fin.readline().strip().split()
        color_num = int(first[0])

        for _ in range(len(variables)):
            line = fin.readline().strip().split()
            index = int(line[0])
            color = int(line[1])
            variables[index].phase = color

    return color_num


def manual_mapping(map_file: str, variables: list[Variable]) -> int:
    with open(map_file, "r", encoding="utf-8") as fin:
        first = fin.readline().strip().split()
        partition_num = int(first[0])

        for i in range(len(variables)):
            line = fin.readline().strip().split()
            index = int(line[0])
            partition = int(line[1])
            assert i == index
            variables[index].partition = partition

    return partition_num


def estimate_ways_num(variables: list[Variable]) -> int:
    estimated_ways_num = 0

    nv = len(variables)
    if nv < 32:
        estimated_ways_num = 2
    elif nv < 128:
        estimated_ways_num = nv // 16
    elif nv < 1024:
        estimated_ways_num = nv // 32 + 4
    elif nv < 4096:
        estimated_ways_num = nv // 64 + 8
    else:
        estimated_ways_num = 64

    return estimated_ways_num


def hash_partitioning(variables: list[Variable], color_sets: list[set[int]], k: int) -> None:
    for color_set in color_sets:
        cnt = 0
        for var_id in sorted(color_set):
            variables[var_id].partition = cnt % k
            cnt += 1


def detailed_balanced_partitioning(variables: list[Variable], color_sets: list[set[int]], k: int) -> None:
    partition_sizes = [0] * k
    for color_set in color_sets:
        partition_sizes = [0] * k
        for var_id in sorted(color_set):
            min_size = min(partition_sizes)
            candidate_partitions: list[int] = []
            for p in range(k):
                if partition_sizes[p] == min_size:
                    candidate_partitions.append(p)

            if len(candidate_partitions) == 1:
                selected_partition = candidate_partitions[0]
            else:
                idx = cpp_uniform_int_distribution(_db_partition_gen, 0, len(candidate_partitions) - 1)
                selected_partition = candidate_partitions[idx]

            variables[var_id].partition = selected_partition
            partition_sizes[selected_partition] += variables[var_id].instr_overhead


def detailed_balanced_LDG_partitioning(variables: list[Variable], color_sets: list[set[int]], k: int) -> None:
    partition_sizes = [0] * k
    for color_set in color_sets:
        total_instr_overhead = 0
        for var_id in color_set:
            total_instr_overhead += variables[var_id].instr_overhead

        avg_partition_size = total_instr_overhead // k
        max_partition_size = avg_partition_size * 2

        partition_sizes = [0] * k
        for var_id in sorted(color_set):
            scores = [0.0] * k
            for dep in variables[var_id].dependency_edge:
                neighbor_partition = variables[dep[0]].partition
                if 0 <= neighbor_partition < k:
                    scores[neighbor_partition] += dep[1]

            for p in range(k):
                penalty = 1.0 - float(partition_sizes[p] + variables[var_id].instr_overhead) / float(max_partition_size)
                scores[p] *= penalty

            max_score = max(scores)
            candidate_partitions: list[int] = []
            for p in range(k):
                if scores[p] == max_score:
                    candidate_partitions.append(p)

            if len(candidate_partitions) == 1:
                selected_partition = candidate_partitions[0]
            else:
                idx = cpp_uniform_int_distribution(_ldg_partition_gen, 0, len(candidate_partitions) - 1)
                selected_partition = candidate_partitions[idx]

            variables[var_id].partition = selected_partition
            partition_sizes[selected_partition] += variables[var_id].instr_overhead


def _build_metis_csr(variables: list[Variable]) -> tuple[list[int], list[int], list[int], list[int]]:
    node_count = len(variables)
    neighbor_weights: list[dict[int, int]] = [dict() for _ in range(node_count)]
    for src, var in enumerate(variables):
        for dst, weight in var.dependency_edge:
            if dst < 0 or dst >= node_count:
                raise RuntimeError(f"Invalid dependency target for var {src}: {dst}")
            if dst == src:
                continue
            edge_weight = int(weight)
            neighbor_weights[src][dst] = neighbor_weights[src].get(dst, 0) + edge_weight
            neighbor_weights[dst][src] = neighbor_weights[dst].get(src, 0) + edge_weight

    xadj: list[int] = [0]
    adjncy: list[int] = []
    eweights: list[int] = []
    for src in range(node_count):
        for dst in sorted(neighbor_weights[src]):
            adjncy.append(dst)
            eweights.append(int(neighbor_weights[src][dst]))
        xadj.append(len(adjncy))

    vweights = [max(1, int(var.instr_overhead)) for var in variables]
    return xadj, adjncy, eweights, vweights


def _build_undirected_edge_list(variables: list[Variable]) -> list[tuple[int, int, int]]:
    edge_weight_map: dict[tuple[int, int], int] = {}
    node_count = len(variables)
    for src, var in enumerate(variables):
        for dst, weight in var.dependency_edge:
            if dst < 0 or dst >= node_count:
                raise RuntimeError(f"Invalid dependency target for var {src}: {dst}")
            if dst == src:
                continue
            u, v = (src, dst) if src < dst else (dst, src)
            edge_weight_map[(u, v)] = edge_weight_map.get((u, v), 0) + int(weight)

    return [(u, v, w) for (u, v), w in sorted(edge_weight_map.items())]


def _build_undirected_neighbors(variables: list[Variable]) -> list[set[int]]:
    neighbors: list[set[int]] = [set() for _ in range(len(variables))]
    for src, var in enumerate(variables):
        for dst, _weight in var.dependency_edge:
            if 0 <= dst < len(variables) and dst != src:
                neighbors[src].add(dst)
                neighbors[dst].add(src)
    return neighbors


def _rebalance_coloring_after_metis(variables: list[Variable], max_passes: int = 10) -> int:
    if not variables:
        return 0

    color_num = max(var.phase for var in variables) + 1
    part_num = max(var.partition for var in variables) + 1
    if color_num <= 1 or part_num <= 1:
        return 0

    neighbors = _build_undirected_neighbors(variables)

    # Track per-(partition,color) load using instruction overhead to reflect execution load.
    load = [[0 for _ in range(color_num)] for _ in range(part_num)]
    color_total = [0 for _ in range(color_num)]
    for var in variables:
        weight = max(1, int(var.instr_overhead))
        load[var.partition][var.phase] += weight
        color_total[var.phase] += weight

    color_target = [total / float(part_num) for total in color_total]

    vars_by_part_color: list[list[set[int]]] = [[set() for _ in range(color_num)] for _ in range(part_num)]
    for var in variables:
        vars_by_part_color[var.partition][var.phase].add(var.id)

    def score_delta(part: int, old_color: int, new_color: int, weight: int) -> float:
        old_before = abs(load[part][old_color] - color_target[old_color])
        old_after = abs((load[part][old_color] - weight) - color_target[old_color])
        new_before = abs(load[part][new_color] - color_target[new_color])
        new_after = abs((load[part][new_color] + weight) - color_target[new_color])
        return (old_after + new_after) - (old_before + new_before)

    move_count = 0
    for _ in range(max_passes):
        moved_this_pass = False
        for part in range(part_num):
            heavy_colors = sorted(
                range(color_num),
                key=lambda c: (load[part][c] - color_target[c], load[part][c]),
                reverse=True,
            )
            for old_color in heavy_colors:
                if load[part][old_color] <= color_target[old_color]:
                    continue
                candidate_vars = sorted(
                    vars_by_part_color[part][old_color],
                    key=lambda vid: (max(1, int(variables[vid].instr_overhead)), -vid),
                    reverse=True,
                )
                moved_one = False
                for vid in candidate_vars:
                    var = variables[vid]
                    weight = max(1, int(var.instr_overhead))

                    target_colors = sorted(
                        range(color_num),
                        key=lambda c: (load[part][c] - color_target[c], load[part][c], c),
                    )
                    for new_color in target_colors:
                        if new_color == old_color:
                            continue

                        # Keep coloring legality: no adjacent vertex can share the target color.
                        conflict = False
                        for nb in neighbors[vid]:
                            if variables[nb].phase == new_color:
                                conflict = True
                                break
                        if conflict:
                            continue

                        delta = score_delta(part, old_color, new_color, weight)
                        if delta >= 0:
                            continue

                        vars_by_part_color[part][old_color].remove(vid)
                        vars_by_part_color[part][new_color].add(vid)
                        load[part][old_color] -= weight
                        load[part][new_color] += weight
                        variables[vid].phase = new_color
                        move_count += 1
                        moved_this_pass = True
                        moved_one = True
                        break

                    if moved_one:
                        break

        if not moved_this_pass:
            break

    return move_count


def metis_partitioning(variables: list[Variable], k: int, *, rebalance: bool = False) -> None:
    if k <= 0:
        raise RuntimeError(f"Invalid partition count for METIS: {k}")

    node_count = len(variables)
    if node_count == 0:
        return
    if k > node_count:
        raise RuntimeError(f"METIS requires partition count <= number of variables, got k={k}, n={node_count}")

    try:
        import pymetis
    except ImportError as exc:
        raise RuntimeError("pymetis is required for METIS partitioning. Install it with 'pip install pymetis'.") from exc

    xadj, adjncy, eweights, vweights = _build_metis_csr(variables)
    options = pymetis.Options(seed=233)
    try:
        edgecuts, membership = pymetis.part_graph(
            k,
            xadj=xadj,
            adjncy=adjncy,
            vweights=vweights,
            eweights=eweights,
            options=options,
            contiguous=True,
        )
    except Exception as exc:
        # Some workloads (e.g., disconnected graphs) cannot satisfy contiguous partitioning.
        # pymetis may mask detailed reasons, so always retry without contiguous constraint.
        print(
            "[WARN] METIS contiguous partitioning failed; retry with contiguous=False. "
            f"Reason: {exc}"
        )
        try:
            edgecuts, membership = pymetis.part_graph(
                k,
                xadj=xadj,
                adjncy=adjncy,
                vweights=vweights,
                eweights=eweights,
                options=options,
                contiguous=False,
            )
        except Exception as retry_exc:
            raise RuntimeError(f"METIS partitioning failed after contiguous fallback: {retry_exc}") from retry_exc

    for var_id, part in enumerate(membership):
        variables[var_id].partition = int(part)

    if rebalance:
        _rebalance_coloring_after_metis(variables)


def kahypar_partitioning(variables: list[Variable], k: int) -> None:
    if k <= 0:
        raise RuntimeError(f"Invalid partition count for KaHyPar: {k}")

    node_count = len(variables)
    if node_count == 0:
        return
    if k > node_count:
        raise RuntimeError(f"KaHyPar requires partition count <= number of variables, got k={k}, n={node_count}")

    try:
        import kahypar
    except ImportError as exc:
        raise RuntimeError("kahypar is required for KaHyPar partitioning. Install it with 'pip install kahypar'.") from exc

    edge_list = _build_undirected_edge_list(variables)
    if not edge_list:
        for var in variables:
            var.partition = var.id % k
        # move_count = _rebalance_coloring_after_metis(variables)
        print(f"KaHyPar post-color rebalance moved {move_count} variables.")
        return

    num_nets = len(edge_list)
    hyperedge_indices = [2 * idx for idx in range(num_nets + 1)]
    hyperedges: list[int] = []
    edge_weights: list[int] = []
    for u, v, w in edge_list:
        hyperedges.extend([u, v])
        edge_weights.append(max(1, int(w)))
    node_weights = [max(1, int(var.instr_overhead)) for var in variables]

    try:
        context = kahypar.Context()
        if not hasattr(context, "loadINIconfiguration"):
            raise RuntimeError("KaHyPar python binding does not expose loadINIconfiguration().")

        import os

        pkg_dir = os.path.dirname(kahypar.__file__) if hasattr(kahypar, "__file__") else ""
        candidate_inis: list[str] = []
        env_ini = os.environ.get("KAHYPAR_INI", "").strip()
        if env_ini:
            candidate_inis.append(env_ini)
        if pkg_dir:
            candidate_inis.append(os.path.join(pkg_dir, "config", "cut_rKaHyPar_sea20.ini"))
            candidate_inis.append(os.path.join(pkg_dir, "config", "km1_kKaHyPar_sea20.ini"))

        loaded_ini = None
        for ini_path in candidate_inis:
            if os.path.isfile(ini_path):
                context.loadINIconfiguration(ini_path)
                loaded_ini = ini_path
                break
        if loaded_ini is None:
            print(
                "[WARN] No usable KaHyPar preset .ini found; "
                "set KAHYPAR_INI or install package presets. Fallback to METIS."
            )
            metis_partitioning(variables, k)
            return

        # Keep behavior deterministic and quiet.
        if hasattr(context, "setK"):
            context.setK(k)
        if hasattr(context, "setEpsilon"):
            context.setEpsilon(0.03)
        if hasattr(context, "setSeed"):
            context.setSeed(233)
        if hasattr(context, "suppressOutput"):
            context.suppressOutput(True)

        hypergraph = kahypar.Hypergraph(
            node_count,
            num_nets,
            hyperedge_indices,
            hyperedges,
            k,
            edge_weights,
            node_weights,
        )
        kahypar.partition(hypergraph, context)
    except Exception as exc:
        print(f"[WARN] KaHyPar partitioning failed ({exc}); fallback to METIS.")
        metis_partitioning(variables, k)
        return

    for var_id in range(node_count):
        variables[var_id].partition = int(hypergraph.blockID(var_id))

    # MODIFICATION(#2): after KaHyPar partitioning, do local coloring rebalance.
    # move_count = _rebalance_coloring_after_metis(variables)
    print(f"KaHyPar post-color rebalance moved {move_count} variables.")


def profile_partitioning(variables: list[Variable], color_sets: list[set[int]], k: int, log_stream: TextIO) -> None:
    required_by_partitions: list[set[int]] = [set() for _ in variables]
    cut_edge_weights: list[int] = [0] * len(variables)

    for var in variables:
        source_partition = var.partition
        for dep_var_id, weight in var.dependency_edge:
            dep_partition = variables[dep_var_id].partition
            if dep_partition != source_partition:
                cut_edge_weights[var.id] += weight
                required_by_partitions[dep_var_id].add(source_partition)

    for color_idx, color_set in enumerate(color_sets):
        log_stream.write(f"Color Set{color_idx} Partitioning:\n")
        partition_sizes = [0] * k
        for var_id in sorted(color_set):
            log_stream.write(
                f"  Variable ID: {var_id}, Weight: {variables[var_id].instr_overhead}, "
                f"Assigned Partition: {variables[var_id].partition}, "
                f"Cut Edges: {cut_edge_weights[var_id]}, "
                f"Required By Partitions: {len(required_by_partitions[var_id])}\n"
            )
            partition_sizes[variables[var_id].partition] += variables[var_id].instr_overhead

        log_stream.write("  Partition Sizes:")
        for p in range(k):
            log_stream.write(f" P{p}: {partition_sizes[p]};")
        log_stream.write("\n")


def detailed_mapping(
    variables: list[Variable],
    blocks: list[Block],
    coloring_num: int,
    k: int,
    log_stream: TextIO,
    early_publish: bool = False,
) -> None:
    blocks.clear()
    for _ in range(k):
        block = Block()
        block.buffer_var_id = [[] for _ in range(coloring_num)]
        blocks.append(block)

    for i in range(len(variables)):
        blocks[variables[i].partition].buffer_var_id[variables[i].phase].append(i)

    for block_index, block in enumerate(blocks):
        block.variable_num = 0
        for phase_vars in block.buffer_var_id:
            block.variable_num += len(phase_vars)

        log_stream.write(f"block{block_index} has {block.variable_num} variables.\n")

        block.detailed_partition = [[[] for _ in range(coloring_num)] for _ in range(4)]
        block.phase_num = coloring_num
        block.phase_end_pc = [[0 for _ in range(4)] for _ in range(coloring_num)]
        block.dtt.clear()

        cur_alloc_pc = [0, 0, 0, 0]
        cur_phase_alloc = [0, 0, 0, 0]
        cur_alloc_vid = 0
        cur_alloc_data_addr = [0, 0, 0, 0]

        for i in range(coloring_num):
            variable_this_phase = len(block.buffer_var_id[i])
            cur_phase_alloc = [0, 0, 0, 0]
            pending = block.buffer_var_id[i]
            early = []
            # Seed the four lanes only when at least two waves of work are available.
            if early_publish and variable_this_phase >= 8:
                shared = (v for v in pending if variables[v].is_global)
                early = sorted(shared, key=lambda v: (
                    variables[v].instr_overhead * getBatchNum(variables[v].num_labels), v))[:4]
            for position in range(variable_this_phase):
                if position < len(early):
                    var = early[position]
                    pending.remove(var)
                else:
                    var = pop_max_occupation_from_vector(pending, variables)

                target = min(range(4), key=lambda idx: cur_phase_alloc[idx])

                block.detailed_partition[target][variables[var].phase].append(Pack())

                pack_ref = block.detailed_partition[target][variables[var].phase][-1]
                pack_idx = len(block.detailed_partition[target][variables[var].phase]) - 1
                assert i == variables[var].phase

                pack_ref.local_vid = cur_alloc_vid
                pack_ref.pack_size = variables[var].num_labels
                pack_ref.pack_occupy_cycle = getInstrNum(variables[var].functions) * getBatchNum(pack_ref.pack_size)
                pack_ref.instructions.clear()
                pack_ref.instr_pseudo_refer.clear()
                pack_ref.pack_pc_addr = cur_alloc_pc[target]
                pack_ref.pack_data_addr = cur_alloc_data_addr[target]

                pack_ref.pack_occupy_data = 0
                for func in variables[var].functions:
                    if func.type == FFType.Data:
                        this_data_occupy = getDataEntryUsage(func, variables[var].num_labels)
                    else:
                        this_data_occupy = getWeightedFactorDataUsage(func, variables[var].num_labels)
                        if this_data_occupy == 0:
                            continue

                    pack_ref.data_0.clear()
                    pack_ref.data_1.clear()
                    pack_ref.data_0_real_refer.clear()
                    pack_ref.data_1_real_refer.clear()

                    func.post_dmap_daddr = cur_alloc_data_addr[target]
                    pack_ref.pack_occupy_data += this_data_occupy
                    cur_alloc_data_addr[target] += this_data_occupy

                block.local_vid_mapto_global_vid.append(var)
                block.local_vid_mapto_pack.append((target, i, pack_idx))
                variables[var].local_vid = cur_alloc_vid
                assert var == variables[var].id
                assert pack_ref.local_vid == variables[var].local_vid

                cur_alloc_vid += 1
                cur_alloc_pc[target] += pack_ref.pack_occupy_cycle
                cur_phase_alloc[target] += pack_ref.pack_occupy_cycle

            for kk in range(4):
                cur_alloc_pc[kk] += 1
                block.phase_end_pc[i][kk] = cur_alloc_pc[kk] - 1


def global_dependency_set(variables: list[Variable]) -> None:
    global_vid_counter = 0
    for i in range(len(variables)):
        for func in variables[i].functions:
            for depvar in func.args:
                if variables[depvar].partition != variables[i].partition:
                    if variables[i].is_global:
                        continue
                    variables[i].is_global = True
                    variables[i].global_vid = global_vid_counter
                    global_vid_counter += 1
