# Three-Body Military Hierarchy Agent

Autonomous Windows desktop automation system using three-tier AI hierarchy.

## Architecture

### Three-Body Hierarchy

**STRATEGIST (General)**
- Invoked once at mission start
- Produces strategic doctrine (6-section plan)
- Defines phases, execution options, risks

**TACTICIAN (Field Commander)**
- Invoked every N turns or on loop detection
- Manages phase transitions
- Spawns executor configurations via tools

**EXECUTOR (Operative)**
- Invoked every turn
- Executes single atomic action
- Tools: click, type, drag, scroll, etc.

### Phase System

**RECONNAISSANCE**
- Initial state observation
- Minimal toolset (navigation only)
- No report_completion

**EXECUTION**
- Primary task operations
- Full toolset (excluding report_completion)
- Forced transition after 25 turns

**VERIFICATION**
- Success confirmation
- Includes report_completion tool
- Forced completion after 15 turns

## Agent Self-Creation Mechanism

**Location:** `invoke_tactician()` in `agent_hierarchy.py`

**Process:**
1. Tactician analyzes screenshot + history
2. Outputs `spawn_executor_prompt` tool call with new system prompt
3. Outputs `update_phase_tools` tool call with tool subset
4. System applies via `AgentState.apply_executor_updates()`
5. Next executor invocation uses new configuration

**Atomicity:** Both tool calls must occur together. Auto-heal fills missing tools from phase defaults.

**Tool Floor:** `MIN_TOOLS_FOR_PHASE` enforces minimum toolset per phase to prevent recovery path starvation.

## Phase Creation Mechanism

**Location:** `normalize_phase()`, `DEFAULT_TOOLS_BY_PHASE`, `MIN_TOOLS_FOR_PHASE` in `agent_hierarchy.py`

**Phase Transition Triggers:**
- Visual evidence analysis by Tactician
- Turn-based intervals (every 5 turns)
- Loop detection events
- Stagnation directives (>15/25 turns per phase)

**Normalization:** Sub-phases like `EXECUTION_NOTEPAD` normalize to `EXECUTION` for tool lookup.

**Tool Allocation:**
- `DEFAULT_TOOLS_BY_PHASE`: Baseline toolsets
- `MIN_TOOLS_FOR_PHASE`: Required tools (recovery paths)
- `apply_tool_floor()`: Merges requested + minimum tools

## Memory Mechanism

**Location:** `AgentState` dataclass, `build_history_text()`, `prune_history()` in `agent_hierarchy.py`

**Storage:**
- `history`: List of last 10 `ActionRecord` objects
- `full_archive`: Complete action log (optional)

**Operations:**
- `add_history()`: Append action record
- `prune_history()`: Keep last N items (default 10)
- `build_history_text()`: Serialize to compact text context

**Loop Detection:**
- Function: `detect_terminal_loop()`
- Signature: `(tool_name, position_rounded_1decimal, label)`
- Threshold: 3 identical actions in last 5 turns
- Action: Injects warning, triggers recovery

**Context Injection:**
- Mission description
- Doctrine excerpt (400 chars)
- Current phase
- Turn counter
- Last 8 actions (compact format)
- Loop warnings
- Stagnation directives (injected at turn thresholds)

## File Structure

**windows_primitives.py**
- Windows API structures and prototypes
- Hardware control functions (mouse, keyboard)
- Screenshot capture with PNG encoding
- Configuration constants (timing, image sizes)
- Coordinate normalization

**agent_hierarchy.py**
- Persona prompt templates
- Tool definitions (Tactician + Executor)
- AgentState dataclass
- Phase management logic
- Memory operations
- Persona invocation functions
- Main execution loop

## Configuration

**Key Parameters:**
- `TACTICIAN_INTERVAL = 5`: Oversight frequency
- `MAX_HISTORY_ITEMS = 10`: Context window size
- `LOOP_DETECTION_THRESHOLD = 3`: Repetition limit
- `MAX_STEPS = 300`: Hard iteration limit
- `AGENT_IMAGE_W/H = 1536x864`: Normal capture resolution
- `LOOP_IMAGE_W/H = 512x288`: Recovery capture resolution

**Timing:**
- `TURN_DELAY = 3.5s`: Inter-turn pause
- `UI_RENDER = 2.5s`: Post-action settle time
- `STARTUP_DELAY = 5.0s`: Initial delay before capture

## Execution Flow

1. Capture initial screenshot
2. Invoke Strategist → doctrine
3. Build Tactician prompt from doctrine
4. Initialize AgentState
5. Enter turn loop:
   - Detect loop → recovery action
   - Capture screenshot (low-res if loop detected)
   - Turn 1 or N%5==0 or loop → invoke Tactician
   - Tactician may spawn new executor prompt + tools
   - Invoke Executor → single action
   - Execute hardware interaction
   - Update history, prune to 10 items
6. Complete via `report_completion` or `MAX_STEPS`

## Dependencies

- Python 3.12+
- Windows 11 (user32.dll, gdi32.dll)
- LM Studio with OpenAI-compatible endpoint
- Qwen3-VL-4B model (or compatible)

## Usage

```bash
python agent_hierarchy.py
```

Enter mission description when prompted. System initializes after 5 second delay.

## Key Improvements Over Original

- Modern Python dataclasses for state management
- Separated low-level primitives from logic
- Removed all emojis and non-ASCII characters
- Simplified comments while preserving functionality
- Type hints throughout
- Clearer phase normalization logic
- Explicit tool floor enforcement
- Improved auto-heal for missing tool configurations


## VERIFICATION CHECKLIST

1. **Agent Self-Creation:** `invoke_tactician()` parses `spawn_executor_prompt` tool calls, applies via `apply_executor_updates()`
2. **Phase Creation:** `normalize_phase()` canonicalizes names, `DEFAULT_TOOLS_BY_PHASE` provides defaults, `apply_tool_floor()` enforces minimums
3. **Memory Mechanism:** `AgentState.history` stores last 10 `ActionRecord` objects, `prune_history()` truncates, `build_history_text()` serializes with stagnation directives
4. **File Separation:** `windows_primitives.py` contains all Win32 API and hardware control, `agent_hierarchy.py` contains dynamic logic
5. **Functionality Preserved:** All original mechanisms intact, no loss of features
6. **Code Quality:** Dataclasses, type hints, simplified logic, no emojis/special characters
