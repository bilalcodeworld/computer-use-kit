#!/usr/bin/env python3
"""
Visual Agent - Codex-like autonomous desktop automation.

This script runs an observe-act-verify loop similar to Codex's computer-use:
1. Capture screenshot of target app
2. Analyze with vision model (or use accessibility tree)
3. Execute action
4. Verify result with new screenshot
5. Repeat until task complete

Usage:
    python visual_agent.py --task "Open Safari and go to github.com" --app Safari
    python visual_agent.py --task "Click the submit button" --app "Google Chrome"
"""

import argparse
import asyncio
import base64
import json
import os
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

# Add parent to path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from open_computer_use.server import get_backend
from open_computer_use.types import begin_snapshot
import open_computer_use.types as ocu_types
from open_computer_use.types import begin_snapshot as types_begin_snapshot
from open_computer_use.vision import annotate_screenshot, describe_elements, ocr_extract
from open_computer_use.matcher import find_elements
from open_computer_use.display import pixel_to_point


class VisualAgent:
    """Codex-like visual agent for desktop automation."""
    
    def __init__(
        self,
        app: str,
        task: str,
        max_steps: int = 20,
        show_mouse: bool = True,
        annotate: bool = True,
        use_vision: bool = False,
        vision_model: str = "gpt-4o",
        vision_api_key: Optional[str] = None,
    ):
        self.app = app
        self.task = task
        self.max_steps = max_steps
        self.show_mouse = show_mouse
        self.annotate = annotate
        self.use_vision = use_vision
        self.vision_model = vision_model
        self.vision_api_key = vision_api_key
        
        self.backend = None
        self.app_info = None
        self.step = 0
        self.history: List[Dict[str, Any]] = []
        
    def initialize(self):
        """Initialize backend and launch app."""
        print(f"🚀 Starting Visual Agent for: {self.app}")
        print(f"📋 Task: {self.task}")
        
        self.backend = get_backend()
        self.app_info = self.backend.activate_or_launch_app(self.app)
        print(f"✅ App activated: {self.app_info.get('name')} (PID: {self.app_info.get('pid')})")
        
        begin_snapshot()
        import open_computer_use.types as ocu_types
        ocu_types.LAST_APP = self.app
        
    def capture_and_analyze(self) -> Dict[str, Any]:
        """Capture screenshot and get accessibility tree."""
        # Get accessibility tree
        tree = self.backend.get_accessibility_tree(
            self.app, 
            int(self.app_info.get("pid", 0)),
            max_depth=7,
            max_elements=200,
            include_menubar=True,
        )
        
        # Capture screenshot
        b64, width, height, method = self.backend.capture_screenshot()
        if not b64:
            raise RuntimeError("Failed to capture screenshot")
            
        screenshot_bytes = base64.b64decode(b64)
        ocu_types.LAST_SCREENSHOT = screenshot_bytes
        
        # Build elements list
        elements = self._extract_elements(tree)
        
        # OCR if needed
        ocr_results = []
        if self.use_vision:
            ocr_results = ocr_extract(screenshot_bytes)
            for item in ocr_results:
                sx, sy = pixel_to_point(item["x"], item["y"])
                item["screen_rect"] = {"x": round(sx, 2), "y": round(sy, 2)}
        
        # Annotate screenshot
        annotated_b64 = None
        if self.annotate and elements:
            try:
                annotated = annotate_screenshot(screenshot_bytes, elements)
                annotated_b64 = base64.b64encode(annotated).decode("ascii")
            except Exception as e:
                print(f"⚠️ Annotation failed: {e}")
                annotated_b64 = b64
        else:
            annotated_b64 = b64
            
        return {
            "screenshot_b64": b64,
            "annotated_b64": annotated_b64,
            "width": width,
            "height": height,
            "elements": elements,
            "ocr": ocr_results,
            "tree": tree,
            "app_info": self.app_info,
        }
    
    def _extract_elements(self, tree: Dict[str, Any]) -> List[Dict[str, Any]]:
        """Extract interactive elements from accessibility tree."""
        elements = []
        
        def walk(node: Dict[str, Any]):
            role = str(node.get("role") or "").lower()
            value = node.get("value") if isinstance(node.get("value"), (str, int, float)) else None
            
            if any(token in role for token in ("static text", "text field", "text area", "combo box")):
                label = value or node.get("title") or node.get("description")
            else:
                label = node.get("title") or node.get("description") or value
            label = label or node.get("placeholder")
            
            if node.get("element_index"):
                entry = {
                    "index": node.get("element_index"),
                    "element_index": node.get("element_index"),
                    "role": node.get("role"),
                    "title": label,
                    "label": label,
                    "frame": node.get("frame"),
                    "enabled": node.get("enabled", True),
                    "selected": node.get("selected"),
                    "window": node.get("window"),
                    "actions": node.get("actions"),
                }
                elements.append(entry)
                
            for child in node.get("children", []):
                walk(child)
                
        walk(tree)
        return elements
    
    def decide_action(self, state: Dict[str, Any]) -> Dict[str, Any]:
        """Decide next action based on current state.
        
        In a full implementation, this would call a vision LLM.
        For now, it uses the matcher to find elements by description.
        """
        # This is where a vision model would be called
        # For now, we'll use a simple heuristic or require user input
        
        if self.use_vision and self.vision_api_key:
            return self._decide_with_vision(state)
        else:
            return self._decide_with_matcher(state)
    
    def _decide_with_vision(self, state: Dict[str, Any]) -> Dict[str, Any]:
        """Use vision model to decide action."""
        try:
            from openai import OpenAI
            client = OpenAI(api_key=self.vision_api_key)
            
            # Prepare prompt with elements description
            elements_desc = describe_elements(state["elements"])
            
            system_prompt = f"""You are a desktop automation agent. Analyze the screenshot and accessibility tree.

Current task: {self.task}
App: {self.app}

Accessibility elements:
{elements_desc}

Available actions (return ONLY JSON):
- {{"type": "click", "element_index": "123"}} - Click an element by index
- {{"type": "click", "x": 100, "y": 200}} - Click at coordinates
- {{"type": "type", "text": "hello"}} - Type text
- {{"type": "key", "key": "enter"}} - Press key
- {{"type": "scroll", "element_index": "123", "direction": "down"}} - Scroll
- {{"type": "done", "result": "Task completed"}} - Task complete

Return only the JSON action."""
            
            messages = [
                {"role": "system", "content": system_prompt},
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:image/png;base64,{state['annotated_b64']}"}
                        },
                        {"type": "text", "text": f"Task: {self.task}\nWhat action should I take? Return JSON only."}
                    ]
                }
            ]
            
            response = client.chat.completions.create(
                model=self.vision_model,
                messages=messages,
                max_tokens=512,
                temperature=0.1
            )
            
            content = response.choices[0].message.content
            # Parse JSON from response
            import re
            try:
                return json.loads(content)
            except json.JSONDecodeError:
                # Try to extract JSON
                patterns = [r'\{[^{}]*\}', r'\{[\s\S]*?\}']
                for pattern in patterns:
                    matches = re.findall(pattern, content, re.MULTILINE)
                    for match in matches:
                        try:
                            return json.loads(match)
                        except json.JSONDecodeError:
                            continue
                return {"type": "error", "message": "Could not parse vision response"}
                
        except Exception as e:
            print(f"⚠️ Vision decision failed: {e}")
            return self._decide_with_matcher(state)
    
    def _decide_with_matcher(self, state: Dict[str, Any]) -> Dict[str, Any]:
        """Use element matcher to find relevant elements."""
        # For demo purposes, we'll just return a prompt for the user
        # In a real implementation, this would use the task description to find elements
        
        print("\n" + "="*60)
        print(f"STEP {self.step + 1}/{self.max_steps}")
        print(f"Task: {self.task}")
        print(f"Found {len(state['elements'])} interactive elements")
        
        # Show top elements
        for i, el in enumerate(state['elements'][:10]):
            frame = el.get('frame', {})
            pos = f"({frame.get('center_x', 0):.0f}, {frame.get('center_y', 0):.0f})" if frame else "no frame"
            print(f"  [{el['element_index']}] {el['role']}: {el['title'][:60]} {pos}")
        
        if len(state['elements']) > 10:
            print(f"  ... and {len(state['elements']) - 10} more")
            
        print("\nOptions:")
        print("  1. Click element by index")
        print("  2. Click coordinates (x,y)")
        print("  3. Type text")
        print("  4. Press key")
        print("  5. Scroll")
        print("  6. Done")
        print("  7. Re-capture")
        
        choice = input("\nChoose action (1-7): ").strip()
        
        if choice == "1":
            idx = input("Element index: ").strip()
            return {"type": "click", "element_index": idx}
        elif choice == "2":
            x = int(input("X: "))
            y = int(input("Y: "))
            return {"type": "click", "x": x, "y": y}
        elif choice == "3":
            text = input("Text to type: ")
            return {"type": "type", "text": text}
        elif choice == "4":
            key = input("Key (e.g., enter, cmd+t): ")
            return {"type": "key", "key": key}
        elif choice == "5":
            direction = input("Direction (up/down/left/right): ").strip() or "down"
            idx = input("Element index (optional): ").strip()
            action = {"type": "scroll", "direction": direction}
            if idx:
                action["element_index"] = idx
            return action
        elif choice == "6":
            result = input("Result description: ")
            return {"type": "done", "result": result}
        else:
            return {"type": "recapture"}
    
    def execute_action(self, action: Dict[str, Any]) -> Dict[str, Any]:
        """Execute the decided action."""
        action_type = action.get("type")
        
        try:
            if action_type == "click":
                if "element_index" in action:
                    result = self.backend.click(element_index=action["element_index"])
                else:
                    x = int(action.get("x", 0))
                    y = int(action.get("y", 0))
                    result = self.backend.click(x=x, y=y, coordinate_space="screen")
                return {"success": True, "action": f"clicked at {action.get('element_index') or (action.get('x'), action.get('y'))}"}
                
            elif action_type == "type":
                text = action.get("text", "")
                result = self.backend.type_text(text)
                return {"success": True, "action": f"typed {len(text)} chars"}
                
            elif action_type == "key":
                key = action.get("key", "")
                result = self.backend.press_key(key)
                return {"success": True, "action": f"pressed {key}"}
                
            elif action_type == "scroll":
                element_index = action.get("element_index")
                direction = action.get("direction", "down")
                result = self.backend.scroll(
                    element_index=element_index,
                    direction=direction,
                    pages=1
                )
                return {"success": True, "action": f"scrolled {direction}"}
                
            elif action_type == "done":
                return {"success": True, "done": True, "result": action.get("result", "Task completed")}
                
            elif action_type == "recapture":
                return {"success": True, "action": "recapturing..."}
                
            else:
                return {"success": False, "error": f"Unknown action type: {action_type}"}
                
        except Exception as e:
            return {"success": False, "error": str(e)}
    
    def run(self) -> Dict[str, Any]:
        """Run the visual agent loop."""
        self.initialize()
        
        for self.step in range(self.max_steps):
            print(f"\n{'='*60}")
            print(f"🔄 Step {self.step + 1}/{self.max_steps}")
            
            # Capture and analyze
            state = self.capture_and_analyze()
            
            # Save screenshot for review
            self._save_screenshot(state)
            
            # Decide action
            action = self.decide_action(state)
            
            # Check for done
            if action.get("type") == "done":
                print(f"✅ Task completed: {action.get('result')}")
                return {"success": True, "result": action.get("result"), "steps": self.step + 1}
            
            if action.get("type") == "recapture":
                continue
            
            # Execute action
            print(f"🎯 Executing: {action}")
            result = self.execute_action(action)
            
            if not result.get("success"):
                print(f"❌ Action failed: {result.get('error')}")
                return {"success": False, "error": result.get("error"), "steps": self.step + 1}
            
            print(f"✅ {result.get('action')}")
            
            # Wait for UI to settle
            time.sleep(0.5)
            
            # Record history
            self.history.append({
                "step": self.step + 1,
                "action": action,
                "result": result,
            })
        
        return {"success": False, "error": "Max steps reached", "steps": self.max_steps}
    
    def _save_screenshot(self, state: Dict[str, Any], mouse_pos: tuple = None):
        """Save screenshot for visual review."""
        artifacts_dir = Path("artifacts/screenshots")
        artifacts_dir.mkdir(parents=True, exist_ok=True)
        
        timestamp = time.strftime("%Y%m%d-%H%M%S")
        filename = artifacts_dir / f"step-{self.step + 1:03d}-{timestamp}.png"
        
        # Add mouse pointer if provided
        image_bytes = base64.b64decode(state["annotated_b64"])
        if mouse_pos and self.show_mouse:
            from PIL import Image, ImageDraw
            import io
            img = Image.open(io.BytesIO(image_bytes)).convert("RGBA")
            draw = ImageDraw.Draw(img)
            # Draw mouse pointer (triangle)
            mx, my = mouse_pos
            draw.polygon([(mx, my), (mx, my+20), (mx+15, my+12)], fill='red', outline='black', width=2)
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            image_bytes = buf.getvalue()
        
        with open(filename, "wb") as f:
            f.write(image_bytes)
        
        print(f"📸 Screenshot saved: {filename}")


def main():
    parser = argparse.ArgumentParser(description="Visual Agent - Codex-like desktop automation")
    parser.add_argument("--task", "-t", required=True, help="Task to accomplish")
    parser.add_argument("--app", "-a", required=True, help="Target app (e.g., Safari, Chrome)")
    parser.add_argument("--steps", "-s", type=int, default=20, help="Max steps")
    parser.add_argument("--no-annotate", action="store_true", help="Disable screenshot annotation")
    parser.add_argument("--vision", action="store_true", help="Use vision model for decisions")
    parser.add_argument("--vision-model", default="gpt-4o", help="Vision model to use")
    parser.add_argument("--vision-key", help="API key for vision model")
    
    args = parser.parse_args()
    
    agent = VisualAgent(
        app=args.app,
        task=args.task,
        max_steps=args.steps,
        annotate=not args.no_annotate,
        use_vision=args.vision,
        vision_model=args.vision_model,
        vision_api_key=args.vision_key or os.environ.get("OPENAI_API_KEY"),
    )
    
    try:
        result = agent.run()
        print("\n" + "="*60)
        print("FINAL RESULT:")
        print(json.dumps(result, indent=2))
    except KeyboardInterrupt:
        print("\n⚠️ Interrupted by user")
        sys.exit(1)
    except Exception as e:
        print(f"\n❌ Error: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()