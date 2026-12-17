# Casey to do

Things only Casey can check or do (no access from Claude). From plan 261217 (Nick's 12/17 email).

## Before submission

- [ ] **IRB waiver wording.** Check Nick's sentence against the approval letter for STUDY00014815: "The University of Minnesota Institutional Review Board approved the study (STUDY00014815) and waived informed consent." The letter is not on this machine. The LTVV manuscript says "approved the study with a waiver of consent (STUDY00014815)", which agrees, but it is not the letter.
- [ ] **Code repository visibility.** https://github.com/eddin022/vent_ebp_variation is private now (GitHub returns 404 without login). Nick asked whether it will be public by submission. Before making it public:
  - check that no committed file, in any commit, holds real IDs or site data (`git log --all --stat`; `config.json`, `output_to_box/`, `plans/`, `meetings/` are gitignored, and `base_rule_attending_before_after.csv` must never be in history);
  - then reply to Nick.
- [ ] **STROBE checklist** for the submission (Nick: "We followed the ... STROBE reporting guideline").

## After the code changes for plan 261217

- [ ] Final run on the site server: `conda activate vent_ebp_r`, then `uv run python run_pipeline.py --run-tests` -> `output_to_box/2612xx/`.
- [ ] Read `ebp_diagnostics/18_cross_checks.csv` first (every check should PASS; the MORs should equal 261215).
- [ ] Upload `output_to_box/2612xx/manuscript_output/` (main/ and supplement/, with `MANIFEST.txt`) to Box for Claire.
- [ ] Reply to Nick: IRB check result, repo visibility, and that the files are on Box.
