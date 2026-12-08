#!/usr/bin/env python3
"""Trace-driven, optimistic timing model for AMARA I/D off-chip prefetch.

Input is the read-enable/address trace from make_trace_tb.py.  It replays each
EU's program-order accesses against finite line buffers and shared HBM2E
pseudo channels.  The original RTL is not stalled; added waits are propagated
within each EU.  Cross-EU phase-barrier effects are *not* replayed, so cycle
results are optimistic lower bounds for a counterfactual stalled design.
"""

import argparse
import csv
import heapq
import json
import math
from collections import OrderedDict, defaultdict
from pathlib import Path


LINE_BYTES = 64
I_PER_LINE = 25  # 20-bit tightly packed, 62.5 useful bytes in a 64 B burst.
D_PER_LINE = 32  # 16-bit entries.


class HBM:
    def __init__(self, channels, gbps_per_channel, efficiency, latency, outstanding):
        self.channels = channels
        self.latency = latency
        self.outstanding = outstanding
        self.service = LINE_BYTES / (gbps_per_channel * efficiency)  # ns == 1-GHz cycle
        self.free = [0.0] * channels
        self.inflight = [[] for _ in range(channels)]
        self.bytes = 0
        self.requests = 0
        self.queue_wait = 0.0
        self.busy = [0.0] * channels

    def request(self, channel, t):
        queue = self.inflight[channel]
        while queue and queue[0] <= t:
            heapq.heappop(queue)
        issue = t
        if len(queue) >= self.outstanding:
            issue = heapq.heappop(queue)
            while queue and queue[0] <= issue:
                heapq.heappop(queue)
        done = max(issue + self.latency, self.free[channel]) + self.service
        self.free[channel] = done
        heapq.heappush(queue, done)
        self.requests += 1
        self.bytes += LINE_BYTES
        self.busy[channel] += self.service
        self.queue_wait += issue - t
        return done


class Lines:
    def __init__(self, entries, entries_per_line, max_address):
        self.capacity = max(1, entries // entries_per_line)
        self.max_line = max_address // entries_per_line if max_address >= 0 else -1
        self.tags = OrderedDict()  # line -> completion time
        self.misses = 0
        self.hits = 0
        self.prefetches = 0

    def get(self, line, t, hbm, channel, prefetch=False, protect=None):
        if line > self.max_line or line < 0:
            return t
        if line in self.tags:
            ready = self.tags[line]
            if not prefetch:
                self.hits += 1
                self.tags.move_to_end(line)
            return ready
        if prefetch:
            self.prefetches += 1
        else:
            self.misses += 1
        if len(self.tags) >= self.capacity:
            victim = next(iter(self.tags))
            if victim == protect:
                for old in self.tags:
                    if old != protect:
                        victim = old
                        break
                else:
                    return t  # One-line buffer: skip speculative request.
            del self.tags[victim]
        ready = hbm.request(channel, t)
        self.tags[line] = ready
        return ready


def load_trace(path):
    streams = defaultdict(list)
    max_addr = defaultdict(lambda: -1)
    with path.open() as f:
        for row in csv.DictReader(f):
            b, u = int(row["block"]), int(row["unit"])
            c, s, a = int(row["cycle"]), int(row["sweep"]), int(row["address"])
            kind = row["kind"]
            streams[b, u].append((c, s, kind, a))
            max_addr[b, u, kind] = max(max_addr[b, u, kind], a)
    for events in streams.values():
        events.sort(key=lambda e: e[0])
    return streams, max_addr


def replay(streams, max_addr, ref_ends, chains, i_entries, d_entries, ahead,
           channels=32, gbps_per_channel=25.6, efficiency=0.7,
           latency=100, outstanding=16, d_ahead=0, cyclic_i=False,
           cyclic_d=False):
    hbm = HBM(channels, gbps_per_channel, efficiency, latency, outstanding)
    physical = []
    for chain in range(chains):
        for (b, u), events in sorted(streams.items()):
            physical.append((chain, b, u, events))
    n = len(physical)
    shift = [0.0] * n
    cache_i = []
    cache_d0 = []
    cache_d1 = []
    for _, b, u, _ in physical:
        cache_i.append(Lines(i_entries, I_PER_LINE, max_addr[b, u, "I"]))
        cache_d0.append(Lines(d_entries, D_PER_LINE, max_addr[b, u, "D"]))
        cache_d1.append(Lines(d_entries, D_PER_LINE, max_addr[b, u, "D"]))
    pending = []
    for i, (_, _, _, events) in enumerate(physical):
        if events:
            heapq.heappush(pending, (float(events[0][0]), i, 0))
    sweep_shift = [[0.0] * n for _ in ref_ends]
    sweep_bytes = [0] * len(ref_ends)
    stall_events = 0
    stall_events_by_sweep = [0] * len(ref_ends)
    stall_cycles_sum_by_sweep = [0.0] * len(ref_ends)
    i_misses_by_sweep = [0] * len(ref_ends)
    d_misses_by_sweep = [0] * len(ref_ends)
    while pending:
        t, stream, idx = heapq.heappop(pending)
        chain, b, u, events = physical[stream]
        nominal, sweep, kind, addr = events[idx]
        channel = stream % channels
        before = hbm.bytes
        if kind == "I":
            line = addr // I_PER_LINE
            misses_before = cache_i[stream].misses
            ready = cache_i[stream].get(line, t, hbm, channel)
            if sweep < len(ref_ends):
                i_misses_by_sweep[sweep] += cache_i[stream].misses - misses_before
            for p in range(1, min(ahead, cache_i[stream].capacity - 1) + 1):
                next_line = line + p
                if cyclic_i and cache_i[stream].max_line >= 0:
                    next_line %= cache_i[stream].max_line + 1
                cache_i[stream].get(next_line, t, hbm, channel, prefetch=True, protect=line)
        else:
            line = addr // D_PER_LINE
            misses_before = cache_d0[stream].misses + cache_d1[stream].misses
            r0 = cache_d0[stream].get(line, t, hbm, channel)
            r1 = cache_d1[stream].get(line, t, hbm, channel)
            ready = max(r0, r1)
            if sweep < len(ref_ends):
                d_misses_by_sweep[sweep] += cache_d0[stream].misses + cache_d1[stream].misses - misses_before
            for p in range(1, min(d_ahead, cache_d0[stream].capacity - 1) + 1):
                next_line = line + p
                if cyclic_d and cache_d0[stream].max_line >= 0:
                    next_line %= cache_d0[stream].max_line + 1
                cache_d0[stream].get(next_line, t, hbm, channel, prefetch=True, protect=line)
                cache_d1[stream].get(next_line, t, hbm, channel, prefetch=True, protect=line)
        if ready > t:
            shift[stream] += ready - t
            stall_events += 1
            if sweep < len(ref_ends):
                stall_events_by_sweep[sweep] += 1
                stall_cycles_sum_by_sweep[sweep] += ready - t
        if sweep < len(ref_ends):
            sweep_shift[sweep][stream] = shift[stream]
            sweep_bytes[sweep] += hbm.bytes - before
        if idx + 1 < len(events):
            next_t = events[idx + 1][0] + shift[stream]
            heapq.heappush(pending, (next_t, stream, idx + 1))
    # Shifts persist for EUs that have no request in a particular sweep.
    previous = [0.0] * n
    ends = []
    for s, reference in enumerate(ref_ends):
        current = [max(previous[i], sweep_shift[s][i]) for i in range(n)]
        ends.append(reference + max(current, default=0.0))
        previous = current
    durations = [ends[0]] + [ends[i] - ends[i-1] for i in range(1, len(ends))]
    ci = cache_i
    cd = cache_d0 + cache_d1
    return {
        "total_cycles": ends[-1], "cold_cycles": durations[0],
        "steady_cycles_mean": sum(durations[1:]) / max(1, len(durations)-1),
        "dram_bytes": hbm.bytes, "dram_requests": hbm.requests,
        "dram_utilization": sum(hbm.busy) / (channels * ends[-1]),
        "dram_gbps": hbm.bytes / ends[-1],
        "queue_wait_cycles": hbm.queue_wait,
        "stall_events": stall_events,
        "i_misses": sum(c.misses for c in ci),
        "d_misses": sum(c.misses for c in cd),
        "i_prefetches": sum(c.prefetches for c in ci),
        "d_prefetches": sum(c.prefetches for c in cd),
        "sweep_cycles": durations, "sweep_dram_bytes": sweep_bytes,
        "stall_events_by_sweep": stall_events_by_sweep,
        "stall_cycles_sum_by_sweep": stall_cycles_sum_by_sweep,
        "i_demand_misses_by_sweep": i_misses_by_sweep,
        "d_demand_misses_by_sweep": d_misses_by_sweep,
    }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--trace", type=Path, required=True)
    p.add_argument("--summary", type=Path, required=True)
    p.add_argument("--case", required=True)
    p.add_argument("--i-entries", type=int, default=1024)
    p.add_argument("--d-entries", type=int, default=1024)
    p.add_argument("--ahead", type=int, default=4)
    p.add_argument("--d-ahead", type=int, default=0)
    p.add_argument("--channels", type=int, default=32)
    p.add_argument("--latency", type=float, default=100)
    p.add_argument("--efficiency", type=float, default=0.7)
    p.add_argument("--outstanding", type=int, default=16)
    a = p.parse_args()
    case = json.loads(a.summary.read_text())["cases"][a.case]
    streams, max_addr = load_trace(a.trace)
    base = dict(case=a.case, image_blocks=case["blocks"], chains=case["independent_chains_in_figure"],
                i_entries=a.i_entries, d_entries=a.d_entries, ahead=a.ahead, d_ahead=a.d_ahead,
                channels=a.channels, latency=a.latency, efficiency=a.efficiency,
                outstanding=a.outstanding, baseline_total=case["total_cycles_10_sweeps"],
                baseline_cold=case["sweep_completion_cycles"][0])
    for mode, ahead in (("demand", 0), ("prefetch", a.ahead)):
        result = replay(streams, max_addr, case["sweep_completion_cycles"],
                        case["independent_chains_in_figure"], a.i_entries, a.d_entries,
                        ahead, a.channels, 25.6, a.efficiency, a.latency,
                        a.outstanding, a.d_ahead if mode == "prefetch" else 0)
        print(json.dumps({**base, "mode": mode, **result}))


if __name__ == "__main__":
    main()
