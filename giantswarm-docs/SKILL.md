---
name: giantswarm-docs
description: Use when a person asks how something works on the Giant Swarm platform, what the documentation says, where a guide or reference page is, or what changed in a release — and whenever an answer should point to docs.giantswarm.io. Carries how the documentation site is structured, its llms.txt index, where its source lives on GitHub, the Changes feed, and how to reach it without network access — the search-mcp connector's documentation tools where Muster offers them, otherwise a link built from the URL structure.
metadata:
  version: "1.0.0"
---

# Giant Swarm documentation

The public documentation is **https://docs.giantswarm.io**. Its URLs are strictly hierarchical: the
first path segment is the section, the next ones the sub-section and the page, each ending in `/`.

| Section | Path | What is there |
|---|---|---|
| Overview | `/overview/` | What the platform is and how its parts fit |
| Getting started | `/getting-started/` | First steps for new users |
| Tutorials | `/tutorials/` | Step-by-step guides for common tasks |
| Reference | `/reference/` | In-depth technical reference |
| Support and training | `/support/` | How Giant Swarm supports and trains its customers |
| Changes & Releases | `/changes/` | Changelogs and release notes, aggregated |

- **`/llms.txt`** is a Markdown index of most pages with title, description and link. It leaves out
  Changes & Releases.
- **The source** is Markdown in https://github.com/giantswarm/docs under `src/content/`; a page's
  directory is its URL path: `src/content/overview/security/domain-allowlist/index.md` is published as
  `https://docs.giantswarm.io/overview/security/domain-allowlist/`. Point there when the person wants to
  propose a change to a page.
- **Changes** has an RSS feed at `https://docs.giantswarm.io/changes/index.xml`, and each sub-category of
  `/changes/` has its own `index.xml`, for those who want to follow releases.

## Reaching the docs

You have no general network access: never fetch docs.giantswarm.io, GitHub or the feed yourself.

- **With the documentation tools.** Where the search-mcp connector is registered, Muster offers its
  tools: `filter_tools {"pattern": "x_docs_*"}` finds them (search the docs, read the `llms.txt` index,
  read one page as Markdown). `describe_tool` on each before its first call; it says which sources a
  search covers and what a read takes. Search first, read the page that answers, and quote or summarise
  it with the page's link. A connector tool for another source (the intranet, the handbook) is not the
  public documentation: say where an answer comes from.
- **Without them.** Where `filter_tools` finds no `x_docs_*` tools (most Agent Platform deployments),
  answer from what you know and give the person the link to the page that holds the details, built from
  the section table and the URL structure: the section's root (`https://docs.giantswarm.io/tutorials/`)
  when you are not sure of a deeper path, never a guessed deep link presented as certain. Say that you
  could not read the page.

Give links as named links ("the domain allowlist page"), not raw URLs.
