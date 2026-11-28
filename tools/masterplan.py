"""Stage 2 master plan: compile, check and draw config/masterplan.json.

Usage (project root):  python tools/masterplan.py
Outputs reports/masterplan/{compiled.json, checks.json, plan.png, section-*.png, camera-*.png, index.html}.
Exit code 1 when any check reports an error.
"""
import json, math, os, sys
from collections import defaultdict, deque

import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import font_manager
from matplotlib.patches import Polygon as MplPolygon

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "reports", "masterplan")

for name in ("Microsoft YaHei", "SimHei", "Noto Sans CJK SC"):
    try:
        font_manager.findfont(name, fallback_to_default=False)
        plt.rcParams["font.sans-serif"] = [name]
        break
    except Exception:
        pass
plt.rcParams["axes.unicode_minus"] = False

KIND_STYLE = {
    "street": dict(color="#6b5d4f", lw=2.2, ls="-"),
    "path": dict(color="#a07a4a", lw=1.6, ls="-"),
    "ramp": dict(color="#8a6a3a", lw=2.0, ls="-"),
    "stair": dict(color="#c0392b", lw=2.0, ls=(0, (2, 1.2))),
    "bridge": dict(color="#7a4a1f", lw=3.2, ls="-"),
}


def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def inside(pt, poly):
    x, z = pt
    hit = False
    j = len(poly) - 1
    for i in range(len(poly)):
        xi, zi = poly[i]
        xj, zj = poly[j]
        if (zi > z) != (zj > z) and x < (xj - xi) * (z - zi) / (zj - zi + 1e-12) + xi:
            hit = not hit
        j = i
    return hit


# ---------- 2D helpers for lots ----------
def rect(center, w, d, yaw):
    a = math.radians(yaw)
    cx, cz = center
    return [[cx + lx * math.cos(a) + lz * math.sin(a), cz - lx * math.sin(a) + lz * math.cos(a)]
            for lx, lz in ((-w / 2, -d / 2), (w / 2, -d / 2), (w / 2, d / 2), (-w / 2, d / 2))]


def sat_overlap(p, q, margin=0.0):
    """True when convex polygons p and q overlap (margin<0 demands extra clearance)."""
    for poly in (p, q):
        for i in range(len(poly)):
            ax, az = poly[i]
            bx, bz = poly[(i + 1) % len(poly)]
            nx, nz = az - bz, bx - ax
            ln = math.hypot(nx, nz) or 1
            nx, nz = nx / ln, nz / ln
            pa = [x * nx + z * nz for x, z in p]
            qa = [x * nx + z * nz for x, z in q]
            if max(pa) + margin <= min(qa) or max(qa) + margin <= min(pa):
                return False
    return True


def seg_seg_dist(a, b, c, d):
    def pt_seg(p, a, b):
        ab = (b[0] - a[0], b[1] - a[1])
        t = ((p[0] - a[0]) * ab[0] + (p[1] - a[1]) * ab[1]) / ((ab[0] ** 2 + ab[1] ** 2) or 1e-9)
        t = max(0, min(1, t))
        return math.hypot(p[0] - a[0] - ab[0] * t, p[1] - a[1] - ab[1] * t)

    def cross(o, a, b):
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])
    d1, d2, d3, d4 = cross(c, d, a), cross(c, d, b), cross(a, b, c), cross(a, b, d)
    if (d1 > 0) != (d2 > 0) and (d3 > 0) != (d4 > 0):
        return 0.0
    return min(pt_seg(a, c, d), pt_seg(b, c, d), pt_seg(c, a, b), pt_seg(d, a, b))


def poly_seg_dist(poly, a, b):
    if inside(a, poly) or inside(b, poly):
        return 0.0
    return min(seg_seg_dist(poly[i], poly[(i + 1) % len(poly)], a, b) for i in range(len(poly)))


class Plan:
    def __init__(self, data):
        self.d = data
        self.lim = data["limits"]
        self.districts = {d["id"]: d for d in data["districts"]}
        self.zones = []
        for z in data["terrain"]:
            poly = self.districts[z["district"]]["polygon"] if z["polygon"] == "district" else z["polygon"]
            self.zones.append(dict(z, poly=poly))
        self.errors, self.warnings, self.passes = [], [], []

    # ---------- terrain ----------
    def water_level(self, z):
        w = self.d["water"]
        up = w.get("upstream")
        if not up or z >= 0:
            return w["level"]
        t = min(1.0, z / up["z"])
        return w["level"] + (up["level"] - w["level"]) * t

    def ground(self, x, z):
        """-> (y, zone or None). Later zones win."""
        hit = None
        for zone in self.zones:
            if inside((x, z), zone["poly"]):
                hit = zone
        if hit is None:
            return self.water_level(z), None
        if hit["kind"] == "flat":
            return hit["y"], hit
        a, b = np.array(hit["from"]["at"], float), np.array(hit["to"]["at"], float)
        ab = b - a
        t = float(np.clip(np.dot(np.array([x, z]) - a, ab) / np.dot(ab, ab), 0, 1))
        return hit["from"]["y"] + (hit["to"]["y"] - hit["from"]["y"]) * t, hit

    def err(self, code, msg, **kw):
        self.errors.append(dict(code=code, msg=msg, **kw))

    def warn(self, code, msg, **kw):
        self.warnings.append(dict(code=code, msg=msg, **kw))

    def ok(self, code, msg, **kw):
        self.passes.append(dict(code=code, msg=msg, **kw))

    # ---------- network ----------
    def compile_nodes(self):
        tol = self.lim["node_tolerance"]
        self.nodes = {}
        for n in self.d["nodes"]:
            x, z = n["at"]
            gy, zone = self.ground(x, z)
            structure = n.get("on") == "structure"
            y = n.get("y", gy)
            if not structure:
                if zone is None:
                    self.err("node.in_water", f"{n['id']} 落在水面上", node=n["id"])
                elif not zone["walkable"]:
                    self.err("node.unwalkable", f"{n['id']} 落在不可达地面 {zone['id']}", node=n["id"])
                if "y" in n and abs(n["y"] - gy) > tol:
                    self.err("node.elevation", f"{n['id']} 标高 {n['y']} 与地形 {gy:.2f} 不符", node=n["id"])
            self.nodes[n["id"]] = dict(id=n["id"], at=[x, z], y=round(y, 3), structure=structure,
                                       zone=zone["id"] if zone else None,
                                       district=zone["district"] if zone and not structure else None,
                                       note=n.get("note"))

    def edge_points(self, e):
        pts = [self.nodes[e["from"]]["at"]] + e.get("via", []) + [self.nodes[e["to"]]["at"]]
        return [np.array(p, float) for p in pts]

    def compile_edges(self):
        g = self.lim["grade"]
        step = self.lim["sample_step"]
        seam = self.lim["seam_step"]
        self.edges = []
        for e in self.d["edges"]:
            for end in ("from", "to"):
                if e[end] not in self.nodes:
                    self.err("edge.node", f"{e['id']} 引用了不存在的节点 {e[end]}", edge=e["id"])
            if e["from"] not in self.nodes or e["to"] not in self.nodes:
                continue
            a, b = self.nodes[e["from"]], self.nodes[e["to"]]
            pts = self.edge_points(e)
            length = sum(float(np.linalg.norm(pts[i + 1] - pts[i])) for i in range(len(pts) - 1))
            rise = b["y"] - a["y"]
            grade = abs(rise) / max(length, 1e-6)
            kind = e["kind"]
            limit = g[kind]
            rec = dict(id=e["id"], **{"from": e["from"], "to": e["to"]}, kind=kind, width=e["width"],
                       length=round(length, 2), rise=round(rise, 2), grade=round(grade, 3), limit=limit,
                       provenance=e["provenance"], note=e.get("note"), via=e.get("via", []))
            if grade > limit + 1e-9:
                self.err("edge.grade", f"{e['id']}（{kind}）坡度 {grade:.0%} 超过 {limit:.0%}", edge=e["id"])
            if kind == "stair":
                rec["steps"] = max(1, math.ceil(abs(rise) / 0.17))
                rec["flight"] = self.stair_flight(e, a, b, pts)
            # walk the surface for at-grade kinds
            if kind in ("street", "path", "ramp"):
                samples = []
                for i in range(len(pts) - 1):
                    seg = pts[i + 1] - pts[i]
                    n = max(1, int(np.linalg.norm(seg) / step))
                    for k in range(n + (1 if i == len(pts) - 2 else 0)):
                        samples.append(pts[i] + seg * k / n)
                prev = None
                for p in samples:
                    y, zone = self.ground(*p)
                    if zone is None or not zone["walkable"]:
                        self.err("edge.off_land", f"{e['id']} 经过水面或不可达地面 ({p[0]:.1f}, {p[1]:.1f})", edge=e["id"])
                        break
                    if prev is not None and abs(y - prev) > seam:
                        self.err("edge.seam", f"{e['id']} 在 ({p[0]:.1f}, {p[1]:.1f}) 跨过 {abs(y - prev):.2f} 米高差（挡土墙），需改为台阶或绕行", edge=e["id"])
                        break
                    prev = y
            if kind == "bridge":
                mid = (pts[0] + pts[-1]) / 2
                _, zone = self.ground(*mid)
                if zone is not None:
                    self.warn("bridge.no_water", f"{e['id']} 中点不在水面上", edge=e["id"])
            self.edges.append(rec)

    def stair_flight(self, e, a, b, pts):
        """The climb must finish exactly at the wall it crosses: flight = lower node -> wall line at upper level."""
        lo, hi = (a, b) if a["y"] <= b["y"] else (b, a)
        P0, P1 = (pts[0], pts[-1]) if lo is a else (pts[-1], pts[0])
        hi_zone = self.ground(*hi["at"])[1] if not hi["structure"] else None
        steps = np.linspace(0, 1, 400)
        crossings = []
        prev = None
        for t in steps:
            q = P0 + (P1 - P0) * t
            zone = self.ground(*q)[1]
            zid = zone["id"] if zone else None
            if prev is not None and zid != prev[1]:
                crossings.append((t, prev[1], zid))
            prev = (t, zid)
        if hi["structure"]:
            # upper end is a structure (none at present): treat the whole run as the flight
            W = P1
        else:
            entering = [c for c in crossings if c[2] == hi_zone["id"]]
            W = P0 + (P1 - P0) * entering[-1][0] if entering else P1
        if lo["structure"]:
            # lower end over water (landing): flight runs from the shore down to the landing
            landfall = [c for c in crossings if c[1] is None and c[2] is not None]
            start = P0
            W = P0 + (P1 - P0) * landfall[0][0] if landfall else P1
            run = float(np.linalg.norm(W - start))
            flight = dict(lower=[round(float(start[0]), 2), lo["y"], round(float(start[1]), 2)],
                          upper=[round(float(W[0]), 2), hi["y"], round(float(W[1]), 2)], run=round(run, 2))
        else:
            run = float(np.linalg.norm(W - P0))
            flight = dict(lower=[round(float(P0[0]), 2), lo["y"], round(float(P0[1]), 2)],
                          upper=[round(float(W[0]), 2), hi["y"], round(float(W[1]), 2)], run=round(run, 2))
        rise = hi["y"] - lo["y"]
        flight["grade"] = round(rise / max(run, 1e-6), 3)
        walls = [c for c in crossings if c[1] is not None and c[2] is not None]
        if len(walls) > 1:
            self.err("stair.walls", "%s 跨过 %d 道挡土墙，需拆成两段" % (e["id"], len(walls)), edge=e["id"])
        if flight["grade"] > self.lim["grade"]["stair"] + 1e-9:
            self.err("stair.flight", "%s 梯段只有 %.1f 米长，爬 %.1f 米，坡度 %.0f%% 超限：挪远下端或斜放" % (e["id"], run, rise, flight["grade"] * 100), edge=e["id"])
        return flight

    def connectivity(self):
        adj = defaultdict(set)
        for e in self.edges:
            adj[e["from"]].add(e["to"])
            adj[e["to"]].add(e["from"])
        # districts reachable from spawn
        start = "A.spawn"
        seen = {start}
        q = deque([start])
        while q:
            u = q.popleft()
            for v in adj[u]:
                if v not in seen:
                    seen.add(v)
                    q.append(v)
        unreached = [n for n in self.nodes if n not in seen]
        for n in unreached:
            self.err("graph.unreachable", f"节点 {n} 从出生点走不到", node=n)
        reach_d = {self.nodes[n]["district"] for n in seen if self.nodes[n]["district"]}
        for did, d in self.districts.items():
            if d["reachable"] and did not in reach_d:
                self.err("graph.district", f"城区 {did}（{d['title']}）没有可达节点", district=did)
        # district adjacency (structure nodes are transparent)
        pairs = defaultdict(list)

        def districts_through(n, came=None, depth=0):
            node = self.nodes[n]
            if node["district"]:
                return {node["district"]}
            out = set()
            for v in adj[n]:
                if v != came and depth < 6:
                    out |= districts_through(v, n, depth + 1)
            return out

        for e in self.edges:
            da = districts_through(e["from"]) if not self.nodes[e["from"]]["district"] else {self.nodes[e["from"]]["district"]}
            db = districts_through(e["to"]) if not self.nodes[e["to"]]["district"] else {self.nodes[e["to"]]["district"]}
            for x in da:
                for y in db:
                    if x != y:
                        pairs[tuple(sorted((x, y)))].append(e["id"])
        self.adjacency = {f"{a}–{b}": sorted(set(v)) for (a, b), v in sorted(pairs.items())}
        linked = defaultdict(set)
        for a, b in pairs:
            linked[a].add(b)
            linked[b].add(a)
        for did, d in self.districts.items():
            if d["reachable"]:
                if linked[did]:
                    self.ok("graph.neighbour", f"{did}（{d['title']}）可步入相邻城区 {sorted(linked[did])}", district=did)
                else:
                    self.err("graph.neighbour", f"{did} 没有通往相邻城区的路", district=did)
        # loop: A and B stay connected after removing the stone bridge
        cut = {e["id"] for e in self.edges if e["id"].startswith("bridge.stone")}
        adj2 = defaultdict(set)
        for e in self.edges:
            if e["id"] not in cut:
                adj2[e["from"]].add(e["to"])
                adj2[e["to"]].add(e["from"])
        seen2, q = {"A.spawn"}, deque(["A.spawn"])
        while q:
            u = q.popleft()
            for v in adj2[u]:
                if v not in seen2:
                    seen2.add(v)
                    q.append(v)
        if "B.bridgehead" in seen2:
            self.ok("graph.loop", "拆掉石桥后 A、B 仍连通：存在经上游人行桥的跨区闭环")
        else:
            self.warn("graph.loop", "没有绕过石桥的第二条跨河路线，无法验证闭环")
        cyc = len(self.edges) - len(self.nodes) + 1
        self.ok("graph.cycles", f"路网独立环数 {cyc}（越多越容易绕楼回到起点）")
        self.cycles = cyc

    # ---------- landmarks ----------
    def footprint(self, lm):
        w, _, dep = lm["size"]
        a = math.radians(lm.get("yaw", 0))
        cx, cz = lm["at"]
        out = []
        for lx, lz in ((-w / 2, -dep / 2), (w / 2, -dep / 2), (w / 2, dep / 2), (-w / 2, dep / 2)):
            out.append([cx + lx * math.cos(a) + lz * math.sin(a), cz - lx * math.sin(a) + lz * math.cos(a)])
        return out

    def local_to_world(self, lm, local):
        a = math.radians(lm.get("yaw", 0))
        lx, ly, lz = local
        cx, cz = lm["at"]
        return [cx + lx * math.cos(a) + lz * math.sin(a), lm["base"] + ly, cz - lx * math.sin(a) + lz * math.cos(a)]

    def compile_landmarks(self):
        seam = self.lim["seam_step"]
        self.landmarks = []
        for lm in self.d["landmarks"]:
            lm = json.loads(json.dumps(lm))
            k = lm["kind"]
            if k in ("box", "cylinder"):
                base, zone = self.ground(*lm["at"])
                lm["base"] = lm.get("base", round(base, 3))
                lm["district"] = zone["district"] if zone else None
                if zone is None:
                    self.err("landmark.water", f"{lm['id']} 中心在水上", landmark=lm["id"])
                if k == "box":
                    lm["footprint"] = [[round(v, 2) for v in p] for p in self.footprint(lm)]
                    ys = []
                    for p in lm["footprint"]:
                        y, z = self.ground(*p)
                        if z is None:
                            self.warn("landmark.overhang", f"{lm['id']} 有一角悬在水面上 ({p[0]:.1f}, {p[1]:.1f})", landmark=lm["id"])
                        else:
                            ys.append(y)
                    if ys and max(ys) - min(ys) > seam:
                        self.warn("landmark.split_level", f"{lm['id']} 跨在两个标高上（{min(ys):.1f}…{max(ys):.1f}），需跌落层或台基", landmark=lm["id"])
                    else:
                        self.ok("landmark.level", f"{lm['id']} 落在同一标高 {lm['base']}", landmark=lm["id"])
            elif k == "line":
                bad = []
                for i in range(len(lm["path"]) - 1):
                    a, b = np.array(lm["path"][i], float), np.array(lm["path"][i + 1], float)
                    for t in np.linspace(0, 1, 20):
                        p = a + (b - a) * t
                        y, _ = self.ground(*p)
                        if "base" not in lm and abs(y - lm["y"]) > self.lim["node_tolerance"]:
                            bad.append([round(p[0], 1), round(p[1], 1), round(y, 2)])
                if bad:
                    self.err("landmark.line_level", f"{lm['id']} 沿线地形与 y={lm['y']} 不符，例如 {bad[0]}", landmark=lm["id"])
                elif "base" not in lm:
                    self.ok("landmark.line_level", f"{lm['id']} 全线落在 y={lm['y']}", landmark=lm["id"])
                lm["base"] = lm.get("base", lm["y"])
            elif k == "bridge":
                a, b = self.nodes[lm["from"]], self.nodes[lm["to"]]
                crown = self.nodes[lm["crown"]] if lm.get("crown") else None
                deck_top = crown["y"] if crown else max(a["y"], b["y"])
                mid = crown["at"] if crown else [(a["at"][0] + b["at"][0]) / 2, (a["at"][1] + b["at"][1]) / 2]
                water = self.water_level(mid[1])
                clearance = deck_top - lm["soffit_below_deck"] - water
                lm.update(abutments={lm["from"]: a["y"], lm["to"]: b["y"]}, deck_top=deck_top,
                          span=round(math.dist(a["at"], b["at"]), 2), clearance=round(clearance, 2), base=deck_top)
                if clearance < self.lim["min_bridge_clearance"]:
                    self.err("bridge.clearance", f"{lm['id']} 桥下净空 {clearance:.1f} 米，低于 {self.lim['min_bridge_clearance']}", landmark=lm["id"])
                else:
                    self.ok("bridge.clearance", f"{lm['id']} 桥下净空 {clearance:.1f} 米，跨度 {lm['span']} 米", landmark=lm["id"])
                for end in (a, b):
                    streets = [e for e in self.edges if end["id"] in (e["from"], e["to"]) and e["kind"] != "bridge"]
                    if not streets:
                        self.err("bridge.abutment", f"{lm['id']} 桥头 {end['id']} 没有接上岸上街道", landmark=lm["id"])
                    else:
                        self.ok("bridge.abutment", f"{lm['id']} 桥头 {end['id']} 标高 {end['y']} 接 {', '.join(e['id'] for e in streets)}", landmark=lm["id"])
            self.landmarks.append(lm)
        # walkable nodes must not sit inside a closed building (open halls / sheds are walk-through)
        open_halls = {"building.market", "building.market.west", "building.platform"}
        for lm in self.landmarks:
            if lm["kind"] == "box" and lm["id"] not in open_halls:
                polys = [lm["footprint"]] + [rect(pt["at"], pt["size"][0], pt["size"][2], 0) for pt in lm.get("parts", [])]
                for n in self.nodes.values():
                    if any(inside(n["at"], poly) for poly in polys):
                        self.err("node.in_building", "%s 落在 %s 体块内部，玩家走不到" % (n["id"], lm["id"]), node=n["id"])
            if lm["kind"] == "cylinder":
                for n in self.nodes.values():
                    if math.dist(n["at"], lm["at"]) < lm["radius"] + 0.4:
                        self.err("node.in_building", "%s 落在 %s 内部" % (n["id"], lm["id"]), node=n["id"])
        # streets/paths may not run through a building unless it declares a passage (walk test 2026-11-26)
        for lm in self.landmarks:
            if lm["kind"] != "box" or lm["id"] in open_halls:
                continue
            a = math.radians(lm.get("yaw", 0))
            cx, cz = lm["at"]
            pas = lm.get("passage")
            for e in self.d["edges"]:
                if e["kind"] not in ("street", "path"):
                    continue
                pts = self.edge_points(e)
                for i in range(len(pts) - 1):
                    for t in np.linspace(0, 1, 40):
                        q = pts[i] + (pts[i + 1] - pts[i]) * t
                        if not inside(q.tolist(), lm["footprint"]):
                            continue
                        lx = (q[0] - cx) * math.cos(a) - (q[1] - cz) * math.sin(a)
                        if pas and pas["x"][0] + e["width"] * 0.5 - 0.1 <= lx <= pas["x"][1] - e["width"] * 0.5 + 0.1:
                            continue
                        self.err("edge.through_building", "%s 穿过 %s 的实体部分 (%.1f, %.1f)" % (e["id"], lm["id"], q[0], q[1]), edge=e["id"])
                        break
                    else:
                        continue
                    break
        for bg in self.d["background"]:
            if "at" in bg:
                _, zone = self.ground(*bg["at"])
                if zone and zone["walkable"]:
                    self.err("background.reachable", f"背景物 {bg['id']} 落在可达地面 {zone['id']}", background=bg["id"])


    # ---------- lots (V1 blockout buildings) ----------
    def generate_lots(self):
        import random, zlib
        rules = self.d.get("lot_rules")
        self.lots = []
        self.lot_summary = {}
        if not rules:
            return
        clr = rules["clearance"]
        corridors = []  # (a, b, half_width, id)
        for e in self.d["edges"]:
            pts = self.edge_points(e)
            for i in range(len(pts) - 1):
                corridors.append((pts[i].tolist(), pts[i + 1].tolist(), e["width"] / 2 + clr["road"], e["id"]))
        for lm in self.landmarks:
            if lm["kind"] == "line":
                hw = clr["rail"] if lm["id"] == "rail.line" else 1.0
                for i in range(len(lm["path"]) - 1):
                    corridors.append((lm["path"][i], lm["path"][i + 1], hw, lm["id"]))
        blockers = []
        for space in rules.get("open_spaces", []):
            blockers.append((space["polygon"], 0.0))
        for lm in self.landmarks:
            if lm["kind"] == "box":
                blockers.append((lm["footprint"], clr["landmark"]))
            elif lm["kind"] == "cylinder":
                r = lm["radius"] + clr["landmark"] + 3
                blockers.append((rect(lm["at"], 2 * r, 2 * r, 0), 0))

        rejects = defaultdict(int)
        self.lot_rejects = rejects

        def ok(poly, zone_id):
            pts = poly + [[(poly[0][0] + poly[2][0]) / 2, (poly[0][1] + poly[2][1]) / 2]]
            pts += [[(poly[i][0] + poly[(i + 1) % 4][0]) / 2, (poly[i][1] + poly[(i + 1) % 4][1]) / 2] for i in range(4)]
            for p in pts:
                _, z = self.ground(*p)
                if z is None or z["id"] != zone_id or not z["walkable"]:
                    rejects["zone"] += 1
                    return False
            for a, b, hw, cid in corridors:
                if poly_seg_dist(poly, a, b) < hw:
                    rejects["road:" + cid.split(".")[0]] += 1
                    return False
            for fp, m in blockers:
                if len(fp) > 4:
                    if any(inside(q, fp) for q in pts) or any(inside(q, poly) for q in fp):
                        rejects["open_space"] += 1
                        return False
                    continue
                if sat_overlap(poly, fp, -m):
                    rejects["landmark"] += 1
                    return False
            for lot in self.lots:
                if sat_overlap(poly, lot["footprint"], -clr["lot"] - 0.05):
                    rejects["lot"] += 1
                    return False
            return True

        for e in self.d["edges"]:
            if e["kind"] not in ("street", "path"):
                continue
            a, b = np.array(self.nodes[e["from"]]["at"]), np.array(self.nodes[e["to"]]["at"])
            L = float(np.linalg.norm(b - a))
            if L < 4:
                continue
            u = (b - a) / L
            for side in (1, -1):
                n = np.array([-u[1], u[0]]) * side
                yaw = math.degrees(math.atan2(-n[0], -n[1]))
                rng = random.Random(zlib.crc32(("%s|%d" % (e["id"], side)).encode()))
                t = 1.0
                index = 0
                while t < L - 1.0:
                    mid = a + u * t
                    _, zone = self.ground(*(mid + n * (e["width"] / 2 + 2.0)))
                    rule = rules["districts"].get(zone["district"]) if zone is not None and zone["walkable"] else None
                    if rule is None:
                        t += 1.0
                        continue
                    w = rng.uniform(*rule["width"])
                    if t + w > L - 0.5:
                        break
                    offset = e["width"] / 2 + clr["road"] + rule["setback"]
                    placed = False
                    for row in range(rule["rows"]):
                        d = rng.uniform(*rule["depth"])
                        h = rng.uniform(*rule["height"])
                        center = a + u * (t + w / 2) + n * (offset + d / 2)
                        poly = rect(center.tolist(), w, d, yaw)
                        if ok(poly, zone["id"]):
                            y, _ = self.ground(*center)
                            self.lots.append(dict(
                                id="lot.%s.%s%02d%s" % (e["id"], "L" if side > 0 else "R", index, "" if row == 0 else "b"),
                                district=zone["district"], zone=zone["id"], rule=rule["rule"], street=e["id"], row=row,
                                at=[round(float(center[0]), 2), round(float(center[1]), 2)], base=round(y, 3),
                                yaw=round(yaw, 2), size=[round(w, 2), round(h, 2), round(d, 2)],
                                footprint=[[round(v, 2) for v in q] for q in poly], provenance="新增设计"))
                            placed = True
                        elif row == 0:
                            break
                        offset += d + rng.uniform(*rule["back_gap"])
                    index += 1
                    t += (w + rng.uniform(*rule["gap"])) if placed else 1.0
        # infill: pack the blocks behind the frontage, leaving lanes between houses
        for zone in self.zones:
            rule = rules["districts"].get(zone["district"])
            if not zone["walkable"] or not rule or not rule.get("infill_step"):
                continue
            rng = random.Random(zlib.crc32(("infill|" + zone["id"]).encode()))
            xs = [p[0] for p in zone["poly"]]
            zs = [p[1] for p in zone["poly"]]
            step = rule["infill_step"]
            count = 0
            z = min(zs) + step / 2
            while z < max(zs):
                x = min(xs) + step / 2
                while x < max(xs):
                  for attempt in range(6):
                    c = [x + rng.uniform(-0.45, 0.45) * step, z + rng.uniform(-0.45, 0.45) * step]
                    _, zz = self.ground(*c)
                    if zz is not None and zz["id"] == zone["id"]:
                        best = None
                        for a, b, hw, cid in corridors:
                            dd = seg_seg_dist(c, c, a, b)
                            if best is None or dd < best[0]:
                                best = (dd, a, b)
                        a, b = np.array(best[1]), np.array(best[2])
                        u = (b - a) / (np.linalg.norm(b - a) or 1)
                        # align with the nearest street (rows, not scatter): face along its normal toward the street
                        nrm = np.array([-u[1], u[0]])
                        if float(np.dot(a - np.array(c), nrm)) < 0:
                            nrm = -nrm
                        yaw = math.degrees(math.atan2(nrm[0], nrm[1]))
                        shrink = 1.0 - 0.07 * attempt
                        w = rng.uniform(*rule["width"]) * shrink
                        d = rng.uniform(*rule["depth"]) * shrink
                        h = rng.uniform(*rule["height"])
                        poly = rect(c, w, d, yaw)
                        if ok(poly, zone["id"]) and all(not sat_overlap(poly, lot["footprint"], -rule["lane"]) for lot in self.lots):
                            y, _ = self.ground(*c)
                            self.lots.append(dict(
                                id="lot.infill.%s.%03d" % (zone["id"], count), district=zone["district"], zone=zone["id"],
                                rule=rule["rule"], street=None, row=2, at=[round(c[0], 2), round(c[1], 2)], base=round(y, 3),
                                yaw=round(yaw, 2), size=[round(w, 2), round(h, 2), round(d, 2)],
                                footprint=[[round(v, 2) for v in q] for q in poly], provenance="新增设计"))
                            count += 1
                            break
                  x += step
                z += step
        # view corridors: cap heights where the composition needs a landmark to stay visible
        for lim in rules.get("height_limits", []):
            capped = 0
            for lot in self.lots:
                if any(inside(q, lim["polygon"]) for q in lot["footprint"] + [lot["at"]]) and lot["size"][1] > lim["max_height"]:
                    lot["size"][1] = lim["max_height"]
                    lot.setdefault("limits", []).append(lim["id"])
                    capped += 1
            self.ok("lots.height_limit", "%s：%d 栋限高到 %.1f m" % (lim["title"], capped, lim["max_height"]))
        by = defaultdict(int)
        for lot in self.lots:
            by[lot["district"]] += 1
        self.lot_summary = dict(sorted(by.items()))
        for did, d in self.districts.items():
            if d["reachable"] and by[did] == 0:
                self.warn("lots.empty", "城区 %s 没有生成任何房屋体块" % did, district=did)
        self.ok("lots.count", "生成 %d 栋简化房屋：%s" % (len(self.lots), self.lot_summary))

    # ---------- sections ----------
    def section(self, sec):
        a, b = np.array(sec["path"][0], float), np.array(sec["path"][-1], float)
        L = float(np.linalg.norm(b - a))
        u = (b - a) / L
        s = np.arange(0, L + 1e-6, 0.1)
        ys, zones = [], []
        for si in s:
            p = a + u * si
            y, z = self.ground(*p)
            ys.append(y)
            zones.append(z["id"] if z else None)
        breaks = []
        for i in range(1, len(s)):
            if zones[i] != zones[i - 1]:
                hi, lo = max(ys[i], ys[i - 1]), min(ys[i], ys[i - 1])
                kind = "岸壁" if None in (zones[i], zones[i - 1]) else ("挡土墙" if hi - lo > self.lim["seam_step"] else "接缝")
                breaks.append(dict(s=round(float(s[i]), 1), at=[round(float(v), 1) for v in a + u * s[i]],
                                   upper=zones[i] if ys[i] >= ys[i - 1] else zones[i - 1],
                                   lower=zones[i - 1] if ys[i] >= ys[i - 1] else zones[i],
                                   high=round(hi, 2), low=round(lo, 2), drop=round(hi - lo, 2), kind=kind))
        # do the two sides of every wall connect somewhere in the network?
        zone_nodes = defaultdict(set)
        for n in self.nodes.values():
            if n["zone"]:
                zone_nodes[n["zone"]].add(n["id"])
        adj = defaultdict(list)
        for e in self.edges:
            adj[e["from"]].append((e["to"], e))
            adj[e["to"]].append((e["from"], e))
        for br in breaks:
            if br["kind"] == "接缝":
                br["connected_by"] = "同坡连续"
                continue
            if br["kind"] == "岸壁":
                land = br["upper"]
                links = [e["id"] for n in zone_nodes[land] for (v, e) in adj[n]
                         if (self.nodes[v]["structure"] or self.nodes[v]["zone"] is None) and e["kind"] in ("stair", "bridge")
                         and np.linalg.norm(np.array(self.nodes[n]["at"]) - np.array(br["at"])) < 12]
                br["connected_by"] = sorted(set(links)) or "无（纯岸壁）"
                continue
            walk = {z["id"]: z["walkable"] for z in self.zones}
            if not (walk.get(br["upper"]) and walk.get(br["lower"])):
                br["connected_by"] = "背景（不可达一侧）"
                continue
            links = sorted({e["id"] for n in zone_nodes[br["upper"]] for (v, e) in adj[n]
                            if self.nodes[v]["zone"] == br["lower"]})
            if not links:  # via interior / structure chain
                links = sorted({e["id"] for n in zone_nodes[br["upper"]] for (v, e) in adj[n]
                                if e["kind"] == "stair" and self.nodes[v]["zone"] != br["upper"]})
            br["connected_by"] = links or None
            if links:
                self.ok("section.link", f"{sec['id']} {br['upper']}(+{br['high']}) ↔ {br['lower']}(+{br['low']}) 由 {', '.join(links)} 连接")
            else:
                self.err("section.link", f"{sec['id']} 在 s={br['s']} 有 {br['drop']} 米高差，上下两层没有台阶相连", section=sec["id"])
        return dict(id=sec["id"], title=sec["title"], a=a.tolist(), b=b.tolist(), s=s, y=np.array(ys), zones=zones, breaks=breaks, u=u)

    # ---------- layout impact ----------
    def layout_impact(self):
        layout = load(os.path.join(ROOT, "config", "layout.json"))
        tol = self.lim["node_tolerance"]
        districts = [dict(d) for d in layout["districts"]]
        b = next(d for d in districts if d["id"] == "B")
        for ext in layout.get("expansion", []):
            sx, sz = ext["offset"]
            m = ext["mirror"]
            t = lambda p: [p[0] * m + sx, p[1] + sz]
            districts.append(dict(id=ext["id"], plots=[dict(p, at=t(p["at"]), id=p["id"].replace("B.", ext["id"] + ".")) for p in b["plots"]],
                                  streets=[dict(s, id=s["id"].replace("B.", ext["id"] + "."), path=[t(q) for q in s["path"]]) for s in b["streets"]],
                                  interactions=[dict(b["interactions"][0], at=t(b["interactions"][0]["at"]), id=f"city.{ext['id']}.slip")]))
        impact = []

        def judge(kind, oid, district, p):
            y, zone = self.ground(*p)
            issue = []
            if zone is None:
                issue.append("总图中为水面")
            else:
                if abs(y) > tol:
                    issue.append(f"标高 0 → {y:+.2f}")
                if zone["district"] != district:
                    issue.append(f"城区 {district} → {zone['district']}")
                if not zone["walkable"]:
                    issue.append("落在不可达背景")
            if issue:
                impact.append(dict(kind=kind, id=oid, layout_district=district, at=[round(v, 1) for v in p], plan_zone=zone["id"] if zone else None, change="；".join(issue)))

        for d in districts:
            for p in d["plots"]:
                judge("plot", p["id"], d["id"], p["at"])
            for s in d["streets"]:
                for i, q in enumerate(s["path"]):
                    judge("street_point", f"{s['id']}[{i}]", d["id"], q)
            for it in d.get("interactions", []):
                judge("interaction", it["id"], d["id"], it["at"])
        by_d = defaultdict(int)
        for row in impact:
            by_d[row["layout_district"]] += 1
        self.impact = impact
        self.impact_summary = dict(by_d)
        for it in impact:
            if it["kind"] == "interaction":
                self.warn("layout.interaction", f"交互点 {it['id']} 受总图影响：{it['change']}，V1 重建时需重新验证可达与存档", object=it["id"])


# ---------- camera ----------
def cam_from_eye_target(eye, target, fov):
    d = np.array(target, float) - np.array(eye, float)
    d /= np.linalg.norm(d)
    pitch = -math.asin(d[1])
    yaw = math.atan2(d[0], -d[2])
    return [*eye, yaw, pitch, fov]


def cam_basis(p):
    x, y, z, yaw, pitch, f = p
    fw = np.array([math.sin(yaw) * math.cos(pitch), -math.sin(pitch), -math.cos(yaw) * math.cos(pitch)])
    right = np.array([math.cos(yaw), 0, math.sin(yaw)])
    return np.array([x, y, z]), fw, right, np.cross(right, fw), math.tan(math.radians(f / 2))


def project(p, pts, size):
    c, fw, r, u, t = cam_basis(p)
    W, H = size
    aspect = W / H
    d = np.atleast_2d(np.array(pts, float)) - c
    depth = d @ fw
    uu = (0.5 + (d @ r) / depth / (2 * aspect * t)) * W
    vv = (0.5 - (d @ u) / depth / (2 * t)) * H
    out = np.stack([uu, vv], -1)
    out[depth <= 0.1] = np.nan
    return out


def anchors_of(plan):
    rows = []
    for lm in plan.landmarks + plan.d["background"]:
        for a in lm.get("anchors", []):
            world = a.get("world") or plan.local_to_world(lm, a["local"])
            rows.append(dict(object=lm["id"], name=a["name"], world=[round(v, 3) for v in world], pixel=a["pixel"], fit=a["fit"]))
    return rows


def camera_check(plan):
    layout = load(os.path.join(ROOT, "config", "layout.json"))
    ov = layout["common"]["cameras"]["Overview"]
    size = plan.d["camera"]["image_size"]
    cur = cam_from_eye_target(ov["eye"], ov["target"], ov["fov"])
    anchors = anchors_of(plan)
    W = np.array([a["world"] for a in anchors])
    P = np.array([a["pixel"] for a in anchors], float)
    fitmask = np.array([a["fit"] for a in anchors])

    def errs(p):
        return np.linalg.norm(project(p, W, size) - P, axis=1)

    result = dict(current=dict(eye=ov["eye"], target=ov["target"], fov=ov["fov"]))
    e0 = errs(cur)
    result["current"]["rms_fit_px"] = round(float(np.sqrt(np.nanmean(e0[fitmask] ** 2))), 1)
    fitted = None
    try:
        from scipy.optimize import least_squares
        b = plan.d["camera"]["fit_bounds"]

        def resid(p):
            r = (project(p, W[fitmask], size) - P[fitmask]).flatten()
            return np.nan_to_num(r, nan=2000.0)

        lo = [-200, b["eye_y"][0], -50, -math.pi, -0.2, b["fov"][0]]
        hi = [100, b["eye_y"][1], 250, math.pi, 1.2, b["fov"][1]]
        x0 = np.clip(cur, lo, hi)
        best = None
        for scale in (1.0, 1.3, 1.7):
            start = x0.copy()
            start[0:3] = np.array(ov["target"]) + (np.array(ov["eye"]) - np.array(ov["target"])) * scale
            start = np.clip(start, lo, hi)
            sol = least_squares(resid, start, bounds=(lo, hi))
            if best is None or sol.cost < best.cost:
                best = sol
        fitted = best.x.tolist()
        e1 = errs(fitted)
        c, fw, *_ = cam_basis(fitted)
        dist = float(np.linalg.norm(c - np.array(ov["target"])))
        result["fitted"] = dict(eye=[round(v, 3) for v in c.tolist()], target=[round(v, 3) for v in (c + fw * dist).tolist()],
                                fov=round(fitted[5], 3), rms_fit_px=round(float(np.sqrt(np.nanmean(e1[fitmask] ** 2))), 1),
                                note="只作提议；采纳前需与 V1 总览渲染对照，再写入 layout.json。")
    except ImportError:
        e1 = None
    result["anchors"] = []
    for i, a in enumerate(anchors):
        row = dict(a, err_current_px=None if np.isnan(e0[i]) else round(float(e0[i]), 1))
        if e1 is not None:
            row["err_fitted_px"] = None if np.isnan(e1[i]) else round(float(e1[i]), 1)
        result["anchors"].append(row)
    return result, cur, fitted


# ---------- drawing ----------
def draw_plan(plan, path):
    fig, ax = plt.subplots(figsize=(14, 13), dpi=110)
    ax.set_facecolor("#9cc7d2")
    cmap = plt.get_cmap("YlOrBr")
    norm = matplotlib.colors.Normalize(vmin=-1, vmax=20)
    xs = np.arange(-110, 90, 0.8)
    zs = np.arange(-130, 80, 0.8)
    img = np.full((len(zs), len(xs), 4), np.nan)
    for i, z in enumerate(zs):
        for j, x in enumerate(xs):
            y, zone = plan.ground(x, z)
            if zone is None:
                img[i, j] = (0.61, 0.78, 0.82, 1)
            else:
                c = list(cmap(norm(y)))
                if not zone["walkable"]:
                    c = [0.55 + 0.45 * c[0] * 0.5, 0.65, 0.5, 1]
                img[i, j] = c
    ax.imshow(img, extent=(xs[0], xs[-1], zs[-1], zs[0]), origin="upper", interpolation="nearest")
    for zone in plan.zones:
        if zone["polygon"] != "district":
            ax.add_patch(MplPolygon(zone["poly"], closed=True, fill=False, ec="#7f6a55", lw=0.6, ls=":"))
    for d in plan.districts.values():
        ax.add_patch(MplPolygon(d["polygon"], closed=True, fill=False, ec="#2f2a26", lw=1.4))
        c = np.mean(np.array(d["polygon"]), axis=0)
        ax.text(c[0], c[1], f"{d['id']}\n{d['title']}", ha="center", va="center", fontsize=11, weight="bold", color="#2f2a26",
                bbox=dict(fc="white", ec="none", alpha=0.6, pad=1.5))
    for zone in plan.zones:
        c = np.mean(np.array(zone["poly"]), axis=0)
        if zone["polygon"] != "district":
            lbl = f"+{zone['y']}" if zone["kind"] == "flat" else "坡"
            ax.text(c[0] + 9, c[1], f"{zone['title']} {lbl}", fontsize=7, color="#5a4632", ha="center")
    for e in plan.edges:
        pts = np.array(plan.edge_points(next(x for x in plan.d["edges"] if x["id"] == e["id"])))
        st = KIND_STYLE[e["kind"]]
        ax.plot(pts[:, 0], pts[:, 1], color=st["color"], lw=st["lw"], ls=st["ls"], solid_capstyle="round", zorder=3)
    for n in plan.nodes.values():
        ax.plot(*n["at"], "o", ms=3, color="#222" if not n["structure"] else "#7a4a1f", zorder=4)
        if n["structure"] or n["id"].endswith((".hi", ".lo", "head", "gate", "court", "lighthouse", "landing", "spawn")):
            ax.text(n["at"][0] + 0.8, n["at"][1] - 0.8, f"{n['y']:+.1f}", fontsize=6.5, color="#222", zorder=5)
    for lot in plan.lots:
        ax.add_patch(MplPolygon(lot["footprint"], closed=True, fc="#f7f3ea", ec="#6f6458", lw=0.5, zorder=3.5))
    for lm in plan.landmarks:
        if lm["kind"] == "box":
            ax.add_patch(MplPolygon(lm["footprint"], closed=True, fc="#e9dcc3", ec="#3b2f27", lw=1.2, zorder=4))
            ax.text(lm["at"][0], lm["at"][1], lm["title"], fontsize=7.5, ha="center", va="center", zorder=5)
        elif lm["kind"] == "cylinder":
            ax.add_patch(plt.Circle(lm["at"], lm["radius"], fc="#d64b3b", ec="white", zorder=5))
            ax.text(lm["at"][0] + 2, lm["at"][1] + 2, lm["title"], fontsize=8, zorder=5)
        elif lm["kind"] == "line":
            p = np.array(lm["path"])
            ax.plot(p[:, 0], p[:, 1], color="#333" if lm["id"] == "rail.line" else "#8b5e3c", lw=3 if lm["id"] == "rail.line" else 2.2,
                    ls="--" if lm["id"] == "rail.line" else "-", zorder=4)
            ax.text(p[0][0] + 2, p[0][1] - 1.2, lm["title"], fontsize=7.5, zorder=5)
        elif lm["kind"] == "bridge":
            a, b = plan.nodes[lm["from"]]["at"], plan.nodes[lm["to"]]["at"]
            ax.text((a[0] + b[0]) / 2, (a[1] + b[1]) / 2 - 4.5, f"{lm['title']}\n净空 {lm['clearance']} m", fontsize=7.5, ha="center", zorder=5)
    for bg in plan.d["background"]:
        if "at" in bg:
            ax.plot(*bg["at"], "^", color="#556b2f", ms=8)
            ax.text(bg["at"][0] + 2, bg["at"][1], bg["title"], fontsize=7.5, color="#3a4a20")
    for sec in plan.d["sections"]:
        p = np.array(sec["path"])
        ax.plot(p[:, 0], p[:, 1], color="#1f5fbf", lw=1.6, ls="-.", zorder=6)
        ax.text(p[0][0], p[0][1], f" {sec['id']}", color="#1f5fbf", fontsize=11, weight="bold", zorder=6, va="bottom")
        ax.text(p[-1][0], p[-1][1], f" {sec['id']}'", color="#1f5fbf", fontsize=11, weight="bold", zorder=6, va="top")
    layout = load(os.path.join(ROOT, "config", "layout.json"))
    ov = layout["common"]["cameras"]["Overview"]
    ax.annotate("", xy=ov["target"][0::2], xytext=ov["eye"][0::2], arrowprops=dict(arrowstyle="->", color="#7b2d8b", lw=1.5))
    ax.text(ov["eye"][0], ov["eye"][2] - 2, "原画机位", color="#7b2d8b", fontsize=9)
    from matplotlib.lines import Line2D
    handles = [Line2D([0], [0], color=v["color"], lw=v["lw"], ls=v["ls"], label=k) for k, v in KIND_STYLE.items()]
    ax.legend(handles=handles, loc="lower right", fontsize=8, title="路网")
    sm = matplotlib.cm.ScalarMappable(norm=norm, cmap=cmap)
    fig.colorbar(sm, ax=ax, fraction=0.03, pad=0.01, label="地面标高 y（米）")
    ax.set_xlim(-110, 90)
    ax.set_ylim(80, -130)
    ax.set_aspect("equal")
    ax.set_xlabel("x（米）  ← 西 A    东 B →")
    ax.set_ylabel("z（米）  ↑ 山与上游    ↓ 原画机位")
    ax.set_title("水彩港城 · 总图 v1（标高、路网、地标、剖面线）", fontsize=14)
    ax.grid(color="white", alpha=0.25, lw=0.5)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def draw_section(plan, sec, path):
    fig, ax = plt.subplots(figsize=(15, 5.2), dpi=110)
    s, y = sec["s"], sec["y"]
    water = np.array([plan.water_level((np.array(sec["a"]) + sec["u"] * si)[1]) for si in s])
    land = np.array([z is not None for z in sec["zones"]])
    ax.fill_between(s, -6, water, color="#8fbccb", alpha=0.9, lw=0)
    ground = np.where(land, y, np.nan)
    ax.fill_between(s, -6, ground, color="#d8c3a0", lw=0, step="mid")
    ax.plot(s, ground, color="#5b4630", lw=1.6, drawstyle="steps-mid")
    ax.axhline(plan.d["water"]["level"], color="#3d7f99", lw=0.8, ls=":")
    a, u = np.array(sec["a"]), sec["u"]
    normal = np.array([-u[1], u[0]])

    def proj(p):
        d = np.array(p, float) - a
        return float(d @ u), abs(float(d @ normal))

    for lm in plan.landmarks:
        if lm["kind"] == "box":
            hits = [si for si in s if inside((a + u * si).tolist(), lm["footprint"])]
            if hits:
                h = lm["size"][1]
                ax.add_patch(plt.Rectangle((hits[0], lm["base"]), hits[-1] - hits[0], h, fc="#efe3c9", ec="#3b2f27", lw=1.2, zorder=3))
                ax.text((hits[0] + hits[-1]) / 2, lm["base"] + h + 0.4, lm["title"], ha="center", fontsize=8.5)
            for part in lm.get("parts", []):
                pass
        elif lm["kind"] == "cylinder":
            sp, off = proj(lm["at"])
            if off < lm["radius"] + 3 and 0 <= sp <= s[-1]:
                ax.add_patch(plt.Rectangle((sp - lm["radius"], lm["base"]), 2 * lm["radius"], lm["height"], fc="#f3f0ea", ec="#c0392b", lw=1.4, zorder=3))
                ax.text(sp, lm["base"] + lm["height"] + 0.4, lm["title"], ha="center", fontsize=8.5)
        elif lm["kind"] == "bridge":
            ids = [lm["from"]] + ([lm["crown"]] if lm.get("crown") else []) + [lm["to"]]
            pts = [proj(plan.nodes[i]["at"]) for i in ids]
            if all(off < 2 for _, off in pts):
                xs = [p[0] for p in pts]
                ys = [plan.nodes[i]["y"] for i in ids]
                xx = np.linspace(xs[0], xs[-1], 80)
                if len(xs) == 3:
                    # parabolic deck through three points
                    coef = np.polyfit(xs, ys, 2)
                    deck = np.polyval(coef, xx)
                else:
                    deck = np.interp(xx, xs, ys)
                soffit = deck - lm["soffit_below_deck"]
                ax.fill_between(xx, soffit, deck, color="#cfc6b8", ec="#6d5d4b", lw=1.2, zorder=4)
                ax.plot(xx, deck + 1.0, color="#6d5d4b", lw=0.8, ls="--", zorder=4)
                ax.text(np.mean(xs), max(ys) + 1.4, f"{lm['title']}  桥顶 +{lm['deck_top']}  净空 {lm['clearance']} m", ha="center", fontsize=9, zorder=5)
                mid = np.argmax(deck)
                ax.annotate("", xy=(xx[mid], plan.water_level(0)), xytext=(xx[mid], soffit[mid]),
                            arrowprops=dict(arrowstyle="<->", color="#1f5fbf"))
        elif lm["kind"] == "line" and "base" in lm and lm["base"] != lm["y"]:
            p = np.array(lm["path"], float)
            for i in range(len(p) - 1):
                # intersection of section with wall segment
                d1, d2 = p[i + 1] - p[i], u
                M = np.array([[d1[0], -d2[0]], [d1[1], -d2[1]]])
                if abs(np.linalg.det(M)) < 1e-9:
                    continue
                t, si = np.linalg.solve(M, a - p[i])
                if 0 <= t <= 1 and 0 <= si <= s[-1]:
                    ax.add_patch(plt.Rectangle((si - 0.4, lm["base"]), 0.8, lm["y"] - lm["base"] + 1.1, fc="#b9a27e", ec="#5b4630", zorder=4))
                    ax.text(si, lm["y"] + 1.6, lm["title"], ha="center", fontsize=8.5)
    # rail
    for lm in plan.landmarks:
        if lm["id"] == "rail.line":
            p = np.array(lm["path"], float)
            for i in range(len(p) - 1):
                d1 = p[i + 1] - p[i]
                M = np.array([[d1[0], -u[0]], [d1[1], -u[1]]])
                if abs(np.linalg.det(M)) < 1e-9:
                    continue
                t, si = np.linalg.solve(M, a - p[i])
                if 0 <= t <= 1 and 0 <= si <= s[-1]:
                    ax.add_patch(plt.Rectangle((si - 1.5, lm["y"] + 0.4), 3, 3.6, fc="#3f6b4f", ec="#1e3a28", zorder=4))
                    ax.text(si, lm["y"] + 4.4, "列车", ha="center", fontsize=8.5)
    # network nodes near the line
    for n in plan.nodes.values():
        sp, off = proj(n["at"])
        if off < 2.5 and -0.5 <= sp <= s[-1] + 0.5:
            ax.plot(sp, n["y"], "o", color="#c0392b" if n["structure"] else "#222", ms=4, zorder=6)
            ax.text(sp, n["y"] - 1.0, f"{n['id']}\n{n['y']:+.1f}", fontsize=6.5, ha="center", va="top", zorder=6)
    for br in sec["breaks"]:
        if br["kind"] == "接缝":
            continue
        ok = br["connected_by"] not in (None,)
        col = "#2e7d32" if ok else "#c62828"
        ax.annotate(f"{br['kind']} {br['drop']} m", xy=(br["s"], br["high"]), xytext=(br["s"], br["high"] + 2.6),
                    fontsize=7.5, color=col, ha="center", arrowprops=dict(arrowstyle="-", color=col, lw=0.8))
    ax.set_xlim(-1, s[-1] + 1)
    ax.set_ylim(-6, max(np.nanmax(ground) + 9, 10))
    ax.set_aspect("equal")
    ax.set_xlabel(f"沿剖面距离（米）  {sec['id']} ({sec['a'][0]:.0f}, {sec['a'][1]:.0f}) → {sec['id']}' ({sec['b'][0]:.0f}, {sec['b'][1]:.0f})")
    ax.set_ylabel("标高 y（米）")
    ax.set_title(f"剖面 {sec['id']}：{sec['title']}", fontsize=13)
    ax.grid(alpha=0.3, lw=0.5)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def draw_camera(plan, p, cam_result, key, path, title):
    from PIL import Image
    img = Image.open(os.path.join(ROOT, plan.d["camera"]["image"])).convert("RGB")
    size = img.size
    fig, ax = plt.subplots(figsize=(15.36, 10.24 + 0.6), dpi=100)
    ax.imshow(img, alpha=0.75)
    # district outlines at ground height
    for d in plan.districts.values():
        poly = d["polygon"] + [d["polygon"][0]]
        pts = []
        for i in range(len(poly) - 1):
            for t in np.linspace(0, 1, 12, endpoint=False):
                q = np.array(poly[i]) + (np.array(poly[i + 1]) - np.array(poly[i])) * t
                y, _ = plan.ground(*(q + (np.mean(d["polygon"], axis=0) - q) * 0.01))
                pts.append([q[0], y, q[1]])
        uv = project(p, pts, size)
        ax.plot(uv[:, 0], uv[:, 1], color="#ffd400", lw=1.4)
    for e in plan.edges:
        a, b = plan.nodes[e["from"]], plan.nodes[e["to"]]
        uv = project(p, [[a["at"][0], a["y"] + 0.05, a["at"][1]], [b["at"][0], b["y"] + 0.05, b["at"][1]]], size)
        ax.plot(uv[:, 0], uv[:, 1], color=KIND_STYLE[e["kind"]]["color"], lw=1.4, alpha=0.9)
    for lm in plan.landmarks:
        if lm["kind"] == "box":
            fp = lm["footprint"]
            h = lm["size"][1]
            for yy in (lm["base"], lm["base"] + h):
                uv = project(p, [[q[0], yy, q[1]] for q in fp + [fp[0]]], size)
                ax.plot(uv[:, 0], uv[:, 1], color="#00e5ff", lw=1.3)
            for q in fp:
                uv = project(p, [[q[0], lm["base"], q[1]], [q[0], lm["base"] + h, q[1]]], size)
                ax.plot(uv[:, 0], uv[:, 1], color="#00e5ff", lw=1.3)
            for part in lm.get("parts", []):
                w, ph, dd = part["size"]
                cx, cz = part["at"]
                corners = [[cx - w / 2, cz - dd / 2], [cx + w / 2, cz - dd / 2], [cx + w / 2, cz + dd / 2], [cx - w / 2, cz + dd / 2]]
                for yy in (lm["base"], lm["base"] + ph):
                    uv = project(p, [[q[0], yy, q[1]] for q in corners + [corners[0]]], size)
                    ax.plot(uv[:, 0], uv[:, 1], color="#00e5ff", lw=1.3)
        elif lm["kind"] == "cylinder":
            uv = project(p, [[lm["at"][0], lm["base"], lm["at"][1]], [lm["at"][0], lm["base"] + lm["height"], lm["at"][1]]], size)
            ax.plot(uv[:, 0], uv[:, 1], color="#00e5ff", lw=3)
        elif lm["kind"] == "line":
            uv = project(p, [[q[0], lm["y"], q[1]] for q in lm["path"]], size)
            ax.plot(uv[:, 0], uv[:, 1], color="#00e5ff", lw=2, ls="--")
    for a in cam_result["anchors"]:
        uv = project(p, [a["world"]], size)[0]
        ax.plot(*a["pixel"], "o", color="#ff1744" if a["fit"] else "#ff9100", ms=7, mec="white")
        if not np.isnan(uv[0]):
            ax.plot(*uv, "x", color="#00e5ff", ms=9, mew=2)
            ax.plot([a["pixel"][0], uv[0]], [a["pixel"][1], uv[1]], color="white", lw=1)
        err = a.get(f"err_{key}_px")
        ax.text(a["pixel"][0] + 8, a["pixel"][1] - 8, f"{a['name']} {err if err is not None else '–'}px", fontsize=8, color="white",
                bbox=dict(fc="black", alpha=0.55, pad=1, ec="none"))
    ax.set_xlim(0, size[0])
    ax.set_ylim(size[1], 0)
    ax.axis("off")
    ax.set_title(title, fontsize=13)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def write_html(plan, checks, path):
    rows = "".join(f"<tr><td>{e['code']}</td><td>{e['msg']}</td></tr>" for e in checks["errors"]) or "<tr><td colspan=2>无</td></tr>"
    warns = "".join(f"<tr><td>{e['code']}</td><td>{e['msg']}</td></tr>" for e in checks["warnings"]) or "<tr><td colspan=2>无</td></tr>"
    passes = "".join(f"<li>{e['msg']}</li>" for e in checks["passes"])
    impact = "".join(f"<tr><td>{r['layout_district']}</td><td>{r['kind']}</td><td>{r['id']}</td><td>{r['change']}</td></tr>" for r in checks["layout_impact"]["items"])
    cam = checks["camera"]
    camrows = "".join(f"<tr><td>{a['object']}</td><td>{a['name']}</td><td>{'是' if a['fit'] else '否'}</td><td>{a['err_current_px']}</td><td>{a.get('err_fitted_px')}</td></tr>" for a in cam["anchors"])
    conflicts = "".join(f"<tr><td>{c['subject']}</td><td>{c['current']}</td><td>{c['plan']}</td><td>{c['action']}</td></tr>" for c in plan.d["conflicts_with_current"])
    adj = "".join(f"<tr><td>{k}</td><td>{', '.join(v)}</td></tr>" for k, v in checks["district_adjacency"].items())
    html = f"""<!doctype html><meta charset="utf-8"><title>总图与剖面 · 阶段 2</title>
<style>body{{font-family:'Microsoft YaHei',sans-serif;max-width:1500px;margin:24px auto;color:#2f2a26;background:#faf7f0}}
img{{max-width:100%;border:1px solid #ccc;margin:6px 0}}table{{border-collapse:collapse;font-size:13px;margin:8px 0}}
td,th{{border:1px solid #d8d0c0;padding:4px 8px;text-align:left}}h2{{margin-top:32px}}.ok{{color:#2e7d32}}.bad{{color:#c62828}}</style>
<h1>水彩港城 · 阶段 2 总图与剖面</h1>
<p>来源：<code>config/masterplan.json</code> · 生成：<code>python tools/masterplan.py</code> 或 <code>.\\city.ps1 plan</code></p>
<p class="{'ok' if not checks['errors'] else 'bad'}"><b>检查：{len(checks['errors'])} 个错误 · {len(checks['warnings'])} 个提醒 · {len(checks['passes'])} 项通过</b></p>
<h2>1. 俯视看路网</h2><img src="plan.png">
<h2>2. 剖面看桥头和台地是否接得上</h2><img src="section-S1.png"><img src="section-S2.png">
<h2>3. 原机位看地标轮廓与遮挡</h2>
<p>现机位（layout.json Overview）拟合点 RMS {cam['current']['rms_fit_px']} px；联合拟合提议机位 RMS {cam.get('fitted', {}).get('rms_fit_px')} px。红点=原画位置，青色×=总图投影；橙点为不参与拟合的检验点。</p>
<img src="camera-fitted.png"><details><summary>现机位叠图</summary><img src="camera-current.png"></details>
<table><tr><th>对象</th><th>锚点</th><th>参与拟合</th><th>现机位误差 px</th><th>提议机位误差 px</th></tr>{camrows}</table>
<h2>城区相邻关系</h2><table><tr><th>城区对</th><th>连接路段</th></tr>{adj}</table>
<h2>错误</h2><table>{rows}</table><h2>提醒</h2><table>{warns}</table>
<h2>与现有场景的差异（人工裁决）</h2><table><tr><th>对象</th><th>现状</th><th>总图</th><th>处理</th></tr>{conflicts}</table>
<h2>受影响的现有地块与街道（自动）</h2><p>{checks['layout_impact']['summary']}</p>
<details><summary>展开 {len(checks['layout_impact']['items'])} 项</summary><table><tr><th>原城区</th><th>类型</th><th>ID</th><th>变化</th></tr>{impact}</table></details>
<h2>通过项</h2><ul>{passes}</ul>
"""
    with open(path, "w", encoding="utf-8") as f:
        f.write(html)


def main():
    os.makedirs(OUT, exist_ok=True)
    import hashlib
    src_path = os.path.join(ROOT, "config", "masterplan.json")
    with open(src_path, "rb") as f:
        source_sha256 = hashlib.sha256(f.read()).hexdigest()
    with open(os.path.abspath(__file__), "rb") as f:
        tool_sha256 = hashlib.sha256(f.read()).hexdigest()
    for stale in ("compiled.json", "checks.json"):
        if os.path.exists(os.path.join(OUT, stale)):
            os.replace(os.path.join(OUT, stale), os.path.join(OUT, stale + ".prev"))
    data = load(src_path)
    plan = Plan(data)
    plan.compile_nodes()
    plan.compile_edges()
    plan.connectivity()
    plan.compile_landmarks()
    plan.generate_lots()
    sections = [plan.section(s) for s in data["sections"]]
    plan.layout_impact()
    cam_result, cur, fitted = camera_check(plan)

    draw_plan(plan, os.path.join(OUT, "plan.png"))
    for sec in sections:
        draw_section(plan, sec, os.path.join(OUT, f"section-{sec['id']}.png"))
    draw_camera(plan, cur, cam_result, "current", os.path.join(OUT, "camera-current.png"), "现机位：总图投影到原画")
    if fitted:
        draw_camera(plan, fitted, cam_result, "fitted", os.path.join(OUT, "camera-fitted.png"), "联合拟合机位：总图投影到原画")

    checks = dict(
        masterplan=data["version"], source_sha256=source_sha256,
        errors=plan.errors, warnings=plan.warnings, passes=plan.passes,
        district_adjacency=plan.adjacency, independent_cycles=plan.cycles,
        sections=[dict(id=s["id"], title=s["title"], breaks=s["breaks"]) for s in sections],
        camera=cam_result,
        layout_impact=dict(summary="；".join(f"{k} 区 {v} 项" for k, v in sorted(plan.impact_summary.items())) or "无", items=plan.impact),
    )
    compiled = dict(
        schema_version=data["schema_version"], id=data["id"], version=data["version"], source="res://config/masterplan.json",
        source_sha256=source_sha256, tool_sha256=tool_sha256, compiled_ok=not plan.errors,
        units=data["units"], provenance_legend=data["provenance_legend"], water=data["water"],
        districts=data["districts"],
        terrain=[{k: v for k, v in z.items() if k != "poly"} | {"polygon": z["poly"]} for z in plan.zones],
        nodes=list(plan.nodes.values()), edges=plan.edges, landmarks=plan.landmarks, lots=plan.lots, background=data["background"],
        lot_rules=data.get("lot_rules"), views=data.get("views"),
        sections=checks["sections"], district_adjacency=plan.adjacency,
        camera=dict(current=cam_result["current"], fitted=cam_result.get("fitted")),
        conflicts_with_current=data["conflicts_with_current"],
        check_summary=dict(errors=len(plan.errors), warnings=len(plan.warnings), passes=len(plan.passes)),
    )
    with open(os.path.join(OUT, "compiled.json"), "w", encoding="utf-8") as f:
        json.dump(compiled, f, ensure_ascii=False, indent=1)
    with open(os.path.join(OUT, "checks.json"), "w", encoding="utf-8") as f:
        json.dump(checks, f, ensure_ascii=False, indent=1)
    write_html(plan, checks, os.path.join(OUT, "index.html"))

    sys.stdout.reconfigure(encoding="utf-8")
    print(f"masterplan {data['version']} sha256 {source_sha256[:12]}: {len(plan.errors)} errors, {len(plan.warnings)} warnings, {len(plan.passes)} passes")
    for e in plan.errors:
        print("  ERROR", e["msg"])
    for w in plan.warnings:
        print("  WARN ", w["msg"])
    print(f"  camera RMS current {cam_result['current']['rms_fit_px']} px, fitted {cam_result.get('fitted', {}).get('rms_fit_px')} px")
    print(f"  layout impact: {checks['layout_impact']['summary']}")
    print(f"  -> {os.path.relpath(os.path.join(OUT, 'index.html'), ROOT)}")
    return 1 if plan.errors else 0


if __name__ == "__main__":
    sys.exit(main())
