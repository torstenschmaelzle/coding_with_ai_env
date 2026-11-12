#!/usr/bin/env bash
# Idempotent GitHub setup for ADR 0012: labels, milestones, merge settings.
# Usage: scripts/setup_github.sh [owner/repo]   (needs an authenticated `gh`)
set -euo pipefail
REPO="${1:-torstenschmaelzle/coding_with_ai_env}"

label() { gh label create "$1" -R "$REPO" --color "$2" --description "$3" --force >/dev/null; echo "label $1"; }

for i in 1 2 3 4 5 6 7; do
  case $i in 1) d="Requirements";; 2) d="Design";; 3) d="Design refinement";; 4) d="Code generation";;
             5) d="Testing";; 6) d="Deployment";; 7) d="Maintenance and consistency";; esac
  label "P$i" "1d76db" "Phase P$i — $d"
done
for i in 1 2 3 4 5 6 7; do
  case $i in 1) d="Phases beyond coding";; 2) d="Alignment under change";; 3) d="Usability";;
             4) d="Agent architecture + docs";; 5) d="Developer-code connection";; 6) d="Showcases + scalability";;
             7) d="Artefact quality";; esac
  label "C$i" "5319e7" "Criterion C$i — $d"
done
label "owner:torsten"  "c5def5" "Owned by Torsten"
label "owner:valeria"  "f9d0c4" "Owned by Valeria"
label "ai-assisted"    "fbca04" "An AI tool wrote part of this change (see AI-Tool trailers)"
label "feature"        "0e8a16" "Implements part of the environment"
label "failure"        "b60205" "An agent of the environment produced wrong output"
label "decision"       "d4c5f9" "Needs a decision → ADR"
label "showcase"       "bfd4f2" "Showcase project work"
label "report"         "c2e0c6" "Report / presentation material"

milestone() {
  if ! gh api "repos/$REPO/milestones?state=all" --jq '.[].title' | grep -qx "$1"; then
    gh api "repos/$REPO/milestones" -f title="$1" -f due_on="$2" -f description="$3" >/dev/null
  fi
  echo "milestone $1"
}
milestone "W1 · walking skeleton"       "2026-11-15T22:59:00Z" "Spikes A–C, LLMClient, schema v0, RequirementsAgent, first renderers (plan §5)"
milestone "W2 · design + code skeleton" "2026-11-22T22:59:00Z" "Design agents, all renderers, adapter, CodeAgent, MCP, schema freeze 20 Nov"
milestone "W3 · wings after code"       "2026-11-29T22:59:00Z" "Tests, FailureAnalyst, deploy, drift, impact, trace focus, small showcase"
milestone "W4 · showcases + demo"       "2026-12-06T22:59:00Z" "Medium + large showcase, benchmark, metrics, rehearsals, UI freeze 3 Dec"
milestone "Presentation"                "2026-12-07T08:00:00Z" "Live demo 7 or 14 Dec"
milestone "Code submission"             "2026-12-16T22:59:00Z" "GitHub link by 16 Dec 23:59 CET"

# Merge commits only (keeps per-commit authorship + AI-Tool trailers), delete branches after merge.
gh api -X PATCH "repos/$REPO" -F allow_merge_commit=true -F allow_squash_merge=false \
  -F allow_rebase_merge=false -F delete_branch_on_merge=true >/dev/null
echo "merge settings: merge commits only, auto-delete branches"
