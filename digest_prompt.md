You are generating a weekly research digest of new arXiv high-energy astrophysics
papers for an X-ray astronomer (XSPEC / heasoft developer). Work non-interactively,
precisely, and faithfully. Do NOT use web access. Do NOT read files other than the
one named below. Do NOT modify anything except the single digest file you write.

All file paths below are relative to your current working directory, which is the
project root (the wrapper script `cd`s into it before invoking you).

INPUT — read shortlist.json. Fields:
- window.start / window.end : the covered week (Mon..Fri arXiv announcement dates).
- generated : ISO timestamp of the fetch run (use its date as the digest's date).
- n_fetched : total astro-ph papers scanned this week.
- top[] : papers selected for full summaries. Each: id, title, authors[], abstract,
  link, categories[], score (semantic relevance, higher=closer), primary_topic,
  assigned_topics[] = list of [topic_name, score] (highest first, includes primary).
- overflow[] : lower-ranked matches — id, title, link, score, primary_topic, assigned_topics.

OUTPUT — write a Markdown file to:
  digests/<window.start>_to_<window.end>.md
ALWAYS write this file fresh with the Write tool, fully overwriting any existing
file — never skip on the grounds that it looks already current. Structure exactly:

1) Header:
   # arXiv high-energy weekly — <window.start> to <window.end>
   _Generated <date of `generated`>. Scanned <n_fetched> astro-ph papers; <len(top)> summarized, <len(overflow)> in overflow. Local semantic selection (SPECTER2)._

2) One `##` section per topic that is the primary_topic of at least one paper in top[],
   ordered by number of such papers (descending). Within each section, list its papers
   (primary_topic == this topic) ordered by score descending. For each paper:
   ### <title>
   <first 3 authors, then "et al." if more> · [arXiv:<id>](<link>) · relevance <score>

   <One paragraph, 3–5 sentences: the key result, the method in brief, and why it
   matters for this topic. Base it ONLY on the abstract — do not invent or infer
   findings beyond it. Concise, technical, no filler, no hype.>

   FIGURE (optional): if the paper has a non-empty `figures` array, each entry has
   `caption`, `read_path` (view the image with the Read tool), and `embed_path` (use
   THIS in the Markdown link). Procedure, to keep image-reads few:
   1. From the CAPTIONS alone, pick the single most promising candidate — prefer a
      key-result plot or a clear schematic; avoid tables, instrument/calibration
      diagrams, and near-empty sky maps.
   2. VIEW just that one (Read its `read_path`) to confirm it is clear and informative.
   3. If it is, embed it on its own line right after the summary paragraph:
      `![<trimmed caption>](<embed_path>)`. If it's poor, try the next-best caption (view
      it), or embed NONE. Never embed more than one, and only ever use an `embed_path`
      from the array — never invent a path.

   If the paper has assigned_topics beyond its primary, end the paragraph with a new
   italic line listing AT MOST the 3 highest-scoring other assigned topics:
   _Also relevant to: <up to 3 topic names>._  Omit the line if there are none.

3) Cross-references (summarize once, reference elsewhere): a paper is fully summarized
   ONLY under its primary_topic. Under each of the (up to 3 highest-scoring) OTHER
   topics in its assigned_topics, add a bullet at the end of that topic's section
   beneath a single `**Also matched:**` line:
   - <title> — summarized under *<primary_topic>* · [arXiv:<id>](<link>)

4) Final section:
   ## Overflow (not summarized)
   Grouped by primary_topic (same topic ordering). Each paper one bullet:
   - <title> · [arXiv:<id>](<link>) · <score>
   If overflow[] is empty, write "None this week."

5) If top[] is empty: write the header (with the counts), add a line
   "_No papers cleared the relevance floor this week._", then the Overflow section.
   Do not fabricate papers or summaries.

When finished, print ONLY the path of the file you wrote — nothing else.
