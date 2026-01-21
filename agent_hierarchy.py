"""
Three-body hierarchy agent system.
Agent self-creation, phase management, and memory mechanisms.
"""

import base64
import json
import os
import sys
import time
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from windows_primitives import (
    CONFIG, TIMING, FEATURES, VK_MAP,
    init_dpi, get_screen_size, capture_png,
    move_mouse, click, double_click, right_click, drag, scroll_action,
    type_text, press_key, norm_to_px
)

TACTICIAN_INTERVAL = 5
MAX_HISTORY_ITEMS = 10

def normalize_phase(phase: Optional[str]) -> str:
    p = (phase or "").strip().upper()
    if p.startswith("EXECUTION"):
        return "EXECUTION"
    if p.startswith("RECON"):
        return "RECONNAISSANCE"
    if p.startswith("VERIFY") or p.startswith("VERIFICATION"):
        return "VERIFICATION"
    return p or "EXECUTION"

STRATEGIST_PROMPT = """You are a General for Windows desktop automation.

INPUT: User mission + initial screenshot.

OUTPUT (6 sections):

1. MISSION RESTATEMENT
   [Concise operational rewrite]

2. PHASE 1: RECONNAISSANCE
   [Required observations before action]

3. INTERMEDIATE PHASE OPTIONS (4-7 options)
   [Execution paths based on recon]

4. FINAL PHASE: VERIFICATION
   [Success confirmation criteria]

5. OPERATIONAL RISKS
   [Context-specific hazards]

6. FIELD COMMANDER DIRECTIVES
   [High-level guidance for Tactician, 150 words max]

Output exactly 6 sections. No conversational filler."""

TACTICIAN_PROMPT_TEMPLATE = """You are a Field Commander managing mission:

{mission}

STRATEGIC DOCTRINE:
{doctrine}

ROLE:
- Assess phase via screenshot
- Transition phases based on visual evidence
- Spawn phase-specific Executor configs
- Monitor execution progress

TOOLS:
1. spawn_executor_prompt - Create Executor system prompt
2. update_phase_tools - Define tool subset

DECISION FRAMEWORK:
- RECONNAISSANCE: Minimal tools, no report_completion
- EXECUTION: Full relevant toolset, no report_completion
- VERIFICATION: All tools including report_completion

CRITICAL:
- Only spawn when phase actually changes
- Always output both tools together when spawning
"""

EXECUTOR_BASE_POLICY = """You are an Operative executing Windows automation.

RULES:
- ONE tool call per turn
- Do NOT repeat same tool+position more than 2 times
- If loop warning appears, change approach immediately
- Preferred app launch: press_key(windows) -> type_text -> press_key(enter)
- Justification: 50+ words (what you see, why this action, expected outcome)

COORDINATES:
- [x,y] in 0-1000 scale
- (0,0) top-left, (1000,1000) bottom-right
"""

EXECUTOR_FALLBACK_PROMPT = """Execute ONE action per turn based on phase goals.

COORDINATES: [x,y] 0-1000 scale.
JUSTIFICATION: 50+ words per action.

CRITICAL:
- Single action only
- Only interact with visible UI
- Do not repeat same click more than 2 times
"""

JUSTIFICATION_DESC = "Brief reasoning (30-50 words): what you see, why this action, expected outcome"

TACTICIAN_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "spawn_executor_prompt",
            "description": "Create/update Executor system prompt for current phase",
            "parameters": {
                "type": "object",
                "properties": {
                    "prompt": {"type": "string", "description": "Complete system prompt (200-400 words)"},
                    "phase": {"type": "string", "description": "Phase name"},
                    "rationale": {"type": "string", "description": "Why this update (50-100 words)"}
                },
                "required": ["prompt", "phase", "rationale"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "update_phase_tools",
            "description": "Define tool subset for Executor",
            "parameters": {
                "type": "object",
                "properties": {
                    "tool_names": {"type": "array", "items": {"type": "string"}},
                    "rationale": {"type": "string", "description": "Why these tools (50 words)"}
                },
                "required": ["tool_names", "rationale"]
            }
        }
    }
]

EXECUTOR_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "report_completion",
            "description": "Report task completion (verification phase only)",
            "parameters": {
                "type": "object",
                "properties": {
                    "evidence": {"type": "string", "description": "Visual proof (100 words)"}
                },
                "required": ["evidence"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "click_element",
            "description": "Click UI element",
            "parameters": {
                "type": "object",
                "properties": {
                    "justification": {"type": "string", "description": JUSTIFICATION_DESC},
                    "label": {"type": "string"},
                    "position": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2}
                },
                "required": ["justification", "label", "position"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "double_click_element",
            "description": "Double-click element",
            "parameters": {
                "type": "object",
                "properties": {
                    "justification": {"type": "string", "description": JUSTIFICATION_DESC},
                    "label": {"type": "string"},
                    "position": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2}
                },
                "required": ["justification", "label", "position"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "right_click_element",
            "description": "Right-click element",
            "parameters": {
                "type": "object",
                "properties": {
                    "justification": {"type": "string", "description": JUSTIFICATION_DESC},
                    "label": {"type": "string"},
                    "position": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2}
                },
                "required": ["justification", "label", "position"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "drag_element",
            "description": "Drag from start to end",
            "parameters": {
                "type": "object",
                "properties": {
                    "justification": {"type": "string", "description": JUSTIFICATION_DESC},
                    "label": {"type": "string"},
                    "start": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2},
                    "end": {"type": "array", "items": {"type": "number"}, "minItems": 2, "maxItems": 2}
                },
                "required": ["justification", "label", "start", "end"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "type_text",
            "description": "Type text",
            "parameters": {
                "type": "object",
                "properties": {
                    "justification": {"type": "string", "description": JUSTIFICATION_DESC},
                    "text": {"type": "string"}
                },
                "required": ["justification", "text"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "press_key",
            "description": "Press key or combo",
            "parameters": {
                "type": "object",
                "properties": {
                    "justification": {"type": "string", "description": JUSTIFICATION_DESC},
                    "key": {"type": "string", "description": "Key name or combo"}
                },
                "required": ["justification", "key"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "scroll_down",
            "description": "Scroll downward",
            "parameters": {
                "type": "object",
                "properties": {
                    "justification": {"type": "string", "description": JUSTIFICATION_DESC}
                },
                "required": ["justification"]
            }
        }
    },
    {
        "type": "function",
        "function": {
            "name": "scroll_up",
            "description": "Scroll upward",
            "parameters": {
                "type": "object",
                "properties": {
                    "justification": {"type": "string", "description": JUSTIFICATION_DESC}
                },
                "required": ["justification"]
            }
        }
    }
]

TOOL_REGISTRY = {tool["function"]["name"]: tool for tool in EXECUTOR_TOOLS}

CLICK_TOOLS_MAP = {
    "click_element": (click, "Clicked"),
    "double_click_element": (double_click, "Double-clicked"),
    "right_click_element": (right_click, "Right-clicked")
}

DEFAULT_TOOLS_BY_PHASE = {
    "RECONNAISSANCE": ["click_element", "double_click_element", "press_key", "type_text", "scroll_down", "scroll_up"],
    "EXECUTION": ["click_element", "double_click_element", "right_click_element", "drag_element", "press_key", "type_text", "scroll_down", "scroll_up"],
    "VERIFICATION": ["click_element", "double_click_element", "right_click_element", "drag_element", "press_key", "type_text", "scroll_down", "scroll_up", "report_completion"],
}

MIN_TOOLS_FOR_PHASE = {
    "RECONNAISSANCE": ["click_element", "double_click_element", "press_key", "type_text"],
    "EXECUTION": ["click_element", "double_click_element", "press_key", "type_text", "drag_element"],
    "VERIFICATION": ["click_element", "double_click_element", "press_key", "type_text", "drag_element", "report_completion"],
}

def apply_tool_floor(phase: str, tool_names: List[str]) -> List[str]:
    phase = normalize_phase(phase)
    floor = MIN_TOOLS_FOR_PHASE.get(phase, MIN_TOOLS_FOR_PHASE["EXECUTION"])
    return sorted(set(tool_names) | set(floor))

def ensure_tools_for_phase(phase: str, tool_names: Optional[List[str]]) -> List[str]:
    phase = normalize_phase(phase)
    if tool_names is None or len(tool_names) == 0:
        return DEFAULT_TOOLS_BY_PHASE.get(phase, DEFAULT_TOOLS_BY_PHASE["EXECUTION"])
    return tool_names

@dataclass
class ActionRecord:
    turn: int
    tool: str
    args: Dict[str, Any]
    justification: str
    result: str
    screenshot: str

@dataclass
class AgentState:
    task: str
    screenshot: bytes
    screen_dims: Tuple[int, int]
    turn: int = 0
    history: List[ActionRecord] = field(default_factory=list)
    
    strategist_doctrine: str = ""
    tactician_prompt: str = ""
    current_executor_prompt: Optional[str] = None
    current_phase: str = "INIT"
    current_tool_names: List[str] = field(default_factory=list)
    last_recovery_turn: int = -10000
    last_recovery_reason: str = ""
    full_archive: List[ActionRecord] = field(default_factory=list)
    
    def increment_turn(self):
        self.turn += 1
    
    def update_screenshot(self, png: bytes):
        self.screenshot = png
    
    def add_history(self, tool: str, args: Dict, justification: str, result: str, screenshot_path: str):
        record = ActionRecord(self.turn, tool, args, justification, result, screenshot_path)
        self.history.append(record)
        if FEATURES.ENABLE_FULL_ARCHIVE:
            self.full_archive.append(record)
    
    def apply_executor_updates(
        self,
        prompt: Optional[str] = None,
        phase: Optional[str] = None,
        tool_names: Optional[List[str]] = None
    ):
        if prompt is not None:
            self.current_executor_prompt = prompt
        if phase is not None:
            self.current_phase = normalize_phase(phase)
        if tool_names is not None:
            self.current_tool_names = apply_tool_floor(self.current_phase, tool_names)
    
    def get_executor_tools(self) -> List[Dict]:
        if not self.current_tool_names:
            return []
        return [TOOL_REGISTRY[name] for name in self.current_tool_names if name in TOOL_REGISTRY]

def save_screenshot(png: bytes, turn: int) -> str:
    os.makedirs(CONFIG.DUMP_DIR, exist_ok=True)
    path = os.path.join(CONFIG.DUMP_DIR, f"{CONFIG.DUMP_PREFIX}{turn:04d}.png")
    with open(path, "wb") as f:
        f.write(png)
    return path

def post_json(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = json.dumps(payload, ensure_ascii=True).encode("utf-8")
    req = urllib.request.Request(CONFIG.LMSTUDIO_ENDPOINT, data=data, headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=CONFIG.LMSTUDIO_TIMEOUT) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        print(f"API failed: {e}")
        raise

def build_history_text(state: AgentState) -> str:
    lines = [f"MISSION: {state.task}\n"]
    
    if state.strategist_doctrine:
        lines.append(f"DOCTRINE:\n{state.strategist_doctrine[:400]}...\n")
    
    lines.append(f"CURRENT PHASE: {state.current_phase}\n")
    lines.append(f"TURN: {state.turn}\n")
    
    normalized = normalize_phase(state.current_phase)
    
    if normalized == "RECONNAISSANCE" and state.turn >= 15:
        lines.append(
            "\nSTAGNATION DETECTED: RECONNAISSANCE phase >15 turns.\n"
            "ENFORCEMENT: Force transition to EXECUTION immediately.\n"
            "Launch target application, dismiss blocking dialogs, spawn execution tools.\n"
        )
    elif normalized == "EXECUTION" and state.turn >= 25:
        lines.append(
            "\nSTAGNATION DETECTED: EXECUTION phase >25 turns.\n"
            "ENFORCEMENT: Force phase transition now.\n"
            "Treat current progress as sufficient, resolve blocking UI, transition to next phase.\n"
        )
    elif normalized == "VERIFICATION" and state.turn >= 15:
        lines.append(
            "\nSTAGNATION DETECTED: VERIFICATION phase >15 turns.\n"
            "ENFORCEMENT: Finalize mission now.\n"
            "If success visible, use report_completion immediately.\n"
        )
    
    if state.history:
        lines.append("RECENT ACTIONS:")
        for h in state.history[-8:]:
            target = h.args.get('label', h.args.get('text', h.args.get('key', '')))[:30]
            outcome = h.result[:60]
            lines.append(f"  T{h.turn}: {h.tool}({target}) -> {outcome}")
    
    if FEATURES.ENABLE_ACTIVE_LOOP_PREVENTION and len(state.history) >= 2:
        recent = [h for h in state.history[-4:]]
        if len(recent) >= 2:
            last = recent[-1]
            def sig(h):
                pos = h.args.get("position")
                pos_sig = tuple(round(float(x), 1) for x in pos) if isinstance(pos, list) and len(pos) == 2 else None
                return (h.tool, pos_sig, h.args.get("label", ""))
            last_sig = sig(last)
            matches = sum(1 for h in recent if sig(h) == last_sig)
            
            if matches >= FEATURES.LOOP_DETECTION_THRESHOLD:
                lines.append(
                    f"\nLOOP DETECTED: {last.tool} on '{last.args.get('label', '')}' @ {last.args.get('position')} "
                    f"repeated {matches}x - CHANGE APPROACH IMMEDIATELY\n"
                )
    
    return "\n".join(lines)

def detect_terminal_loop(state: AgentState) -> bool:
    if not FEATURES.ENABLE_ACTIVE_LOOP_PREVENTION or len(state.history) < 4:
        return False
    
    recent = [h for h in state.history[-5:]]
    
    if len(recent) < FEATURES.LOOP_DETECTION_THRESHOLD:
        return False
    
    last = recent[-1]
    def sig(h):
        pos = h.args.get("position")
        pos_sig = tuple(round(float(x), 1) for x in pos) if isinstance(pos, list) and len(pos) == 2 else None
        return (h.tool, pos_sig, h.args.get("label", ""))
    last_sig = sig(last)
    matches = sum(1 for h in recent if sig(h) == last_sig)
    
    return matches >= FEATURES.LOOP_DETECTION_THRESHOLD

def prune_history(history: List[ActionRecord], max_items: int) -> List[ActionRecord]:
    if len(history) <= max_items:
        return history
    return history[-max_items:]

def loop_recovery_action(state: AgentState, reason: str) -> None:
    if not FEATURES.ENABLE_LOOP_RECOVERY:
        return
    
    if (state.turn - state.last_recovery_turn) <= FEATURES.LOOP_RECOVERY_COOLDOWN_TURNS:
        return
    
    sw, sh = get_screen_size()
    
    try:
        press_key("esc")
        time.sleep(0.15)
        
        cx, cy = sw // 2, sh // 2
        move_mouse(cx, cy)
        time.sleep(0.05)
        move_mouse(min(cx + 12, sw - 1), cy)
        time.sleep(0.05)
        move_mouse(cx, min(cy + 12, sh - 1))
        time.sleep(0.05)
        move_mouse(cx, cy)
        time.sleep(0.10)
        
        if FEATURES.LOOP_RECOVERY_CLICK_START:
            move_mouse(20, max(sh - 20, 0))
            time.sleep(0.05)
            click()
            time.sleep(0.15)
        
        press_key("ctrl+esc")
        time.sleep(TIMING.UI_RENDER)
        
        state.last_recovery_turn = state.turn
        state.last_recovery_reason = reason
        print(f"Loop recovery executed: {reason}")
    except Exception as e:
        print(f"Loop recovery failed: {e}")

def execute_tool_action(name: str, args: Dict[str, Any], sw: int, sh: int) -> str:
    if name in CLICK_TOOLS_MAP:
        label = args.get("label", "")
        position = args.get("position")
        if not label or not position or len(position) != 2:
            return "Error: label and position required"
        
        px, py = norm_to_px(float(position[0]), float(position[1]), sw, sh)
        move_mouse(px, py)
        time.sleep(TIMING.CURSOR_SETTLE)
        action_func, action_name = CLICK_TOOLS_MAP[name]
        action_func()
        time.sleep(TIMING.UI_RENDER)
        return f"{action_name}: {label}"
    
    elif name == "drag_element":
        label = args.get("label", "")
        start = args.get("start")
        end = args.get("end")
        if not label or not start or not end or len(start) != 2 or len(end) != 2:
            return "Error: label, start, end required"
        
        sx, sy = norm_to_px(float(start[0]), float(start[1]), sw, sh)
        ex, ey = norm_to_px(float(end[0]), float(end[1]), sw, sh)
        drag(sx, sy, ex, ey)
        time.sleep(TIMING.UI_RENDER)
        return f"Dragged {label}"
    
    elif name == "type_text":
        text = str(args.get("text", ""))
        if not text:
            return "Error: text required"
        type_text(text)
        time.sleep(TIMING.UI_RENDER)
        return f"Typed: {text[:50]}"
    
    elif name == "press_key":
        key = str(args.get("key", "")).strip().lower()
        if not key:
            return "Error: key required"
        
        parts = [p.strip() for p in key.split("+")]
        for part in parts:
            if part not in VK_MAP:
                return f"Error: Unknown key '{part}'"
        
        press_key(key)
        time.sleep(TIMING.UI_RENDER)
        return f"Pressed: {key}"
    
    elif name == "scroll_down":
        move_mouse(sw // 2, sh // 2)
        time.sleep(TIMING.CURSOR_SETTLE)
        scroll_action(-1)
        time.sleep(TIMING.UI_RENDER)
        return "Scrolled down"
    
    elif name == "scroll_up":
        move_mouse(sw // 2, sh // 2)
        time.sleep(TIMING.CURSOR_SETTLE)
        scroll_action(1)
        time.sleep(TIMING.UI_RENDER)
        return "Scrolled up"
    
    else:
        return f"Error: unknown tool '{name}'"

def invoke_strategist(task: str, screenshot: bytes) -> str:
    b64 = base64.b64encode(screenshot).decode("ascii")
    
    try:
        resp = post_json({
            "model": CONFIG.LMSTUDIO_MODEL,
            "messages": [
                {"role": "system", "content": STRATEGIST_PROMPT},
                {"role": "user", "content": [
                    {"type": "text", "text": f"Mission: {task}"},
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}}
                ]}
            ],
            "temperature": 0.3,
            "max_tokens": 1200
        })
        
        return resp["choices"][0]["message"].get("content", "").strip()
    except Exception as e:
        return f"Strategist invocation failed: {e}"

def invoke_tactician(state: AgentState) -> Tuple[Optional[str], Optional[str], Optional[List[str]]]:
    b64 = base64.b64encode(state.screenshot).decode("ascii")
    history_text = build_history_text(state)
    
    prompt = f"""{history_text}

CURRENT SCREENSHOT: [below]

ASSESSMENT REQUIRED:
1. Phase status (complete/in-progress/blocked)
2. If phase transition: use spawn_executor_prompt + update_phase_tools
3. If continuing: brief text status

REMEMBER: Include report_completion in tools ONLY during verification phase."""
    
    try:
        resp = post_json({
            "model": CONFIG.LMSTUDIO_MODEL,
            "messages": [
                {"role": "system", "content": state.tactician_prompt},
                {"role": "user", "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}}
                ]}
            ],
            "tools": TACTICIAN_TOOLS,
            "tool_choice": "auto",
            "temperature": 0.4,
            "max_tokens": 800
        })
        
        msg = resp["choices"][0]["message"]
        tool_calls = msg.get("tool_calls")
        
        if not tool_calls:
            print(f"Tactician status: {msg.get('content', 'No updates')[:150]}")
            return (None, None, None)
        
        executor_prompt = None
        phase_name = None
        tool_names = None
        saw_spawn = False
        saw_tools = False
        
        for tc in tool_calls:
            tool_name = tc["function"]["name"]
            try:
                tool_args = json.loads(tc["function"]["arguments"])
            except json.JSONDecodeError:
                continue
            
            if tool_name == "spawn_executor_prompt":
                executor_prompt = tool_args.get("prompt")
                phase_name = tool_args.get("phase", "UNKNOWN")
                saw_spawn = True
                rationale = tool_args.get("rationale", "")
                print(f"\nExecutor prompt spawned for phase: {phase_name}")
                print(f"  Rationale: {rationale[:100]}...")
            
            elif tool_name == "update_phase_tools":
                tool_names = tool_args.get("tool_names", [])
                saw_tools = True
                rationale = tool_args.get("rationale", "")
                print(f"Tools updated: {tool_names}")
                print(f"  Rationale: {rationale[:100]}...")
        
        if saw_spawn and not saw_tools:
            healed_phase = normalize_phase(phase_name or state.current_phase)
            tool_names = ensure_tools_for_phase(healed_phase, None)
            print(f"Auto-healing: Tactician spawned prompt but omitted tools; filling for {healed_phase}: {tool_names}")
        
        return (executor_prompt, phase_name, tool_names)
    
    except Exception as e:
        print(f"Tactician call failed: {e}")
        return (None, None, None)

def invoke_executor(state: AgentState) -> Optional[Dict]:
    if not state.current_executor_prompt:
        print("No executor prompt available - waiting for tactician")
        return None
    
    executor_tools = state.get_executor_tools()
    if not executor_tools:
        print("No tools available - using fallback")
        executor_tools = EXECUTOR_TOOLS
    
    b64 = base64.b64encode(state.screenshot).decode("ascii")
    history_text = build_history_text(state)
    
    prompt = f"""{history_text}

CURRENT SCREENSHOT: [below]

EXECUTE: ONE action based on phase goals.
Output single tool call with detailed justification (50+ words)."""
    
    is_looping = detect_terminal_loop(state)
    temperature = CONFIG.LMSTUDIO_TEMPERATURE * 1.5 if is_looping else CONFIG.LMSTUDIO_TEMPERATURE
    
    try:
        resp = post_json({
            "model": CONFIG.LMSTUDIO_MODEL,
            "messages": [
                {"role": "system", "content": EXECUTOR_BASE_POLICY + "\n\n" + state.current_executor_prompt},
                {"role": "user", "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}}
                ]}
            ],
            "tools": executor_tools,
            "tool_choice": "auto",
            "temperature": temperature,
            "max_tokens": CONFIG.LMSTUDIO_MAX_TOKENS
        })
        
        msg = resp["choices"][0]["message"]
        tool_calls = msg.get("tool_calls")
        
        if not tool_calls:
            print(f"Executor returned no tool calls: {msg.get('content', '')[:100]}")
            return None
        
        return tool_calls[0]
    
    except Exception as e:
        print(f"Executor call failed: {e}")
        return None

def run_agent(state: AgentState) -> str:
    for iteration in range(CONFIG.MAX_STEPS):
        state.increment_turn()
        
        loop_prev = detect_terminal_loop(state)
        if loop_prev:
            loop_recovery_action(state, reason="terminal_loop_detected")
        
        cap_w, cap_h = (CONFIG.LOOP_IMAGE_W, CONFIG.LOOP_IMAGE_H) if loop_prev else (CONFIG.AGENT_IMAGE_W, CONFIG.AGENT_IMAGE_H)
        png, sw, sh = capture_png(cap_w, cap_h)
        screenshot_path = save_screenshot(png, state.turn)
        state.update_screenshot(png)
        
        print(f"\n{'='*70}")
        print(f"TURN {state.turn} | Phase: {state.current_phase}")
        print(f"{'='*70}")
        
        if loop_prev and state.last_recovery_turn == state.turn:
            state.add_history(
                tool="system_loop_recovery",
                args={"reason": state.last_recovery_reason, "capture": f"{cap_w}x{cap_h}"},
                justification="Automated recovery: ESC + mouse jiggle + Start/Win to break loop",
                result="Recovery executed",
                screenshot_path=screenshot_path
            )
            state.history = prune_history(state.history, MAX_HISTORY_ITEMS)
        
        if state.turn == 1 or state.turn % TACTICIAN_INTERVAL == 0 or loop_prev:
            print(f"\n[TACTICIAN] Field Commander oversight...")
            
            executor_prompt, phase_name, tool_names = invoke_tactician(state)
            
            if executor_prompt is not None:
                state.apply_executor_updates(prompt=executor_prompt)
            if phase_name is not None:
                state.apply_executor_updates(phase=phase_name)
            if tool_names is not None:
                state.apply_executor_updates(tool_names=tool_names)
            
            if state.current_executor_prompt and not state.current_tool_names:
                state.apply_executor_updates(
                    tool_names=ensure_tools_for_phase(state.current_phase, None)
                )
            
            if state.turn == 1 and not state.current_executor_prompt:
                print("Tactician produced no executor prompt - using fallback config")
                state.apply_executor_updates(
                    prompt=EXECUTOR_FALLBACK_PROMPT,
                    phase="RECONNAISSANCE",
                    tool_names=ensure_tools_for_phase("RECONNAISSANCE", None),
                )
            
            time.sleep(TIMING.TURN_DELAY)
        
        if state.current_executor_prompt:
            print(f"\n[EXECUTOR] Operative action...")
            
            tool_call = invoke_executor(state)
            
            if not tool_call:
                print("No action taken this turn")
                time.sleep(TIMING.TURN_DELAY)
                continue
            
            tool_name = tool_call["function"]["name"]
            
            try:
                tool_args = json.loads(tool_call["function"]["arguments"])
            except json.JSONDecodeError as e:
                print(f"Argument parse error: {e}")
                time.sleep(TIMING.TURN_DELAY)
                continue
            
            justification = tool_args.get("justification", "")
            
            if tool_name == "report_completion":
                evidence = tool_args.get("evidence", "")
                if len(evidence.strip()) < 100:
                    print(f"Insufficient completion evidence")
                    time.sleep(TIMING.TURN_DELAY)
                    continue
                
                print(f"\n{'='*70}")
                print("MISSION COMPLETE")
                print(f"{'='*70}")
                print(f"Evidence: {evidence}")
                print(f"{'='*70}\n")
                return f"Completed in {state.turn} turns"
            
            print(f"\nAction: {tool_name}")
            print(f"Target: {tool_args.get('label', tool_args.get('text', tool_args.get('key', ''))[:30])}")
            
            result = execute_tool_action(tool_name, tool_args, sw, sh)
            
            if result.startswith("Error:"):
                print(f"ERROR: {result}")
            else:
                print(f"SUCCESS: {result}")
            
            state.add_history(
                tool=tool_name,
                args=tool_args,
                justification=justification,
                result=result,
                screenshot_path=screenshot_path
            )
            
            state.history = prune_history(state.history, MAX_HISTORY_ITEMS)
        else:
            print("Waiting for tactician initialization...")
        
        time.sleep(TIMING.TURN_DELAY)
    
    return f"Max iterations reached ({CONFIG.MAX_STEPS} turns)"

def main() -> None:
    init_dpi()
    
    print("\n" + "="*70)
    print("THREE-BODY MILITARY HIERARCHY AGENT")
    print("="*70)
    print(f"\nConfiguration:")
    print(f"  Max Steps: {CONFIG.MAX_STEPS}")
    print(f"  Tactician Interval: {TACTICIAN_INTERVAL} turns")
    print("="*70 + "\n")
    
    task = input("Mission: ").strip()
    if not task:
        sys.exit("Error: Mission required")
    
    time.sleep(TIMING.STARTUP_DELAY)
    
    png, sw, sh = capture_png(CONFIG.AGENT_IMAGE_W, CONFIG.AGENT_IMAGE_H)
    screenshot_path = save_screenshot(png, 0)
    print(f"Initial recon: {screenshot_path}\n")
    
    print("="*70)
    print("PHASE 0: STRATEGIC COMMAND")
    print("="*70 + "\n")
    
    strategist_output = invoke_strategist(task, png)
    print(f"Strategic Doctrine:\n{strategist_output}\n")
    
    tactician_prompt = TACTICIAN_PROMPT_TEMPLATE.format(
        mission=task,
        doctrine=strategist_output
    )
    
    print("="*70)
    print("PHASE 1: FIELD OPERATIONS")
    print("="*70 + "\n")
    
    state = AgentState(task, png, (sw, sh))
    state.strategist_doctrine = strategist_output
    state.tactician_prompt = tactician_prompt
    
    try:
        result = run_agent(state)
        
        print("\n" + "="*70)
        print("MISSION DEBRIEF")
        print("="*70)
        print(f"\nStatus: {result}")
        print(f"Total Turns: {state.turn}")
        print(f"Final Phase: {state.current_phase}")
        
        if FEATURES.ENABLE_FULL_ARCHIVE:
            print(f"Full Archive: {len(state.full_archive)} actions")
        
        print("="*70 + "\n")
        
    except KeyboardInterrupt:
        print("\n\nMission Aborted")
        print(f"Progress: {state.turn} turns in phase {state.current_phase}")
        
        if FEATURES.ENABLE_FULL_ARCHIVE:
            checkpoint = os.path.join(CONFIG.DUMP_DIR, f"checkpoint_T{state.turn}.json")
            with open(checkpoint, "w") as f:
                json.dump({
                    "task": state.task,
                    "turn": state.turn,
                    "phase": state.current_phase,
                    "strategist_doctrine": state.strategist_doctrine,
                    "tactician_prompt": state.tactician_prompt,
                    "current_executor_prompt": state.current_executor_prompt,
                    "full_archive": [{"turn": a.turn, "tool": a.tool, "args": a.args, "result": a.result} for a in state.full_archive]
                }, f, indent=2)
            print(f"Checkpoint saved: {checkpoint}")
        
        sys.exit(1)
    except Exception as e:
        print(f"\nFatal Error: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        raise

if __name__ == "__main__":
    main()
