#!/usr/bin/env bash
# Upload this project's files into a Dataform development workspace.
# Run from Cloud Shell, inside the project folder:
#   bash tools/upload_to_workspace.sh
# Only needed until the repository is connected to GitHub.
# Safe to re-run: existing files are overwritten with the local copy.
set -euo pipefail

PROJECT="${PROJECT:-cardinal-poc-515910}"
REGION="${REGION:-asia-south1}"          # region you chose for the Dataform repository
REPO="${REPO:-mawm-poc}"
WORKSPACE="${WORKSPACE:-poc-dev}"

BASE="https://dataform.googleapis.com/v1/projects/${PROJECT}/locations/${REGION}/repositories/${REPO}/workspaces/${WORKSPACE}"
TOKEN="$(gcloud auth print-access-token)"

call() {  # call <method> <body-json>
  curl -sS -X POST "${BASE}:$1" -H "Authorization: Bearer ${TOKEN}" \
       -H "Content-Type: application/json" --data-binary @- <<<"$2"
}

# Folders first (an "already exists" reply is fine).
for d in $(find . -mindepth 1 -type d ! -path './node_modules*' ! -path '*/__pycache__*' | sed 's|^\./||' | sort); do
  call makeDirectory "{\"path\": \"${d}\"}" >/dev/null || true
done

# Then every file.
count=0
while IFS= read -r f; do
  path="${f#./}"
  body="$(printf '{"path": "%s", "contents": "%s"}' "$path" "$(base64 -w0 "$f")")"
  out="$(call writeFile "$body")"
  if echo "$out" | grep -q '"error"'; then
    echo "FAILED  $path"; echo "$out"; exit 1
  fi
  echo "ok      $path"; count=$((count+1))
done < <(find . -type f ! -name '*.zip' ! -name 'upload_to_workspace.sh' ! -path './node_modules/*' ! -path '*/__pycache__/*' | sort)

echo "Uploaded ${count} files to ${REPO}/${WORKSPACE}. Refresh the workspace in the console."
