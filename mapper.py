import re

class ProvenanceMapper:
    def __init__(self):
        self.provenance_map = {} # {file_path: {line_no: trace_id}}

    def parse_diff(self, diff_text, trace_id):
        """
        Parses a git-style unified diff and maps added lines to a trace_id.
        """
        current_file = None
        line_offset = 0
        
        # Regex to find the file name in the diff
        file_header = re.compile(r"\+\+\+ b/(.*)")
        # Regex to find the chunk header: @@ -start,len +start,len @@
        chunk_header = re.compile(r"@@ -\d+,\d+ \+(\d+),\d+ @@")

        lines = diff_text.splitlines()
        for line in lines:
            file_match = file_header.match(line)
            if file_match:
                current_file = file_match.group(1)
                if current_file not in self.provenance_map:
                    self.provenance_map[current_file] = {}
                continue

            chunk_match = chunk_header.match(line)
            if chunk_match:
                # The starting line of the new file in this chunk
                line_offset = int(chunk_match.group(1))
                continue

            if line.startswith('+') and not line.startswith('+++'):
                # This is a line added by the AI
                self.provenance_map[current_file][line_offset] = trace_id
                line_offset += 1
            elif line.startswith(' '):
                # This is an unchanged line
                line_offset += 1
                
        return self.provenance_map
