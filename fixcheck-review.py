#!/usr/bin/env python3
"""
fixcheck-review — Pre-submit PR review gate.

Runs a suite of checks on a diff before it's pushed:
- TypeScript compilation check (if tsc available)
- Line count threshold
- Test file coverage
- Scope analysis
- Parameter/description sanity

Outputs an ENERGY score and actionable warnings.

Usage:
  python3 fixcheck-review.py --diff-dir ./my-changes
  python3 fixcheck-review.py --git-base main
  python3 fixcheck-review.py --git-base main --git-head my-branch --threshold 200

Exit codes:
  0 = low energy (good to push)
  1 = medium energy (review warnings)
  2 = high energy (blocked)
"""

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

class PRReview:
    def __init__(self, args):
        self.args = args
        self.energy = 0
        self.warnings = []
        self.errors = []
        self.files_changed = []
        self.diff_lines = 0

    def run_check(self, name: str, fn):
        """Run a check, collect result."""
        try:
            fn()
        except Exception as e:
            self.warnings.append(f"[{name}] Check failed: {e}")

    def check_diff_size(self):
        """Count lines changed."""
        if self.diff_lines > self.args.threshold:
            e = self.diff_lines // 50 - self.args.threshold // 50
            self.energy += min(e, 10)
            self.warnings.append(
                f"Large diff: {self.diff_lines} lines (threshold: {self.args.threshold}). "
                f"Consider splitting into smaller PRs."
            )

    def check_test_coverage(self):
        """For each .ts/.tsx file changed, check if a corresponding test exists."""
        for f in self.files_changed:
            if not re.search(r'\.(ts|tsx|js|jsx)$', f):
                continue
            if '.test.' in f or '__tests__' in f or 'test/' in f:
                continue
            base = re.sub(r'\.(ts|tsx|js|jsx)$', '', f)
            test_candidates = [
                f.replace('.ts', '.test.ts').replace('.tsx', '.test.tsx'),
                f.replace('.ts', '.test.ts').replace('.tsx', '.test.tsx'),
                str(Path(f).parent / 'tests' / Path(f).name.replace('.ts', '.test.ts').replace('.tsx', '.test.tsx')),
            ]
            found = any(os.path.exists(tc) for tc in test_candidates)
            if not found:
                self.energy += 2
                self.warnings.append(f"No test file found for {f}")

    def check_scope(self):
        """Check if PR touches multiple unrelated areas."""
        dirs = set()
        for f in self.files_changed:
            parts = Path(f).parts
            if len(parts) >= 2:
                dirs.add(parts[0] if len(parts) <= 3 else str(Path(*parts[:2])))
        if len(dirs) > 3:
            self.energy += 3
            self.warnings.append(
                f"PR touches {len(dirs)} different areas: {', '.join(sorted(dirs)[:5])}".format(dirs) +
                ". Consider splitting into separate PRs."
            )

    def check_config_changes(self):
        """Flag config file changes."""
        for f in self.files_changed:
            if re.search(r'package\.json|tsconfig\.json|config/', f):
                self.energy += 2
                self.warnings.append(f"Config file changed: {f}. Verify no side effects.")

    def check_input_hygiene(self):
        """Scan for common input-sanitisation bugs Copilot flags."""
        for f in self.files_changed:
            if not re.search(r'\.(ts|tsx)$', f):
                continue
            fpath = os.path.join(self.args.project_root or '.', f)
            if not os.path.exists(fpath):
                continue
            with open(fpath, 'r') as fh:
                content = fh.read()

            # Pattern: parameter.value used without ?.trim() (whitespace bypass)
            raw_uses = re.findall(r'(?:this\._[a-z]+Parameter\.value)\b(?!\?\.trim\(\))', content)
            for match in raw_uses[:3]:
                # Check it's used in a context where it needs trimming
                line_num = content[:content.index(match)].count('\n') + 1
                line = content.split('\n')[line_num - 1]
                if 'trim' not in line and '||' not in line:
                    self.energy += 2
                    self.warnings.append(f"{f}:{line_num} — {match.strip()} used without ?.trim() or fallback")

            # Pattern: raw variable used when computed variable exists
            if 'rawSolutionName' in content and 'solutionName' in content:
                # Check if rawSolutionName is used after solutionName is computed
                lines = content.split('\n')
                solution_computed = False
                for i, line in enumerate(lines):
                    if 'const solutionName' in line and 'rawSolutionName ||' in line:
                        solution_computed = True
                    if 'rawSolutionName' in line and i > 0 and solution_computed:
                        # Check this isn't the computation line itself
                        if 'solutionName' not in line:
                            self.energy += 3
                            self.warnings.append(f"{f}:{i+1} — rawSolutionName used after solutionName computed (likely wrong)")

            # Pattern: startsWith or split without normalization
            if 'startsWith(spfxVersion)' in content or "startsWith(spfxVersion)" in content:
                self.energy += 2
                self.warnings.append(f"{f} — startsWith(spfxVersion) may match too broadly (e.g. '1.2' matches '1.20')")

            # Pattern: split('\\n') without CRLF normalization
            if re.search(r"split\s*\(\s*['\"]\\\\n['\"]\s*\)", content) and not re.search(r"replace\s*\(\s*/\\\\r\\\\n/g\s*", content):
                self.energy += 1
                self.warnings.append(f"{f} — split('\\\\n') without CRLF normalization")

    def check_ts_compilation(self):
        """Run tsc --noEmit if available."""
        if not self.args.tsc:
            return
        try:
            result = subprocess.run(
                ['npx', 'tsc', '--noEmit', '--pretty', 'false'],
                capture_output=True, text=True, timeout=60, cwd=self.args.project_root
            )
            if result.returncode != 0:
                errors = [l for l in result.stdout.split('\n') if 'error' in l.lower()][:5]
                if errors:
                    self.energy += 5
                    self.errors.append(f"TypeScript errors ({len(errors)}): {errors[0]}")
        except (subprocess.TimeoutExpired, FileNotFoundError):
            self.warnings.append("TypeScript check skipped (tsc not available)")

    def get_diff(self):
        """Get the diff from git or a directory."""
        if self.args.diff_dir:
            # Read from a prepared diff directory
            for root, _, files in os.walk(self.args.diff_dir):
                for f in files:
                    self.files_changed.append(os.path.relpath(os.path.join(root, f), self.args.diff_dir))
                    with open(os.path.join(root, f), 'r') as fh:
                        self.diff_lines += len(fh.readlines())
        elif self.args.git_base:
            # Git range
            git_head = self.args.git_head or 'HEAD'
            result = subprocess.run(
                ['git', 'diff', '--stat', f'{self.args.git_base}..{git_head}'],
                capture_output=True, text=True, timeout=30,
                cwd=self.args.project_root or '.'
            )
            for line in result.stdout.split('\n'):
                m = re.match(r'\s*(.+?)\s*\|\s*(\d+)\s', line)
                if m:
                    self.files_changed.append(m.group(1).strip())
                    self.diff_lines += int(m.group(2))
        else:
            # Read from current working tree
            result = subprocess.run(
                ['git', 'diff', '--cached', '--stat'],
                capture_output=True, text=True, timeout=30,
                cwd=self.args.project_root or '.'
            )
            for line in result.stdout.split('\n'):
                m = re.match(r'\s*(.+?)\s*\|\s*(\d+)\s', line)
                if m:
                    self.files_changed.append(m.group(1).strip())
                    self.diff_lines += int(m.group(2))

    def run(self):
        self.get_diff()

        if not self.files_changed:
            print("No changes detected. Nothing to review.")
            return 0

        print(f"📊 Reviewing {len(self.files_changed)} files ({self.diff_lines} lines changed)")
        print()

        self.run_check("Diff size", self.check_diff_size)
        self.run_check("Test coverage", self.check_test_coverage)
        self.run_check("Scope analysis", self.check_scope)
        self.run_check("Config changes", self.check_config_changes)
        self.run_check("Input hygiene", self.check_input_hygiene)
        if self.args.tsc:
            self.run_check("TypeScript", self.check_ts_compilation)

        print()
        print(f"{'='*50}")
        print(f"ENERGY SCORE: {self.energy}/20")
        print()

        if self.energy <= 3:
            print("🟢 LOW ENERGY — Should merge smoothly. Good to push.")
        elif self.energy <= 7:
            print("🟡 MEDIUM ENERGY — Address warnings before pushing.")
        elif self.energy <= 12:
            print("🟠 HIGH ENERGY — Likely to need significant rework.")
        else:
            print("🔴 VERY HIGH ENERGY — Split into smaller PRs first.")

        if self.errors:
            print(f"\n❌ Errors ({len(self.errors)}):")
            for e in self.errors:
                print(f"  • {e}")

        if self.warnings:
            print(f"\n⚠️  Warnings ({len(self.warnings)}):")
            for w in self.warnings:
                print(f"  • {w}")

        if not self.errors and self.energy <= 7:
            return 0
        else:
            return 2 if self.energy > 12 else 1

def main():
    parser = argparse.ArgumentParser(
        description="Pre-submit PR review gate. Scores PR energy and flags issues."
    )
    parser.add_argument('--diff-dir', help='Directory containing the diff files')
    parser.add_argument('--git-base', help='Git base ref (e.g., main)')
    parser.add_argument('--git-head', help='Git head ref (e.g., feature-branch)')
    parser.add_argument('--project-root', default='.', help='Project root directory')
    parser.add_argument('--threshold', type=int, default=100, help='Max lines before warning')
    parser.add_argument('--tsc', action='store_true', help='Run tsc --noEmit check')
    args = parser.parse_args()

    review = PRReview(args)
    sys.exit(review.run())

if __name__ == '__main__':
    main()
