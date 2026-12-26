# Changelog

All notable changes to this project are documented in this file.

The format follows [Keep a Changelog 1.1.0](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

Semantic Versioning rule 4 permits a `0.y.z` release to break anything without notice.
This project does not take that latitude: before `1.0.0` as after it, a breaking change
bumps the MINOR version and is listed under `Changed` or `Removed`. "0.x, caveat emptor"
warns nobody.

This file is written by hand and is never generated from `git log`. A commit log records
how the work was done; a changelog records what changed for someone depending on the
project, and the two are not the same document.

## [Unreleased]

### Added

- `consylr.einvoice` and the `consylr-einvoice` console script: whole-year
  matching of a company's purchase costs to the tax authority's e-invoice
  download, for Kenya (eTIMS) and Uganda (EFRIS), with Rwanda, Tanzania and
  Zambia rules as data. Each cost is supported, exempt, wrong buyer, duplicate,
  credited, missing or for review. The accepted expense total is predicted by
  **the authority's own method**: KRA's aggregate test for Kenya, line support
  elsewhere. Writes tax at risk, supplier request letters, a filing schedule
  and an evidence pack that reconcile to each other. Runs inside the offline
  guard. Supplier names are scored with joinless's `FuzzyScorer`, pinned to a
  commit, which adds `joinless` and `rapidfuzz` as the optional `einvoice`
  extra; the core keeps no dependencies.
- `consylr-einvoice sealed`: the final check against real ledgers kept outside
  any repository. It prints a digest and the miss per case, nothing from the
  ledger, and refuses a sealed set inside a repository.

- `consylr.cli` and the `consylr` console script — the project's own inference
  surface. Renders through the frozen prompt and **refuses a template whose
  digest is not the one the model was built against**; refuses an over-budget
  packet rather than letting the harness left-truncate it and answer confidently
  about records it never saw; reports what the packet held before the model
  produces anything; runs generation, and the model load, inside the offline
  guard.
- `consylr.offline` — the offline guarantee as something a test can falsify.
  `AF_INET` and `AF_INET6` are refused **at socket construction**, which covers
  TCP, UDP and anything after them; `AF_UNIX` is allowed. Name resolution is
  refused separately, since some resolvers reach libc without a Python socket.
  Re-entrant and safe across threads.
- `tools/evaluate_gguf.py` — runs a sealed set against a GGUF in three
  interfaces (the profiler's own `create_completion`, raw completion, and chat
  mode), with the window pinned to the harness's and the layers pinned to the
  CPU.
- `tools/gguf_manifest.py` — provenance for a quantised artefact, which inherits
  from a training run rather than owning it.

### Fixed

- `consylr.evidence` is gone. `consylr.schema` already resolved every identifier
  in every field, and the second implementation disagreed with it in three
  places.


Nothing released yet. The first version heading appears when there is something worth
installing.

### Added

- `consylr.canonical` — one order for an answer, for comparing answers. RFC-0001's answer is
  sets wearing lists, and every list is sorted recursively by its own entry's canonical JSON
  so that two answers holding the same entries compare equal whichever order they arrived in.
  It is deliberately not applied to training targets: record ids are assigned after the
  shuffle, so an id is a packet position, and ordering a target by it restores on twelve of
  fourteen families the positional regularity the corpus is permuted to destroy.
- `tools/rescore.py` — the metrics a stored run was reported with, beside the ones today's
  scorer gives, read from the run record rather than by re-running the model. It refuses a
  record whose `exam_digest` is not the exam's, refuses a metric it has no baseline for
  instead of defaulting it to zero, and prints the null control beside correspondence F1.
- `tools/` is now type-checked. Four defects reached one branch in a single unchecked file.

- `consylr.schema` — validation of model output against RFC-0001. The same validator is
  intended to ship in the product and to validate the training corpus, so that a corpus is
  not checked by a second implementation that only tests itself. It reports every violation
  rather than raising on the first.
- The residue rule as an executable check: a record is residue if and only if it appears in
  no match whose certainty is `supported` or `ambiguous`.
- Cross-output coherence checks: a `request` disposition must be covered by an `open` entry,
  and every disposed identifier must appear elsewhere in the output.
- Refusal of uncalibrated numeric certainty anywhere in an output.
- A test that executes every JSON example in RFC-0001 against the validator, so the
  specification and the code cannot drift apart silently.
- `pyproject.toml` with a PEP 639 licence expression, and `mise.toml` pinning the interpreter.
- Continuous integration, running the same commands `CONTRIBUTING.md` documents.
- `consylr.budget` — the token-budget assertion. It rejects rather than warns, counts with a
  tokeniser the caller supplies rather than a character heuristic, and measures the rendered
  prompt rather than the packet before templating. Headroom being eaten is reported separately
  from the packet cap being exceeded, because they are different mistakes with the same symptom.
- `consylr.quota` — the two quota constraints. Certainty allocation and family coverage are
  checked separately, since certainty is a property of a case rather than of a family, and a
  corpus that cannot satisfy its plan is refused before it is built rather than after.
- Planted-failure tests on both gates: an over-budget prompt the check must reject, and an
  unsatisfiable plan the build must refuse. A gate that cannot fail is not a gate.
- `consylr.templates` — scenario templates as data files with a stable id, and the two notions
  of identity the grouped split rests on. Content identity, with the declared id excluded, so
  that one scenario committed under two ids is reported as the alias it is. Structural identity,
  taken over everything a paraphrase may not touch, so that two templates one rewording apart
  are reported as one scenario.
- `consylr.split` — the grouped split. Roles are separated by scenario template and never by
  row, the assignment draw is keyed on structural identity so an alias cannot straddle the
  boundary, and a corpus is checked against templates re-read from disk rather than against the
  identities the corpus records about itself.
- `consylr.violation` — one violation type for every gate, so that rejections from the schema,
  the budget, the quota and the split can be reported as one list.
- A rejection may name the case it came from, which RFC-0003 requires of a corpus-wide audit.
- `consylr.prompt` and the frozen prompt template it loads. The profiler applies no chat template
  of its own, so this artefact is the whole of the model's interface: it is pinned by digest,
  rendered by every surface, and changing it invalidates the corpus built against it. The packet
  is rendered first and the instructions last, because the harness left-truncates.
- `consylr.money` — one answer to how an amount is written, shared by the generator that writes
  packets and the identity model that reads them.
- `consylr.cases` — one case built from one template by applying a named deformation, so the
  correct answer is a by-product of the construction rather than a judgement made afterwards.
  All fourteen families of the frozen taxonomy have one. Every case is put to the validator
  that ships in the product before it is emitted.
- `budget.check_packet` — the packet against its own allowance, separate from the rendered
  prompt against the prompt cap. They are different strings against different caps.

### Changed

- `packet_over_budget` is now `prompt_over_budget`, and `Budget` carries a `template_overhead`.
  RFC-0003 sizes the packet and asserts on the rendered prompt; those are different strings, and
  the cap now applies to the rendered one with the wrapper declared rather than assumed away.
- A `Template` is now frozen in more than name: its body is deep-copied and both fingerprints
  are computed once, and equality covers the content rather than the declared id alone.
- Loading templates fails on a missing directory, an empty one, or a file that is not a
  `.json` template, where each previously produced an empty list.

### Fixed

- Exact match compared whole answers, and dict equality reads a list in order, while the gold's
  own order is arbitrary — 3.6% of training targets and 49.5% of the exam list their matches in
  the order the packet lists the records, so no model can derive it. On one checkpoint 46
  answers of 204 were exactly right apart from sequence and a whole family was reported at 0%
  with all fourteen of its cases correct. Answers are now compared through a canonical order.
  The figures published before this are not withdrawn; both are recorded.
- The answer comparison sat outside the guard that catches an unparseable answer, so a deeply
  nested output would have ended an evaluation run and discarded every raw answer retained on
  it, rather than counting as one bad case.

- The paraphrase-invariant identity the grouped split rests on was computed over field names
  belonging to no template the generator can build, so it stripped nothing and equalled the
  exact identity. One scenario committed twice, one rewording apart, was split across the
  training and evaluation roles with every check passing — the failure that raises measured
  accuracy rather than lowering it. The identity tests had their own fixture in a shape the
  builder refuses, which is why they were green; there is now one fixture, in the shape the
  product consumes, and a test that the fixture is something the generator can build.
- The near-duplicate report inverted under scale: a fourth copy of one scenario silenced a
  defect that three had raised.
- The grouped split accepted any string as a role, including none at all, and both of its leak
  checks were unreachable on a corpus holding a single role. It also could not distinguish a
  corpus from its exact inverse, never validated `holdout_share`, and silently collapsed two
  templates that declared one id.
- `scenario_in_two_roles` was raised for every template whose own rows straddled the boundary,
  inflating a leak count with mistakes that were not leaks.
- The case builder measured the packet against the cap for packet-plus-wrapper, so declaring a
  template overhead loosened the budget gate by exactly that amount.
- A template record carrying its own identifier overrode the one the packet assigns by side and
  position.
- The quota checker counted the certainty allocation and family coverage over the same rows
  without a cross-check, so a `cause_not_established` case labelled `supported` satisfied both
  at once and a corpus fifteen points short of its supported floor passed clean. That family's
  correct answer is ambiguous or unsupported, so such a row is a mislabel; it is now reported
  and excluded from the supported count.
- The packet cap was enforced against the rendered prompt, so a generator honouring the packet
  size RFC-0003 states had every case rejected.
- No threshold in either gate was held by a test. Both edges of every band are pinned now: the
  limit, which passes, and one case past it, which does not.
- A prompt overrunning the context reported a negative remainder rather than an overrun.
- The illustrative example in RFC-0001 violated the residue rule that RFC defines: a record
  named in `open` and in no match is residue, and the example omitted it from `residue`.
  Found by executing the examples rather than by reading them.
- RFC-0001 prescribed an answer for the empty packet that its own request-coverage invariant
  rejected. The invariant wins and the prescribed answer now carries an `open` entry: asking
  for evidence without recording what is needed is exactly the dangling disposition that rule
  exists to prevent, and it is likeliest on the packet where there is nothing else to say.
- RFC-0001 referred to a cap on its one free-text field without giving one. `need` is capped
  at 120 characters, because "capped" is not a rule a validator can enforce.
- RFC-0001 left the packet contract implicit, and a policy line span is a locator inside a
  document rather than an identifier of its own — a validator expecting packets to enumerate
  citable lines would reject every correctly-cited policy reference.

[Unreleased]: https://github.com/raheebwa/consylr/commits/main
