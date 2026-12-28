#!/usr/bin/env python3
"""Split SoySauce.Storage's embedded JSON into small same-origin JSON assets."""
from pathlib import Path
import hashlib
import json
import re
import sys

ROOT = Path("soysauce-storage")
HTML_PATH = ROOT / "index.html"
MAX_BYTES = 38 * 1024 * 1024
PATTERN = re.compile(
    r'(<script type="application/json" id="ss-embedded-state">)(.*?)(</script>)',
    re.DOTALL,
)

def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")

IMAGE_KEYS = {"icon", "cover", "src"}
IMAGE_ARRAY_KEYS = {"images"}

def is_image_url(value):
    return isinstance(value, str) and value.startswith(("https://", "http://", "data:image/"))

def image_reference(url, image_refs, reverse_refs):
    ref = reverse_refs.get(url)
    if ref is None:
        ref = "i" + str(len(image_refs))
        reverse_refs[url] = ref
        image_refs[ref] = url
    return {"$ssImage": ref}

def hydrate_images(value, image_refs):
    if isinstance(value, dict):
        if set(value.keys()) == {"$ssImage"}:
            ref = value["$ssImage"]
            if ref not in image_refs:
                raise SystemExit(f"Unknown existing image reference: {ref}")
            return image_refs[ref]
        return {key: hydrate_images(child, image_refs) for key, child in value.items()}
    if isinstance(value, list):
        return [hydrate_images(child, image_refs) for child in value]
    return value
def externalise_images(value, image_refs, reverse_refs, parent_key=None):
    if isinstance(value, dict):
        return {key: externalise_images(child, image_refs, reverse_refs, key) for key, child in value.items()}
    if isinstance(value, list):
        if parent_key in IMAGE_ARRAY_KEYS:
            return [image_reference(item, image_refs, reverse_refs) if is_image_url(item) else externalise_images(item, image_refs, reverse_refs) for item in value]
        return [externalise_images(item, image_refs, reverse_refs) for item in value]
    if parent_key in IMAGE_KEYS and is_image_url(value):
        return image_reference(value, image_refs, reverse_refs)
    return value
def split_entries(kind, entries):
    chunks, current, current_size = [], [], 2
    for entry in entries:
        raw = compact(entry)
        size = len(raw.encode("utf-8")) + (1 if current else 0)
        if size > MAX_BYTES:
            raise SystemExit(f"Single {kind} entry exceeds safe chunk size; refusing to modify data")
        if current and current_size + size > MAX_BYTES:
            chunks.append(current)
            current, current_size = [], 2
        current.append(entry)
        current_size += size
    if current or not chunks:
        chunks.append(current)
    result = []
    for index, chunk in enumerate(chunks):
        payload = compact(chunk)
        digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
        filename = f"data/{kind}-{index:03d}-{digest}.json"
        path = ROOT / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(payload, encoding="utf-8")
        result.append(filename)
    return result

html = HTML_PATH.read_text(encoding="utf-8")
match = PATTERN.search(html)
if not match:
    raise SystemExit("Embedded state block not found; refusing to modify site")
state = json.loads(match.group(2))
if not isinstance(state, dict) or (state.get("__externalParts") is not True and (not isinstance(state.get("folders"), list) or not isinstance(state.get("files"), list))):
    raise SystemExit("Embedded state shape is invalid; refusing to modify site")

# Hydrate an earlier split snapshot before applying the next split.
if state.get("__externalParts") is True:
    folders, files = [], []
    for name in state.get("folderParts", []):
        path = ROOT / name
        if not path.is_file():
            raise SystemExit(f"External state part missing: {name}")
        part = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(part, list):
            raise SystemExit(f"Invalid external state part: {name}")
        folders.extend(part)
    for name in state.get("fileParts", []):
        path = ROOT / name
        if not path.is_file():
            raise SystemExit(f"External state part missing: {name}")
        part = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(part, list):
            raise SystemExit(f"Invalid external state part: {name}")
        files.extend(part)
    if len(folders) != state.get("folderCount") or len(files) != state.get("fileCount"):
        raise SystemExit("External state count mismatch; refusing to modify site")
    previous_refs = state.get("imageRefs", {})
    folders = hydrate_images(folders, previous_refs)
    files = hydrate_images(files, previous_refs)
    state = {"folders": folders, "files": files, "settings": state.get("settings", {})}

image_refs = {}
reverse_image_refs = {}
folders_compact = externalise_images(state["folders"], image_refs, reverse_image_refs)
files_compact = externalise_images(state["files"], image_refs, reverse_image_refs)
folder_parts = split_entries("folders", folders_compact)
file_parts = split_entries("files", files_compact)
manifest = {
    "__externalParts": True,
    "folderParts": folder_parts,
    "fileParts": file_parts,
    "settings": state.get("settings", {}),
    "folderCount": len(state["folders"]),
    "fileCount": len(state["files"]),
    "imageRefs": image_refs,
}
replacement = match.group(1) + compact(manifest) + match.group(3)
html = html[:match.start()] + replacement + html[match.end():]
keep = set(folder_parts + file_parts)
for old_path in (ROOT / "data").glob("*.json"):
    relative = old_path.relative_to(ROOT).as_posix()
    if relative not in keep:
        old_path.unlink()

old = '        var embeddedState = embeddedStateEl ? JSON.parse(embeddedStateEl.textContent) : null;'
new = r'''        var embeddedState = embeddedStateEl ? JSON.parse(embeddedStateEl.textContent) : null;
        /* Large public snapshots are stored as same-origin JSON parts.
           Synchronous reads keep the existing startup/persistence order
           intact: DEFAULT_STATE is complete before loadState() runs. */
        if (embeddedState && embeddedState.__externalParts === true) {
          function readEmbeddedPart(path) {
            if (!/^data\/(folders|files)-[0-9]{3}-[a-f0-9]{16}\.json$/.test(path)) {
              throw new Error("Invalid external state part path");
            }
            var request = new XMLHttpRequest();
            request.open("GET", new URL(path, document.baseURI).href, false);
            request.send(null);
            if (request.status < 200 || request.status >= 300) {
              throw new Error("External state part could not be loaded: " + path);
            }
            var parsed = JSON.parse(request.responseText);
            if (!Array.isArray(parsed)) throw new Error("Invalid external state part: " + path);
            return parsed;
          }
          var externalFolders = [], externalFiles = [];
          (embeddedState.folderParts || []).forEach(function (path) {
            externalFolders = externalFolders.concat(readEmbeddedPart(path));
          });
          (embeddedState.fileParts || []).forEach(function (path) {
            externalFiles = externalFiles.concat(readEmbeddedPart(path));
          });
          if (externalFolders.length !== embeddedState.folderCount || externalFiles.length !== embeddedState.fileCount) {
            throw new Error("External state count mismatch; refusing incomplete public data");
          }
          embeddedState = {
            folders: externalFolders,
            files: externalFiles,
            settings: embeddedState.settings || {}
          };
        }'''
if html.count(old) != 1:
    raise SystemExit(f"Runtime loader anchor count was {html.count(old)}, expected 1")
html = html.replace(old, new, 1)
HTML_PATH.write_text(html, encoding="utf-8")
print(f"Externalised state: {len(folder_parts)} folder part(s), {len(file_parts)} file part(s), {len(state['folders'])} folders, {len(state['files'])} files.")
