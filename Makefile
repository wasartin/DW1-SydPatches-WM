# Shortcuts for the build scripts. Run `make` to list them.
# Written for the GNU Make 3.81 that ships with macOS.

PYTHON ?= python3
PORT   ?= 8765
DISC   ?=
EMULATOR ?= OpenEmu

IMAGE    := DigimonWorldPatched
DIALOGUE := dialogue
SCN      := extract/DIGIMON/SCN

.DEFAULT_GOAL := help
.PHONY: help setup extract build rebuild patch editor play open verify dialogue-verify newgame-verify dialogue-extract \
        context check clean clean-tests pages pages-preview

help: ## Show this list
	@echo "Digimon World patches"
	@echo
	@grep -E '^[a-zA-Z_-]+:.*## ' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*## "}; {printf "  make %-18s %s\n", $$1, $$2}'
	@echo
	@echo "Options: DISC=<US disc .bin> for extract, PORT=$(PORT) for editor, EMULATOR=$(EMULATOR) for play"

# ---------------------------------------------------------------------------------------------------------------------
# first time setup

setup: ## Build the macOS toolchain (compiler, armips, mkpsxiso), takes a while
	bash tools/macos/setup.sh

extract: ## Extract the original game: make extract DISC='/path/to/Digimon World (USA).bin'
	@if [ -z "$(DISC)" ]; then echo "Usage: make extract DISC='/path/to/Digimon World (USA).bin'" >&2; exit 1; fi
	bash extract.sh "$(DISC)"

check: ## Check that the tools and extracted game files are in place
	@bash -c 'source tools/build-env.sh; ok=1; \
	  for t in "$$MIPS_CXX" "$$ARMIPS" "$$MKPSXISO" "$$DUMPSXISO"; do \
	    if command -v "$$t" >/dev/null 2>&1; then echo "  ok       $$t"; else echo "  missing  $$t (run make setup)"; ok=0; fi; \
	  done; \
	  if command -v $(PYTHON) >/dev/null 2>&1; then echo "  ok       $(PYTHON)"; else echo "  missing  $(PYTHON)"; ok=0; fi; \
	  if [ -f extract/DIGIMON/SLUS_010.32 ]; then echo "  ok       extract/ (original game files)"; \
	  else echo "  missing  extract/ (run make extract DISC=...)"; ok=0; fi; \
	  [ $$ok = 1 ]'

# ---------------------------------------------------------------------------------------------------------------------
# building and playing

build: ## Build DigimonWorldPatched.bin/.cue (code, patches and dialogue)
	bash rebuild.sh
	@echo
	@echo "Built $(IMAGE).bin and $(IMAGE).cue"

rebuild: build ## Same as build

patch: ## Build, then make a patch zip for Windows players: make patch DISC='/path/to/Digimon World (USA).bin'
	@if [ ! -f "$(DISC)" ]; then echo "Usage: make patch DISC='/path/to/Digimon World (USA).bin'" >&2; exit 1; fi
	$(MAKE) build
	$(PYTHON) tools/scripts/dw1patch.py "$(DISC)" $(IMAGE).bin DigimonWorldPatch.zip

play: build open ## Build, then open the disc in OpenEmu

open: ## Open the last built disc in OpenEmu without building
	@if [ ! -f $(IMAGE).cue ]; then echo "No $(IMAGE).cue yet, run make build first." >&2; exit 1; fi
	@echo "Opening $(IMAGE).cue in $(EMULATOR)."
	@echo "OpenEmu copies games into its library: if an older copy is listed, delete it there first."
	open -a "$(EMULATOR)" "$(CURDIR)/$(IMAGE).cue"

# ---------------------------------------------------------------------------------------------------------------------
# dialogue

editor: ## Start the dialogue and evolution editor at http://localhost:8765
	$(PYTHON) tools/dialogue-editor/server.py --port $(PORT)

verify: dialogue-verify newgame-verify ## Run the self-checks

dialogue-verify: ## Check that the dialogue tool round-trips every script of the original game
	$(PYTHON) tools/scripts/dw1script.py verify $(SCN)

newgame-verify: ## Check that the new-game Rookie question text (dialogue/newgame.txt) encodes
	$(PYTHON) tools/scripts/dw1newgame.py dialogue/newgame.txt

dialogue-extract: ## Re-extract dialogue/ from the original game (overwrites your edits, needs FORCE=1)
	@if [ "$(FORCE)" != 1 ]; then \
	  echo "This replaces every file in $(DIALOGUE)/ with the original text and loses your edits." >&2; \
	  echo "Run make dialogue-extract FORCE=1 if you are sure." >&2; exit 1; fi
	$(PYTHON) tools/scripts/dw1script.py extract $(SCN) $(DIALOGUE)

context: ## Write the editor's map/scene/speaker data to dialogue-context.json (for a look at the raw data)
	$(PYTHON) tools/scripts/dw1context.py extract/DIGIMON dialogue-context.json
	@echo "Wrote dialogue-context.json"

# ---------------------------------------------------------------------------------------------------------------------
# cleaning up

clean: ## Remove build output (work/, compiled/, syms.txt), keeps extract/ and the built disc
	rm -rf work compiled syms.txt dialogue-context.json

clean-tests: ## Remove the test discs (DigimonWorldEndingTest/, DigimonWorldDialogueTest/)
	rm -rf DigimonWorldEndingTest DigimonWorldDialogueTest

# ---------------------------------------------------------------------------------------------------------------------
# static site

pages: ## Write a read-only copy of the evolution page to docs/ for GitHub Pages
	$(PYTHON) tools/scripts/build_pages.py docs

pages-preview: pages ## Build docs/ and serve it at http://localhost:8766 to check it like GitHub Pages would
	@echo "Serving docs/ at http://localhost:8766 (Ctrl+C to stop)"
	$(PYTHON) -m http.server 8766 --directory docs
