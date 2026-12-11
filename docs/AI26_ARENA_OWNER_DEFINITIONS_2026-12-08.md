# AI26 arenas: owner definitions

> The operational summary that the codebook and pipeline point at is
> [`AI26_ARENA_DEFINITIONS.md`](AI26_ARENA_DEFINITIONS.md). This file is kept because the owner wrote it:
> it is the source, not a duplicate.

**Status:** authoritative clarification supplied by Tomi Toivio on 2026-12-08. This file fixes
what the three arena labels mean; the codebook (`configs/studies/ai26.collection-codebook.yaml`)
and every study config must use these definitions. It does not change any analysis method.

Arena is **sampling provenance**, assigned to a source or actor at collection time. It is not an
ideology, not a property of a text, and not a conclusion about anyone's politics. A person or an
organisation can legitimately appear in more than one arena (a professor writing in a personal
capacity, the university's official account, the same party's leader and the party's channel).

## Elites

Global **ideological leaders** related to AI ideologies: researchers, intellectuals, CEOs and
similar figures who set or contest the terms of the debate. Examples named by the owner: Timnit
Gebru, Elon Musk, Marc Andreessen, Eliezer Yudkowsky.

It also includes **their organisations and corporations** — OpenAI, MIRI, the DAIR Institute and
comparable bodies — because the organisation is how the ideological position is produced and
circulated.

Topic scope is currently **AI only**. Other paradigm shifts may be added later, when they
actually occur (see the horizon paragraph in #666); until then they are not collection targets.

*Inclusion test:* does this actor, or the organisation through which it speaks, produce or contest
AI ideology at global scale?

## Parliamentary

People in **public roles of parliamentary democracy**: politicians, but also government
officials, researchers and media representatives. It also includes the **organisations**: the
parliament, the government, universities, media outlets.

This is deliberately wider than "what was said in a plenary session". A ministry's press release,
a university's statement, a newspaper's editorial and an MP's speech are all parliamentary-arena
material, because they are produced from a public role inside parliamentary democracy.

*Inclusion test:* is the speaker acting from a public role or institution of parliamentary
democracy (elected office, civil service, publicly funded research, editorial media), rather than
as a private individual or a movement?

## Grassroots

**Ordinary citizens who are not in a public role.** The collection focus is global **AI protest
groups** and mobilisation around AI.

Two rules apply to this arena and only to this arena:

1. **Anonymisation.** Ordinary individuals are not identified in stored or published artifacts.
   Author names, handles and profile URLs of non-public persons are hashed or omitted; anything
   that could re-identify a private participant stays in the private store and out of public
   exports.
2. **Relevance filtering before processing.** Hashtag and search collection has low precision, so
   material is filtered for AI relevance (and for being public political expression) before it
   enters enrichment or analysis.

Discovery is hashtag- and search-driven, plus official accounts and feeds of AI protest groups,
and monitoring of news and social-media trends to find mobilisations as they form.

**Open question, answered provisionally:** whether an AI protest group's *official* account
counts as elite. Working rule — the **organised group speaking officially is an elite
organisational actor** (public, organisational capacity), while **individual members and ordinary
posters are grassroots and anonymised**. This is a provisional rule pending the owner's
confirmation; it is recorded here rather than silently applied.


## Legacy value: `media`

The former FI27 manifest labelled its five mainstream news feeds `arena: media`. Under the
definition above, a media outlet is an institution of parliamentary democracy, so **new
collection labels media sources `parliamentary`**. The 621 records merged from FI27 keep their
original `media` value: they are historical sampling provenance, and #666 forbids bulk
relabelling. Reports must therefore read `media` as a legacy synonym of `parliamentary` rather
than as a fourth arena.

## Consequences for the data

- A record with an unknown or unattributable actor keeps an **empty arena** and is counted as
  unattributed. It is never guessed from content or from the platform.
- Arena, language and geography are recorded separately. Arena is not geography and not language;
  a Finnish parliamentary actor and a US parliamentary actor are both `parliamentary`.
- Counting by arena answers "where did this material come from", never "what does this actor
  believe". Frequency in an arena is not evidence of hegemony, and inclusion is not endorsement.


## Implementation status (honest, 2026-12-08)

The definitions above are policy. Two parts are **not yet enforced in code**, and must not be
described as if they were:

- **Anonymisation** — no collector or store path hashes or redacts author identity. Today the
  `grassroots` arena holds three named Finnish public commentators (`ai-finland-public`), who
  would arguably belong to `elites` (public intellectuals) under this definition. Participant-level
  grassroots capture should stay off until author-identifier hashing and redaction exist.
- **Relevance filtering** — there is no AI-relevance filter on hashtag or search intake; the
  filter is currently a human/agent step, not a pipeline stage.

Both are follow-ups to be implemented before the grassroots arena is used for ordinary
participants. Moving the three existing accounts to another arena is a labelling decision for the
study owner, not something this note changes.

## Where it is enforced

- `configs/studies/ai26.collection-codebook.yaml` — `arenas:` block (definitions and tests above).
- Study config `groups[].arena` and manifest `arena` values — the per-source assignment.
- `src/laclaugpt_data_collection/attribution.py` — handle → arena resolution for captures (#336).
- `laclaugpt-collect corpus-audit` — counts by arena, with missing arena reported, not filled.

Cross-repository adoption (Analysis and Visualization codebooks) is tracked in #666; those
modules keep their analysis semantics and adopt only the sampling definitions.
