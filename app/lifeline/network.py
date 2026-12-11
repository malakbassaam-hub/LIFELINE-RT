"""Road network with Dijkstra over a caller-supplied usability predicate."""
from __future__ import annotations
import heapq


class Network:
    def __init__(self, nodes: dict, edges: dict):
        self.nodes, self.edges = nodes, edges
        self.adj: dict[str, list] = {n: [] for n in nodes}
        for eid, e in edges.items():
            self.adj[e["a"]].append((e["b"], eid, e["minutes"]))
            self.adj[e["b"]].append((e["a"], eid, e["minutes"]))

    def shortest(self, src: str, dst: str, usable) -> tuple | None:
        """-> (minutes, node_path, edge_ids) or None. usable(edge_id) -> bool."""
        if src == dst:
            return 0, [src], []
        dist, prev, heap = {src: 0}, {}, [(0, src)]
        while heap:
            d, u = heapq.heappop(heap)
            if u == dst:
                break
            if d > dist.get(u, 1e18):
                continue
            for v, eid, w in sorted(self.adj[u]):
                if not usable(eid):
                    continue
                nd = d + w
                if nd < dist.get(v, 1e18):
                    dist[v], prev[v] = nd, (u, eid)
                    heapq.heappush(heap, (nd, v))
        if dst not in dist:
            return None
        path, eids, cur = [dst], [], dst
        while cur != src:
            cur, eid = prev[cur][0], prev[cur][1]
            path.append(cur)
            eids.append(eid)
        return dist[dst], path[::-1], eids[::-1]

    def path_minutes(self, nodes: list, edge_ids: list) -> int | None:
        """Validate that nodes/edges form a connected walk; return total minutes or None."""
        if len(nodes) != len(edge_ids) + 1:
            return None
        total = 0
        for i, eid in enumerate(edge_ids):
            e = self.edges.get(eid)
            if not e or {e["a"], e["b"]} != {nodes[i], nodes[i + 1]}:
                return None
            total += e["minutes"]
        return total
