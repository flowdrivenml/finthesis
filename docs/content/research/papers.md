# Read finance research in Papers

Papers is a local feed of trading and finance research in FinThesis Studio. It needs no account, key or payment, and writes no summaries. Nothing is downloaded until you press the download button. After that it refreshes at most once a day when you open the page, or when you press **Refresh**. Browsing, sorting and searching use only what is stored on your computer.

A paper's claims are its authors' own. FinThesis does not check them, and they are not trading advice.

## Sources and terms

Switch each source on or off under **Sources**. Turning one off hides its papers but never removes ones you saved. SSRN and Hugging Face are off at first.

| Source | What Studio reads | What it keeps |
| --- | --- | --- |
| arXiv | The official API, at most one request every three seconds | Metadata and abstracts (CC0) |
| RePEc lists (NEP) | Seven list feeds | Metadata and abstracts, as NEP's notice allows |
| NBER | The new working papers feed | Titles, authors and links only |
| Federal Reserve | The FEDS and IFDP feeds | Metadata and abstracts (public domain, source: the Board) |
| BIS | The research feed | Titles, authors and links only, because reuse is limited |
| Journals | Crossref records for ten chosen journals | Titles, authors, dates and citation counts, never abstracts |
| SSRN | Crossref records with the SSRN DOI prefix | Titles only. Studio never visits SSRN |
| Hugging Face | The daily papers address, which its documentation does not promise | Market-related entries |
| Your own feeds | RSS or Atom at a public `https` address | What the feed says |

Sources can change their terms or formats. A source that fails shows its error and deletes nothing.

Citation counts and the **Classics** tab come from Crossref, count only what Crossref knows, and are asked for at most monthly. A paper without a count shows **Not counted yet**, never zero.

## Code, research and following

A paper shows a repository only on evidence: a GitHub link in its abstract or comments, a repository named in the source's own record, or a repository whose locally stored Discover text names the paper's arXiv id or DOI. Similar titles are never enough. Studio contacts GitHub only when you choose **Open in Discover** for a repository it does not already hold. Hidden repositories are not offered.

**Start research** writes a new marimo or Jupyter notebook in a project you choose, with the paper's details and Question, Data, Method and Results sections. Downloaded text is written as plain text. An existing notebook is never overwritten.

Follow an author or a search to see what arrived since you last looked. Names are matched as written, so different people can share one.

## Privacy

Requests identify Studio as `FinThesis-Studio/1 (local research feed)`, with no name, email address or other detail about you. Each source sees your IP address when Studio asks it for papers, as does the site behind a feed you add. No PDF is downloaded or stored; you follow links to read one.

## Clear local data

Studio keeps two things apart:

- `~/.cache/finthesis/papers/` holds the downloaded papers. Delete it to clear them; the next refresh downloads them again.
- `~/.local/share/finthesis/papers/` holds your reading list, notes, hidden papers, follows, feeds and source switches. Delete it only if you want to lose them.

`XDG_CACHE_HOME` and `XDG_DATA_HOME` move these folders. Close Studio before deleting either. Notebooks you created stay in their projects.
