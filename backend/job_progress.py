"""Progress of ONE generation job: its stages (read from its own ComfyUI graph) and time left.

Pure logic: no network, no app imports, injectable clock. The data shape produced by
JobProgress.snapshot() is the "progress" object of a queue job. Estimates are display only:
nothing here ever stops, fails, retries or terminates anything.

An estimate is a dict: lead_s (before the first sampler step), sample_s (all sampling), post_s
(after sampling, inside ComfyUI), save_s (ComfyUI done -> file saved on this PC), join_s,
stages ({key: seconds} measured on similar jobs, may be empty) and basis ("history"|"rough").
"""

from __future__ import annotations

import re
import statistics
import time
from typing import Any, Callable, Optional

LABELS = {
    "load": "Loading the model", "loras": "Adding the LoRAs", "prompt": "Reading the prompt",
    "inputs": "Preparing the reference picture", "decode": "", "audio": "Making the sound",
    "faces": "Fixing faces", "upscale": "Making it sharper", "smooth": "Smoothing the motion",
    "encode": "Writing the file", "other": "Extra processing", "join": "Joining the clips",
    "download": "Saving to your PC",
}
PRE_KEYS = ("load", "loras", "prompt", "inputs")
POST_KEYS = ("decode", "audio", "faces", "upscale", "smooth", "encode")
_PRE_SHARE = {"load": 0.6, "loras": 0.05, "prompt": 0.3, "inputs": 0.05}
_POST_SHARE = {"decode": 0.6, "audio": 0.15, "faces": 0.3, "upscale": 0.8, "smooth": 0.4, "encode": 0.15}
_OUTPUT_CLASSES = ("SaveImage", "PreviewImage", "VHS_VideoCombine", "SaveVideo", "SaveAnimatedWEBP")
LONG_UNKNOWN_S = 20.0
_VIDEO_WRITERS = ("VHS_VideoCombine", "SaveVideo", "SaveWEBM", "SaveAnimatedWEBP")
MAX_NODES_SHOWN = 80


def _unit(cls: str, key: str) -> str:
    """What a node's progress counter counts; "" when its class does not say."""
    if key == "sample":
        return "steps"
    if cls in _VIDEO_WRITERS:
        return "frames"
    return "tiles" if "tiled" in cls.lower() else ""


def classify(class_type: str) -> str:
    """Node class -> stage key ("" = too small to show)."""
    c = str(class_type or "")
    low = c.lower()
    if c == "__work__":
        return "sample"
    if c in ("KSampler", "KSamplerAdvanced", "SamplerCustom", "SamplerCustomAdvanced", "MiniMaxH3RefineFL2VA"):
        return "sample"
    if c in _OUTPUT_CLASSES:
        return "encode"
    if "loraloader" in low:
        return "loras"
    if "loader" in low:
        return "load"
    if c.startswith("TextEncode") or c.startswith("CLIPTextEncode"):
        return "prompt"
    if "decodeaudio" in low:
        return "audio"
    if low.startswith("vaedecode"):
        return "decode"
    if "reactor" in low or "facedetailer" in low or "faceswap" in low:
        return "faces"
    if low.startswith("frameinterpolate") or "rife" in low:
        return "smooth"
    if "upscale" in low or "flashvsr" in low:
        return "upscale"
    if c in ("LoadImage", "VAEEncode", "ImageScale", "DWPreprocessor", "FluxKontextImageScale", "GetImageSize") or "ReferencePreparation" in c:
        return "inputs"
    return ""


def _links(node: dict[str, Any]) -> list[tuple[str, int]]:
    out = []
    for v in (node.get("inputs") or {}).values():
        if isinstance(v, list) and len(v) == 2 and isinstance(v[1], int):
            out.append((str(v[0]), v[1]))
    return out


def topo_order(graph: dict[str, Any]) -> list[str]:
    """Nodes that feed an output node, every node after the nodes it needs (ComfyUI's own direction)."""
    roots = [n for n, d in graph.items() if isinstance(d, dict) and d.get("class_type") in _OUTPUT_CLASSES] or list(graph)
    order: list[str] = []
    seen: set[str] = set()
    for root in roots:
        stack = [(str(root), False)]
        while stack:
            nid, expanded = stack.pop()
            if expanded:
                order.append(nid)
                continue
            if nid in seen or not isinstance(graph.get(nid), dict):
                continue
            seen.add(nid)
            stack.append((nid, True))
            stack.extend((src, False) for src, _ in reversed(_links(graph[nid])) if src not in seen)
    return order


def _int(v: Any) -> int:
    try:
        return int(float(v))
    except (TypeError, ValueError):
        return 0


def sampler_steps(graph: dict[str, Any], nid: str, default: int) -> int:
    """Steps this sampler node is expected to run."""
    node = graph.get(nid) or {}
    inputs = node.get("inputs") or {}
    if node.get("class_type") == "KSamplerAdvanced":
        total = _int(inputs.get("steps")) or default
        start = _int(inputs.get("start_at_step"))
        end = min(_int(inputs.get("end_at_step")) or total, total)
        return max(1, end - start)
    if _int(inputs.get("steps")):
        return _int(inputs.get("steps"))
    link = inputs.get("sigmas")
    if isinstance(link, list) and len(link) == 2:
        src = graph.get(str(link[0])) or {}
        si = src.get("inputs") or {}
        if src.get("class_type") == "SplitSigmas":
            total = sampler_steps(graph, str(link[0]), default)
            cut = _int(si.get("step"))
            return max(1, cut if link[1] == 0 else total - cut)
        if src.get("class_type") == "ManualSigmas":
            return max(1, len(re.findall(r"[\d.]+", str(si.get("sigmas") or ""))) - 1)
        if _int(si.get("steps")):
            return _int(si.get("steps"))
        if isinstance(si.get("sigmas"), list):
            return sampler_steps(graph, str(link[0]), default)
    return max(1, default)


def join_expected(graph: dict[str, Any]) -> bool:
    pieces = [n for n in graph.values() if isinstance(n, dict) and n.get("class_type") == "VHS_VideoCombine"
              and re.search(r"_seg\d+$", str((n.get("inputs") or {}).get("filename_prefix") or ""))]
    return len(pieces) >= 2


class _Node:
    __slots__ = ("key", "est", "lead", "steps", "done", "start", "secs",
                 "count", "total", "seq", "spoke", "cached", "timed")

    def __init__(self, key: str) -> None:
        self.key, self.est, self.lead, self.steps = key, 0.0, 0.0, 0
        self.done, self.start, self.secs = False, None, 0.0
        self.cached, self.timed = False, False
        self.reset_counter()

    def reset_counter(self) -> None:
        # The progress numbers ComfyUI itself reported for this node (None = it gave none).
        self.count: Optional[int] = None
        self.total: Optional[int] = None
        self.seq, self.spoke = 0, False


class JobProgress:
    def __init__(self, clock: Callable[[], float] = time.time) -> None:
        self.clock = clock
        self.attempt = 1
        self.rev = 0
        self.estimate: dict[str, Any] = {}
        self.video = False
        self._reset()

    def _reset(self) -> None:
        self.state = "waiting"
        self.graph: dict[str, Any] = {}
        self.nodes: dict[str, _Node] = {}
        self.order: list[str] = []
        self.keys: list[str] = []
        self.current: Optional[str] = None
        self.stage_key: Optional[str] = None
        self.started_at: Optional[float] = None
        self.comfy_done_at: Optional[float] = None
        self.finished_at: Optional[float] = None
        self.virtual_start: Optional[float] = None
        self.join_secs: Optional[float] = None
        self.pct = 0.0
        self.value = 0
        self.max = 0
        self.value_at = 0.0
        self.intervals: list[float] = []
        self.sub: tuple[int, int] = (0, 0)
        self.seq = 0
        self.frozen: Optional[dict[str, Any]] = None

    # -------------------------------------------------------------- set-up
    def set_guess(self, estimate: dict[str, Any], video: bool) -> None:
        """Before the graph is known."""
        self.estimate, self.video = dict(estimate or {}), bool(video)

    def new_attempt(self) -> None:
        self.attempt += 1
        self._reset()

    def set_graph(self, graph: dict[str, Any], estimate: dict[str, Any], default_steps: int = 0) -> None:
        if self.graph or self.state in ("done", "failed", "cancelled"):
            self.new_attempt()
        self.estimate = dict(estimate or {})
        self.graph = graph
        self.order = topo_order(graph)
        self.video = any((graph[n].get("class_type") in ("VHS_VideoCombine", "SaveVideo")) for n in self.order)
        # A node that takes the text encoder and has no class of its own (MiniMax H3's) reads the prompt.
        self.nodes = {n: _Node(classify(graph[n].get("class_type")) or ("prompt" if "clip" in (graph[n].get("inputs") or {}) else ""))
                      for n in self.order}
        default = default_steps or _int(self.estimate.get("steps")) or (8 if self.video else 12)
        for nid, node in self.nodes.items():
            if node.key == "sample":
                node.steps = sampler_steps(graph, nid, default)
            if node.key and node.key not in self.keys:
                self.keys.append(node.key)
        if join_expected(graph):
            self.keys.append("join")
        self.keys.append("download")
        self._weigh()

    def _weigh(self) -> None:
        """Share the estimate's seconds over the nodes."""
        est = self.estimate
        measured = est.get("stages") or {}
        lead = float(est.get("lead_s") or 0.0)
        by_key: dict[str, list[_Node]] = {}
        for node in self.nodes.values():
            if node.key:
                by_key.setdefault(node.key, []).append(node)
        pre = [k for k in PRE_KEYS if k in by_key]
        post = [k for k in POST_KEYS if k in by_key]
        samplers = by_key.get("sample", [])
        pre_total = sum(_PRE_SHARE[k] for k in pre)
        post_total = sum(_POST_SHARE[k] for k in post)
        # Part of the time before step 1 is spent inside the sampler node (model going onto the GPU).
        sample_lead = lead * 0.4 if pre else lead
        for k in pre:
            stage_s = measured.get(k)
            if stage_s is None:
                stage_s = (lead - (sample_lead if samplers else 0.0)) * _PRE_SHARE[k] / pre_total
            for node in by_key[k]:
                node.est = float(stage_s) / len(by_key[k])
        for k in post:
            stage_s = measured.get(k)
            if stage_s is None:
                stage_s = float(est.get("post_s") or 0.0) * _POST_SHARE[k] / post_total
            for node in by_key[k]:
                node.est = float(stage_s) / len(by_key[k])
        if samplers:
            total_steps = sum(n.steps for n in samplers) or 1
            sample_s = float(est.get("sample_s") or 0.0)
            for node in samplers:
                node.est = sample_s * node.steps / total_steps
                node.lead = 0.0
            first = samplers[0]
            first.lead = float(est.get("sample_lead_s") if est.get("sample_lead_s") is not None else sample_lead)
            first.est += first.lead

    # -------------------------------------------------------------- events
    def _run(self) -> None:
        if self.state == "waiting":
            self.state = "running"
        if self.started_at is None:
            self.started_at = self.clock()

    def _finish_node(self, nid: str) -> None:
        node = self.nodes.get(nid)
        if node is None or node.done:
            return
        if node.start is not None:
            node.secs += max(0.0, self.clock() - node.start)
            node.start = None
            node.timed = True
        node.done = True

    def _enter(self, nid: str) -> None:
        nid = str(nid)
        node = self.nodes.get(nid)
        if node is None:
            node = self.nodes[nid] = _Node("")
        if nid == self.current:
            return
        if self.current is not None:
            self._finish_node(self.current)
        # Everything this node needs has run, even if those events were lost.
        stack = [src for src, _ in _links(self.graph.get(nid) or {})]
        seen: set[str] = set()
        while stack:
            src = stack.pop()
            if src in seen:
                continue
            seen.add(src)
            self._finish_node(src)
            stack.extend(s for s, _ in _links(self.graph.get(src) or {}))
        node.done = node.cached = False
        node.reset_counter()
        node.start = self.clock()
        self.current = nid
        self.value = self.max = 0
        self.sub = (0, 0)
        if node.key:
            self.stage_key = node.key

    def _make_other(self) -> None:
        node = self.nodes.get(self.current or "")
        if node is None or node.key or not self.keys:
            return
        node.key = "other"
        if "other" not in self.keys:
            at = self.keys.index(self.stage_key) + 1 if self.stage_key in self.keys else 0
            self.keys.insert(at, "other")
        self.stage_key = "other"

    def _count(self, node: _Node, value: int, top: int) -> None:
        if top > 0:
            self.seq += 1
            node.count, node.total, node.seq = value, top, self.seq

    def on_event(self, etype: str, data: dict[str, Any]) -> None:
        if self.state in ("done", "failed", "cancelled") or not self.graph or self.comfy_done_at:
            return
        data = data or {}
        if etype == "execution_start":
            self._run()
        elif etype == "execution_cached":
            self._run()
            for nid in data.get("nodes") or []:
                node = self.nodes.get(str(nid))
                if node is not None and not node.done:
                    node.cached = True
                self._finish_node(str(nid))
        elif etype == "executing":
            self._run()
            if data.get("node") is None:
                self.comfy_done()
            else:
                self._enter(data["node"])
        elif etype == "executed":
            if data.get("node") is not None:
                self._finish_node(str(data["node"]))
        elif etype == "execution_success":
            self._run()
            self.comfy_done()
        elif etype == "progress":
            self._run()  # the job's own progress proves it is running, even if execution_start was lost
            nid = data.get("node")
            if nid is not None and str(nid) in self.nodes:
                self._enter(str(nid))
            if self.state != "running" or self.current is None:
                return
            value, top = _int(data.get("value", data.get("step"))), _int(data.get("max", data.get("max_step")))
            node = self.nodes[self.current]
            if not node.key and top > 1:
                self._make_other()
            node.spoke = True
            if node.key != "sample":
                self.sub = (value, top)
                self._count(node, value, top)
                return
            now = self.clock()
            if value > self.value and self.value >= 1:
                per = (now - self.value_at) / (value - self.value)
                self.intervals.extend([per] * (value - self.value))
            if value != self.value:
                self.value, self.value_at = value, now
            self.max = top or node.steps
            node.steps = self.max
            self._count(node, self.value, self.max)
        elif etype == "progress_state":
            # Fallback only: numbers for the running node when no "progress" message came for it.
            # Never for sampling, and it does not feed the time estimate.
            node = self.nodes.get(self.current or "")
            entries = data.get("nodes")
            entry = entries.get(self.current) if node is not None and isinstance(entries, dict) else None
            if not isinstance(entry, dict) or node.spoke or node.key == "sample" or entry.get("state") != "running":
                return
            value, top = _int(entry.get("value")), _int(entry.get("max"))
            if top > 1 and (value, top) != (node.count, node.total):  # 0 of 1 is ComfyUI's placeholder
                self._count(node, value, top)

    def comfy_done(self) -> None:
        """ComfyUI finished: what is left is joining / saving on this PC."""
        if self.comfy_done_at is not None or self.state in ("done", "failed", "cancelled"):
            return
        self._run()
        for nid in list(self.nodes):
            self._finish_node(nid)
        self.current = None
        self.comfy_done_at = self.virtual_start = self.clock()
        self.stage_key = "join" if "join" in self.keys else "download"

    def joined(self) -> None:
        if self.stage_key == "join" and self.virtual_start is not None:
            self.join_secs = max(0.0, self.clock() - self.virtual_start)
            self.virtual_start = self.clock()
            self.stage_key = "download"

    def finish(self, state: str) -> None:
        if self.state == state:
            return
        if state == "done":
            self.comfy_done()
            self.joined()
            self.pct = 100.0
        self.finished_at = self.clock()
        self.state = state
        self.frozen = None

    def recorded(self) -> dict[str, Any]:
        """Measured figures of a finished attempt, for the history."""
        stages: dict[str, float] = {}
        for node in self.nodes.values():
            if node.key and node.secs > 0:
                stages[node.key] = round(stages.get(node.key, 0.0) + node.secs, 2)
        out: dict[str, Any] = {"stages": stages}
        if self.intervals:
            out["step_s"] = round(statistics.median(self.intervals), 3)
            steps = sum(n.steps for n in self.nodes.values() if n.key == "sample")
            if stages.get("sample"):
                out["sample_lead_s"] = round(max(0.0, stages["sample"] - steps * out["step_s"]), 2)
        if self.comfy_done_at is not None:
            out["save_s"] = round(max(0.0, (self.finished_at or self.clock()) - self.comfy_done_at - (self.join_secs or 0.0)), 2)
            if self.started_at is not None:
                out["comfy_s"] = round(self.comfy_done_at - self.started_at, 2)
        if self.join_secs is not None:
            out["join_s"] = round(self.join_secs, 2)
        return out

    # -------------------------------------------------------------- time left
    def _step_s(self) -> Optional[float]:
        return float(statistics.median(self.intervals)) if self.intervals else None

    def _todo_s(self, node: _Node) -> float:
        rate = self._step_s()
        if node.key == "sample" and rate is not None:
            return node.lead + node.steps * rate
        return node.est

    def _current_s(self) -> float:
        node = self.nodes[self.current]
        now = self.clock()
        elapsed = now - (node.start or now)
        if node.key == "sample" and self.value >= 1:
            rate = self._step_s()
            if rate is None:
                rate = max(0.0, node.est - node.lead) / max(1, node.steps)
            left = max(0, (self.max or node.steps) - self.value)
            if not left:
                return 0.0
            return max(left * rate - (now - self.value_at), (left - 1) * rate + 0.1 * rate)
        value, top = self.sub
        if node.key != "sample" and top > 1 and value > 0 and value / top >= 0.05 and elapsed > 0:
            return elapsed * (top - value) / value
        expected = self._todo_s(node)
        return max(expected - elapsed, 0.1 * expected)

    def _join_est(self) -> float:
        return float(self.estimate.get("join_s") or 5.0)

    def _save_est(self) -> float:
        return float(self.estimate.get("save_s") or 3.0)

    def _left_by_key(self) -> dict[str, float]:
        left: dict[str, float] = {}
        for nid, node in self.nodes.items():
            if not node.key or node.done:
                continue
            left[node.key] = left.get(node.key, 0.0) + (self._current_s() if nid == self.current else self._todo_s(node))
        if self.current is not None and not self.nodes[self.current].key and not self.nodes[self.current].done:
            left[""] = self._current_s()
        now = self.clock()
        if "join" in self.keys and self.stage_key != "download":
            spent = now - self.virtual_start if self.stage_key == "join" and self.virtual_start else 0.0
            left["join"] = max(self._join_est() - spent, 0.1 * self._join_est())
        save = self._save_est()
        spent = now - self.virtual_start if self.stage_key == "download" and self.virtual_start else 0.0
        left["download"] = max(save - spent, 0.2 * save, 1.0)
        return left

    def guess_total(self) -> Optional[float]:
        e = self.estimate
        if not e:
            return None
        if self.graph:
            return sum(n.est for n in self.nodes.values() if n.key) + self._save_est() + (self._join_est() if "join" in self.keys else 0.0)
        return sum(float(e.get(k) or 0.0) for k in ("lead_s", "sample_s", "post_s", "save_s"))

    def _stage_list(self) -> list[dict[str, Any]]:
        out = []
        sampling_started = any(n.key == "sample" and (n.done or n.start is not None or n.secs) for n in self.nodes.values())
        for key in self.keys:
            members = [n for n in self.nodes.values() if n.key == key]
            label = LABELS.get(key, "")
            if key == "sample":
                label = "Creating the video" if self.video else "Creating the image"
            elif key == "decode":
                label = "Turning it into video frames" if self.video else "Turning it into a picture"
            secs = None
            if key == "download":
                est: Optional[float] = self._save_est()
                state = "done" if self.state == "done" else "todo"
                if self.state == "done" and self.comfy_done_at is not None:
                    secs = self.recorded().get("save_s")
            elif key == "join":
                est, secs = self._join_est(), self.join_secs
                state = "done" if secs is not None or self.state == "done" else "todo"
            else:
                est = sum(n.est for n in members)
                state = "done" if members and all(n.done for n in members) else "todo"
                if state == "done":
                    secs = sum(n.secs for n in members)
                elif any(n.done or n.secs for n in members) or (key == "load" and sampling_started):
                    state = "part"  # some of it has run, e.g. one loader of several
            if key == self.stage_key and self.state == "running":
                state = "active"
            current = self.nodes.get(self.current or "")
            if state == "active" and current is not None and current.key == key:
                counted = current  # a new pass / node must not show the previous one's numbers
            else:
                counted = max((n for n in members if n.total is not None), key=lambda n: n.seq, default=None)
            done = counted.count if counted else None
            unit = ""
            if counted is not None and done is not None:
                unit = _unit(self._cls(next(i for i, n in self.nodes.items() if n is counted)), key)
            out.append({"key": key, "label": label, "state": state,
                        "done": done, "total": counted.total if counted else None, "unit": unit,
                        "est_s": None if est is None else round(est, 1),
                        "secs": None if secs is None else round(secs, 1)})
        return out

    def _cls(self, nid: str) -> str:
        return str((self.graph.get(nid) or {}).get("class_type") or "")

    def _node_info(self, nid: str) -> dict[str, Any]:
        meta = (self.graph.get(nid) or {}).get("_meta")
        title = str(meta.get("title") or "") if isinstance(meta, dict) else ""
        return {"id": nid, "cls": self._cls(nid), "title": title, "stage": self.nodes[nid].key}

    def _node_fields(self) -> dict[str, Any]:
        """The node running now and every node of the workflow, in run order."""
        ids = self.order + [n for n in self.nodes if n not in self.order]
        ids = [n for n in ids if n in self.nodes and self._cls(n) != "__work__"]  # not a ComfyUI node
        running = self.current if self.state == "running" and self.current in ids else None
        at = ids.index(running) if running else 0
        start = max(0, min(at - MAX_NODES_SHOWN // 2, len(ids) - MAX_NODES_SHOWN))
        rows = []
        for nid in ids[start:start + MAX_NODES_SHOWN]:
            n = self.nodes[nid]
            state = "active" if nid == running else "cached" if n.cached else "done" if n.done else "todo"
            rows.append({**self._node_info(nid), "state": state,
                         "secs": round(n.secs, 1) if state == "done" and n.timed else None})
        now_node = None
        if running:
            n = self.nodes[running]
            now_node = {**self._node_info(running), "done": n.count, "total": n.total}
        return {"node": now_node, "node_i": sum(1 for n in ids if self.nodes[n].done and n != running),
                "node_n": len(ids), "nodes": rows}

    def snapshot(self) -> dict[str, Any]:
        self.rev += 1
        now = self.clock()
        if self.frozen is not None:
            return {**self.frozen, "rev": self.rev}
        node = self.nodes.get(self.current or "")
        if self.state == "running" and node is not None and not node.key and node.start and now - node.start > LONG_UNKNOWN_S:
            self._make_other()
        total = self.guess_total()
        eta, cap = total, 0.0
        sampling = None
        if self.state == "running" and self.graph:
            left = self._left_by_key()
            eta = sum(left.values())
            elapsed = now - (self.started_at or now)
            total = elapsed + eta
            if total > 0:
                self.pct = max(self.pct, min(99.0, 100.0 * elapsed / total))
                cap = min(99.0, 100.0 * (elapsed + left.get(self.stage_key or "", 0.0)) / total)
            if node is not None and node.key == "sample" and not node.done:
                sampling = node
        elif self.state == "done":
            eta = 0.0
            total = (self.finished_at or now) - self.started_at if self.started_at else total
        stages = self._stage_list()
        stage = next((i for i, s in enumerate(stages) if s["state"] == "active"), -1)
        samplers = [nid for nid in self.order if self.nodes.get(nid) and self.nodes[nid].key == "sample"]
        step_s = self._step_s()
        snap = {
            "v": 1, "attempt": self.attempt, "rev": self.rev, "state": self.state,
            "stages": stages, "stage": stage,
            "step": self.value if sampling else None,
            "steps": (self.max or sampling.steps) if sampling else None,
            "pass": samplers.index(self.current) + 1 if sampling else None,
            "passes": len(samplers) if sampling else None,
            "step_s": round(step_s, 2) if step_s is not None else None,
            "pct": round(self.pct, 1),
            "pct_cap": round(max(cap, self.pct), 1),
            "eta_s": None if eta is None else round(eta, 1),
            "total_s": None if total is None else round(total, 1),
            "basis": self.estimate.get("basis"),
            "as_of": round(now, 2),
            "started_at": self.started_at,
            **self._node_fields(),
        }
        if self.state in ("failed", "cancelled"):
            snap["eta_s"] = None
            self.frozen = snap
        return snap
