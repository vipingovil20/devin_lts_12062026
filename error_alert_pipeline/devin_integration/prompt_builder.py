"""
devin_integration/prompt_builder.py
Builds structured prompts for each Devin session stage.
"""
from __future__ import annotations
from typing import Any, Dict


class DevinPromptBuilder:

    @staticmethod
    def stage1_email_parse(kv: Dict[str, Any]) -> str:
        kv_block = "\n".join(
            f"  {k}: {v}" for k, v in kv.items() if not k.startswith("_")
        )
        return (
            "You are a DevOps engineer responding to a production alert.\n\n"
            "Key-value pairs extracted from the error alert email:\n"
            f"{kv_block}\n\n"
            "Tasks:\n"
            "1. Confirm log_path is accessible on disk.\n"
            "2. Note the exception class name.\n"
            "3. DO NOT make any code changes yet.\n"
            "4. Report: confirmed log path, exception name, and any additional context."
        )

    @staticmethod
    def stage2_log_inspect(meta: Dict[str, Any]) -> str:
        st = (f"\n\nStack trace:\n```\n{meta.get('stack_trace','')[:2000]}\n```"
              if meta.get("stack_trace") else "")
        return (
            "Production exception detected — inspect the source file.\n\n"
            f"Exception : {meta.get('exception_type','')} — {meta.get('exception_message','')}\n"
            f"File      : {meta.get('source_file','')}  Line: {meta.get('source_line','')}\n"
            f"Service   : {meta.get('service','')}  Env: {meta.get('environment','')}"
            f"{st}\n\n"
            "Tasks:\n"
            f"1. Open `{meta.get('source_file','')}` at line {meta.get('source_line','')}.\n"
            "2. Read ±20 lines of context.\n"
            "3. DO NOT fix anything yet.\n"
            "4. Report: function name, is root cause visible (y/n), other files involved."
        )

    @staticmethod
    def stage3_implement_fix(analysis: Dict[str, Any]) -> str:
        patterns = "\n".join(f"  - {p}" for p in analysis.get("related_patterns", []))
        return f"""\
Autonomous fix task — production exception has been root-cause analysed.

Exception    : {analysis.get('exception_type','')}
File         : {analysis.get('source_file','')}  Line: {analysis.get('source_line','')}
Component    : {analysis.get('affected_component','')}
Service      : {analysis.get('service','')}  Env: {analysis.get('environment','')}
Confidence   : {analysis.get('confidence','')}

ROOT CAUSE:
{analysis.get('root_cause','')}

IMPACT:
{analysis.get('impact_assessment','')}

SUGGESTED FIX:
{analysis.get('suggested_fix','')}

{('RELATED PATTERNS:\n' + patterns) if patterns else ''}

YOUR TASKS:
1. Open `{analysis.get('source_file','')}` and implement the fix.
2. Check other files for corresponding changes.
3. Write / update unit tests covering the fixed path.
4. Run the test suite — confirm it passes.
5. Commit with message:
       fix({analysis.get('service','')}): resolve {analysis.get('exception_type','')} at line {analysis.get('source_line','')}
6. Push branch and open a Pull Request:
   Title  : [AUTOFIX] {analysis.get('exception_type','')} in {analysis.get('affected_component','')}
   Labels : bug, autofix, {analysis.get('environment','')}
7. Post the PR URL here. DO NOT merge.
"""
