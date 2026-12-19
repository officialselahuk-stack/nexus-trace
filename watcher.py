import os
import re

class ContextWatcher:
    def __init__(self, context_file="CLAUDE.md"):
        self.context_file = context_file

    def extract_rules(self):
        """Simple extraction of keywords/entities from the context file."""
        if not os.path.exists(self.context_file):
            return []
        
        with open(self.context_file, 'r') as f:
            content = f.read()
            # Find words following 'use', 'avoid', or 'touch'
            rules = re.findall(r"(?:use|avoid|touch)\s+([\w\.]+)", content, re.IGNORECASE)
            return list(set(rules))

    def check_drift(self, codebase_path):
        """Checks if the entities in the context file still exist in the code."""
        rules = self.extract_rules()
        if not rules:
            return "No rules found in context file."

        stale_rules = []
        all_code = ""

        for root, dirs, files in os.walk(codebase_path):
            for file in files:
                if file.endswith(".py") or file.endswith(".ts") or file.endswith(".js"):
                    with open(os.path.join(root, file), 'r', errors='ignore') as f:
                        all_code += f.read() + "\n"

        for rule in rules:
            if rule not in all_code:
                stale_rules.append(rule)
        
        return stale_rules
