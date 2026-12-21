# The core checkout the tests run against, found as tests/test_pages.py finds
# it (SD_PACK, else the installed sd), and its dev interpreter: that one
# carries python-pptx, which the research deck tests read decks with.
PACK ?= $(or $(SD_PACK),$(patsubst %/bin/sd,%,$(realpath $(shell command -v sd))))
PYTHON ?= $(or $(wildcard $(PACK)/.venv/bin/python),python3)

.PHONY: check test fonts

check: test

test:
	$(PYTHON) -m unittest discover -s tests -t . -v

# Re-fetch the research deck's woff2 faces into research/fonts/ and
# regenerate research/lib/sd_research_fonts.py from them. Needs network;
# not part of `check`. Commit both.
fonts:
	$(PYTHON) research/lib/sd_research_fonts_build.py
